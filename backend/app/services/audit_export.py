"""Export of the audit log to an organization's own security tools (SIEM) (roadmap item 22, part A).

An export is a Splunk HTTP Event Collector or a JSON webhook signed like the alert webhooks. The worker sends each
export the audit entries it doesn't have yet, oldest first, in batches (`export_pending_audit_events`).

Where an export stands is `cursor_hash`, the hash of the last entry its receiver accepted. The next entry is the one
whose `prev_hash` is that hash, so the order is the audit chain's own and nothing is skipped, whatever the clocks of
the processes that wrote the entries say. The cursor moves only after the receiver answers with success: a failed
batch is sent again (with a growing delay, and for as long as it takes), and an entry can arrive twice when an answer
was lost. Receivers drop repeats by the entry's `id`. No entry is ever given up on: a gap in an audit log is worse
than a late one.

Each event has every field the chain hashes, so the receiver's copy can be checked without ZELQORA.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Optional
from urllib.parse import urlparse

import httpx
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret
from app.core.egress import safe_async_http_client
from app.core.time_utils import format_utc_iso, parse_utc_datetime, utc_now
from app.db.database import SessionLocal
from app.db.models import AuditExportDB, AuditLogDB
from app.services.alerting import normalize_target, sign_webhook_body, target_hint
from app.services.audit import GENESIS_HASH, org_audit_rows_query

logger = logging.getLogger("zelqora.audit.export")

MAX_EXPORTS_PER_ORG = 5
BATCH_EVENTS = 100
BATCH_BYTES = 512 * 1024  # receivers and their proxies commonly refuse bodies over 1 MB
BATCHES_PER_PASS = 10  # so one export with a long backlog leaves time for the others
CONCURRENT_EXPORTS = 8
REQUEST_SECONDS = 15.0  # for a whole request: a receiver that answers a byte at a time can't hold the pass up
PASS_SECONDS = 60.0  # no batch starts later than this; well inside the worker lock's TTL
RETRY_BASE_SECONDS = 30
RETRY_MAX_SECONDS = 3600
SPLUNK_PATH = "/services/collector/event"
SPLUNK_SOURCETYPE = "zelqora:audit"


# --- settings ----------------------------------------------------------------------------------------------------


def normalize_export_url(kind: str, url: str) -> str:
    """Validates an export's URL and returns the form to store. Raises ValueError."""
    cleaned = normalize_target("webhook", url)  # https only, no private or link-local addresses
    parsed = urlparse(cleaned)
    if parsed.username or parsed.password:
        raise ValueError("The URL must not contain a user name or password.")
    if kind != "splunk":
        return cleaned
    if parsed.query or parsed.fragment or parsed.path.rstrip("/") not in ("", "/services/collector", SPLUNK_PATH):
        raise ValueError("Give only the address of the Splunk HTTP Event Collector, such as https://splunk.example.com:8088.")
    return f"https://{parsed.netloc}{SPLUNK_PATH}"


def export_url_hint(kind: str, url: str) -> str:
    """What the API shows instead of the URL. A webhook's path can be a secret; a Splunk address isn't."""
    return urlparse(url).netloc if kind == "splunk" else target_hint("webhook", url)


def pending_entries(db: Session, row: AuditExportDB) -> int:
    """How many entries wait to be sent. Counted by time, so it can be off by a few while entries are being written;
    whether anything waits at all comes from the chain and is exact."""
    if _entry_after(db, row.org_id, row.cursor_hash) is None:
        return 0
    query = org_audit_rows_query(db, row.org_id)
    if row.cursor_at is not None:
        query = query.filter(AuditLogDB.created_at > row.cursor_at)
    return max(1, query.count())


def export_view(db: Session, row: AuditExportDB) -> dict[str, Any]:
    """The API shape of an export. Never includes the URL, the token or the signing secret."""
    return {
        "id": row.id,
        "name": row.name,
        "kind": row.kind,
        "url_hint": row.url_hint,
        "splunk_index": row.splunk_index,
        "enabled": bool(row.enabled),
        "created_by": row.created_by,
        "created_at": format_utc_iso(row.created_at),
        "pending": pending_entries(db, row),
        "last_success_at": format_utc_iso(row.last_success_at),
        "last_error": row.last_error,
        "next_attempt_at": format_utc_iso(row.next_attempt_at),
    }


# --- requests ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Receiver:
    org_id: str
    kind: str  # splunk | webhook
    url: str
    secret: str  # the Splunk token, or the webhook's signing secret
    splunk_index: Optional[str] = None


def receiver_for(row: AuditExportDB) -> Receiver:
    """Raises ValueError when the stored URL or secret can't be decrypted (ZELQORA_ENC_KEY changed)."""
    url, secret = decrypt_secret(row.url_enc), decrypt_secret(row.secret_enc)
    if not url or not secret:
        raise ValueError("The stored URL or secret can't be read; delete this export and add it again.")
    return Receiver(org_id=row.org_id, kind=row.kind, url=url, secret=secret, splunk_index=row.splunk_index)


def audit_event(entry: AuditLogDB) -> dict[str, Any]:
    """An audit entry as it is sent: every field its hash covers, in the form that is hashed."""
    return {
        "id": entry.id,
        "org_id": entry.org_id,
        "created_at": format_utc_iso(entry.created_at),
        "actor_id": entry.actor_id,
        "actor_email": entry.actor_email,
        "action": entry.action,
        "target": entry.target,
        "result": entry.result,
        "ip_address": entry.ip_address,
        "details": entry.details,
        "prev_hash": entry.prev_hash,
        "entry_hash": entry.entry_hash,
    }


def sample_event(org_id: str, actor_email: str) -> dict[str, Any]:
    """The event of a test request. It isn't an audit entry, so it has no hashes."""
    return {
        "id": f"test-{int(time.time())}",
        "org_id": org_id,
        "created_at": format_utc_iso(utc_now()),
        "actor_email": actor_email,
        "action": "TEST",
        "result": "SUCCESS",
        "details": "Test event from ZELQORA. If you can read this, audit events reach this destination.",
    }


def build_request(receiver: Receiver, events: list[dict[str, Any]], *, is_test: bool = False) -> tuple[dict[str, str], bytes]:
    """The headers and body that send `events` to a receiver."""
    headers = {"Content-Type": "application/json", "User-Agent": "ZELQORA-Audit-Export/1"}
    if receiver.kind == "splunk":
        headers["Authorization"] = f"Splunk {receiver.secret}"
        envelope = {"host": "zelqora", "source": "zelqora", "sourcetype": SPLUNK_SOURCETYPE}
        if receiver.splunk_index:
            envelope["index"] = receiver.splunk_index
        # The collector takes several events as JSON objects one after another, not as an array.
        lines = [_compact({**envelope, "time": _epoch(event["created_at"]), "event": event}) for event in events]
        return headers, "\n".join(lines).encode("utf-8")
    kind = "zelqora.audit.test" if is_test else "zelqora.audit"
    body = _compact({"type": kind, "org_id": receiver.org_id, "events": events}).encode("utf-8")
    timestamp = str(int(time.time()))
    headers["X-Zelqora-Timestamp"] = timestamp
    headers["X-Zelqora-Signature"] = sign_webhook_body(receiver.secret, timestamp, body)
    return headers, body


def _compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"))


def _epoch(created_at: str) -> float:
    return round(parse_utc_datetime(created_at).timestamp(), 3)


async def send_events(receiver: Receiver, events: list[dict[str, Any]], *, is_test: bool = False) -> Optional[str]:
    """Sends events in one request. Returns None once the receiver accepted them, otherwise what went wrong."""
    headers, body = build_request(receiver, events, is_test=is_test)
    name = "Splunk" if receiver.kind == "splunk" else "The webhook"
    try:
        # The client checks the address again: DNS may point somewhere else than when the export was saved.
        async with asyncio.timeout(REQUEST_SECONDS), safe_async_http_client(receiver.url, timeout=REQUEST_SECONDS) as client:
            async with client.stream("POST", receiver.url, content=body, headers=headers) as resp:
                if 200 <= resp.status_code < 300:
                    return None
                reason = await _splunk_reason(resp) if receiver.kind == "splunk" else ""
                return f"{name} answered HTTP {resp.status_code}{reason}."
    except (TimeoutError, httpx.TimeoutException):
        return f"{name} didn't answer within {int(REQUEST_SECONDS)} seconds."
    except ValueError as exc:  # the address is no longer allowed
        return str(exc)
    except Exception as exc:
        return f"{name} can't be reached ({type(exc).__name__})."


async def _splunk_reason(resp: httpx.Response) -> str:
    """Splunk says why it refused in `text` ("Invalid token", "Incorrect index"). Reads only the start of the answer."""
    raw = b""
    async for chunk in resp.aiter_bytes(2048):
        raw += chunk
        if len(raw) >= 2048:
            break
    try:
        reason = json.loads(raw)["text"]
    except (ValueError, KeyError, TypeError):
        return ""
    return f": {reason[:120].rstrip('.')}" if isinstance(reason, str) and reason else ""


# --- the worker's pass -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Batch:
    """The next entries for one export, or the reason there can't be any (`error`)."""

    cursor_hash: str  # where the export stood when the batch was read
    failures: int
    receiver: Optional[Receiver] = None
    events: tuple[dict[str, Any], ...] = ()
    error: Optional[str] = None


def _entry_after(db: Session, org_id: str, entry_hash: str) -> Optional[AuditLogDB]:
    """The entry that links to `entry_hash`: one indexed lookup (uq_audit_org_prev_hash)."""
    return org_audit_rows_query(db, org_id).filter(AuditLogDB.prev_hash == entry_hash, AuditLogDB.entry_hash.isnot(None)).first()


def _due(query):
    """Exports that are on and not waiting to retry."""
    return query.filter(
        AuditExportDB.enabled.is_(True),
        AuditExportDB.next_attempt_at.is_(None) | (AuditExportDB.next_attempt_at <= utc_now()),
    )


def due_export_ids() -> list[str]:
    """The exports to look at in a pass, the one tried longest ago first, so a long list is served in turn."""
    with SessionLocal() as db:
        rows = _due(db.query(AuditExportDB.id)).order_by(AuditExportDB.last_attempt_at.asc().nullsfirst(), AuditExportDB.id).all()
        return [export_id for (export_id,) in rows]


def next_batch(export_id: str) -> Optional[Batch]:
    """The next batch for an export; None when it is up to date, paused, deleted or waiting to retry."""
    with SessionLocal() as db:
        row = _due(db.query(AuditExportDB)).filter(AuditExportDB.id == export_id).first()
        if row is None:
            return None
        events: list[dict[str, Any]] = []
        size, cursor = 0, row.cursor_hash
        while len(events) < BATCH_EVENTS and (entry := _entry_after(db, row.org_id, cursor)) is not None:
            event = audit_event(entry)
            size += len(_compact(event))
            if events and size > BATCH_BYTES:
                break
            events.append(event)
            cursor = entry.entry_hash
        if not events:
            last_sent = org_audit_rows_query(db, row.org_id).filter(AuditLogDB.entry_hash == row.cursor_hash)
            if row.cursor_hash == GENESIS_HASH or last_sent.first() is not None:
                return None
            return Batch(
                row.cursor_hash,
                row.failures,
                error="The last entry sent is no longer in the audit log, so the next one can't be found. Run Verify Chain, then add this export again.",
            )
        try:
            return Batch(row.cursor_hash, row.failures, receiver=receiver_for(row), events=tuple(events))
        except ValueError as exc:
            return Batch(row.cursor_hash, row.failures, error=str(exc))


def record_result(export_id: str, batch: Batch, error: Optional[str]) -> bool:
    """Moves the cursor past an accepted batch, or schedules the retry. Only if the export still stands where the
    batch was read: another worker may have sent the same batch, or an admin changed the settings meanwhile."""
    now = utc_now()
    where = [AuditExportDB.id == export_id, AuditExportDB.cursor_hash == batch.cursor_hash]
    if error is None:
        last = batch.events[-1]
        changes = {
            "cursor_hash": last["entry_hash"],
            "cursor_at": parse_utc_datetime(last["created_at"]),
            "last_success_at": now,
            "last_error": None,
            "failures": 0,
            "next_attempt_at": None,
        }
    else:
        where.append(AuditExportDB.failures == batch.failures)
        delay = min(RETRY_BASE_SECONDS * 2 ** min(batch.failures, 10), RETRY_MAX_SECONDS)
        changes = {"last_error": error[:300], "failures": batch.failures + 1, "next_attempt_at": now + timedelta(seconds=delay)}
    with SessionLocal() as db:
        updated = db.query(AuditExportDB).filter(*where).update({**changes, "last_attempt_at": now}, synchronize_session=False)
        db.commit()
        return updated == 1


async def _export_one(export_id: str, deadline: float) -> tuple[int, bool]:
    """Sends what one export waits for. Returns (entries sent, whether it failed)."""
    sent = 0
    for _ in range(BATCHES_PER_PASS):
        if time.monotonic() >= deadline:
            break
        batch = await run_in_threadpool(next_batch, export_id)
        if batch is None:
            break
        error = batch.error or await send_events(batch.receiver, list(batch.events))
        recorded = await run_in_threadpool(record_result, export_id, batch, error)
        if error is not None:
            logger.warning("Audit export %s failed (attempt %d): %s", export_id, batch.failures + 1, error)
            return sent, True
        sent += len(batch.events)
        if not recorded:
            break
    return sent, False


async def export_pending_audit_events() -> dict[str, int]:
    """One pass over every export that is due. One failing export doesn't hold up the others."""
    deadline = time.monotonic() + PASS_SECONDS
    slots = asyncio.Semaphore(CONCURRENT_EXPORTS)

    async def run(export_id: str) -> tuple[int, bool]:
        async with slots:
            try:
                return await _export_one(export_id, deadline)
            except Exception as exc:
                logger.error("Audit export %s stopped: %s", export_id, exc)
                return 0, True

    export_ids = await run_in_threadpool(due_export_ids)
    results = await asyncio.gather(*(run(export_id) for export_id in export_ids))
    return {"sent": sum(sent for sent, _ in results), "failed": sum(failed for _, failed in results)}
