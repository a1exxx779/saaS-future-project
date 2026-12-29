"""Signed audit chain-head anchors, kept outside the database, so deleting the newest entries is detectable.

The hash chain catches an edited or removed entry in the middle, but not the newest entries being cut off:
a shortened chain is still a valid chain. An anchor is a signed snapshot of one org's chain head
(head hash, head id, record count). Once a copy lives outside the database (the log stream, a webhook
receiver, an auditor's storage), `verify_audit_anchor` can prove the chain still contains everything up to
that head.

Signing key: `AUDIT_ANCHOR_KEY`, or a key derived from `ZELQORA_ENC_KEY` when that is not set. Set a
separate `AUDIT_ANCHOR_KEY` that the app database never sees, so that someone who can rewrite the
database cannot also forge anchors. While `ZELQORA_ENC_KEY` is being replaced, anchors signed with the previous one can
still be checked; stored checkpoints are not taken from it (the whole chain is checked instead).

Checkpoints (v4 item 17, part B): each org's latest valid anchor is also kept in `audit_chain_checkpoints`, and
`verify_audit_chain` checks only what changed since it instead of re-hashing the whole log. It proves the checkpoint's
signature, that the entry it ends at is still there unchanged, that every entry added since hashes and links up, and
that the org has exactly the checkpoint's entries plus those (an entry only deleted, or only inserted, before it
changes that count). Entries before the checkpoint are not read: a change there that keeps the count (an entry edited,
with or without its own hash recomputed; an entry deleted and another inserted) is found by the full check,
`verify_audit_chain(full=True)`, which the worker runs on each org at least every AUDIT_FULL_VERIFY_HOURS (24), also
across restarts (`audit_chain_checkpoints.full_verified_at`). A full check that finds the chain broken drops the
checkpoint, so every later check is a full one and keeps reporting it. On any doubt the incremental check falls back
to the full one.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import distinct
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.crypto import current_key, previous_keys
from app.core.time_utils import format_utc_iso, parse_utc_datetime, utc_now
from app.db.models import AuditChainCheckpointDB, AuditLogDB
from app.services.audit import (
    _AUDIT_CHAIN_LOCK,
    GENESIS_HASH,
    expected_hash_for_row,
    org_audit_rows_query,
    verify_org_audit_chain,
)
from app.services.organizations import require_org_id

logger = logging.getLogger("zelqora.audit.anchor")

ANCHOR_VERSION = 1
_SIG_PREFIX = "hmac-sha256:"
_SIGNED_FIELDS = (
    "v",
    "org_id",
    "head_id",
    "head_hash",
    "record_count",
    "head_created_at",
    "chain_valid",
    "issued_at",
    "key_id",
)


def _derived_key(enc_key: str) -> bytes:
    return hmac.new(enc_key.encode("utf-8"), b"zelqora-audit-anchor-v1", hashlib.sha256).digest()


def _anchor_key() -> bytes:
    explicit = os.getenv("AUDIT_ANCHOR_KEY", "").strip()
    return explicit.encode("utf-8") if explicit else _derived_key(current_key())


def _known_anchor_keys() -> list[bytes]:
    """The keys an anchor from outside may be signed with: the current one and, while the encryption key it comes from is
    being replaced, the previous one. With an AUDIT_ANCHOR_KEY, only that: no encryption key may vouch for an anchor."""
    if os.getenv("AUDIT_ANCHOR_KEY", "").strip():
        return [_anchor_key()]
    return [_anchor_key(), *(_derived_key(key) for key in previous_keys())]


def _key_id(key: bytes) -> str:
    return hashlib.sha256(b"zelqora-anchor-key-id:" + key).hexdigest()[:16]


def _canonical(payload: dict[str, Any]) -> bytes:
    body = {k: payload.get(k) for k in _SIGNED_FIELDS}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sign(payload: dict[str, Any], key: bytes) -> str:
    return _SIG_PREFIX + hmac.new(key, _canonical(payload), hashlib.sha256).hexdigest()


def _ordered_chain(db: Session, org_id: str) -> list[AuditLogDB]:
    """Returns the org's rows in chain order from GENESIS (the caller has already verified the chain)."""
    rows = org_audit_rows_query(db, org_id).all()
    by_prev = {r.prev_hash: r for r in rows}
    ordered: list[AuditLogDB] = []
    seen: set[str] = set()
    curr = GENESIS_HASH
    while curr in by_prev and by_prev[curr].id not in seen:
        node = by_prev[curr]
        seen.add(node.id)
        ordered.append(node)
        curr = str(node.entry_hash)
    return ordered


# Entries written by processes whose clocks differ can be out of time order in the chain: the entries since a checkpoint
# are looked for from this long before it.
CHECKPOINT_CLOCK_SKEW = timedelta(minutes=5)
AUDIT_FULL_VERIFY_HOURS = 24


def audit_full_verify_hours() -> int:
    raw = os.getenv("AUDIT_FULL_VERIFY_HOURS", "").strip()
    try:
        value = int(raw) if raw else AUDIT_FULL_VERIFY_HOURS
    except ValueError:
        logger.warning("AUDIT_FULL_VERIFY_HOURS=%r is not a whole number; using %d", raw, AUDIT_FULL_VERIFY_HOURS)
        return AUDIT_FULL_VERIFY_HOURS
    if value < 1:
        logger.warning("AUDIT_FULL_VERIFY_HOURS=%r must be at least 1; using %d", raw, AUDIT_FULL_VERIFY_HOURS)
        return AUDIT_FULL_VERIFY_HOURS
    return value


def load_checkpoint(db: Session, org_id: str) -> Optional[dict[str, Any]]:
    """The org's stored checkpoint when it is a valid anchor signed with the current key, else None (the check is
    then a full one). A checkpoint whose signature doesn't match under the current key was altered: logged as an
    error. One signed with another key (the key was rotated) is just ignored."""
    row = _checkpoint_row(db, org_id)
    if row is None:
        return None
    try:
        anchor = json.loads(row.anchor_json)
    except (TypeError, ValueError):
        logger.error("AUDIT_CHECKPOINT_INVALID org=%s: not JSON; checking the full chain", org_id)
        return None
    key = _anchor_key()
    if not isinstance(anchor, dict) or anchor.get("v") != ANCHOR_VERSION or anchor.get("org_id") != org_id:
        logger.error("AUDIT_CHECKPOINT_INVALID org=%s: not an anchor of this org; checking the full chain", org_id)
        return None
    if anchor.get("key_id") != _key_id(key):
        logger.info("Audit checkpoint of org %s was signed with another key; checking the full chain", org_id)
        return None
    if not isinstance(anchor.get("sig"), str) or not hmac.compare_digest(anchor["sig"], _sign(anchor, key)):
        logger.error("AUDIT_CHECKPOINT_INVALID org=%s: bad signature (altered); checking the full chain", org_id)
        return None
    if anchor.get("chain_valid") is not True or not anchor.get("head_hash") or not anchor.get("head_id"):
        return None
    return anchor


def _checkpoint_row(db: Session, org_id: str) -> Optional[AuditChainCheckpointDB]:
    return db.query(AuditChainCheckpointDB).filter(AuditChainCheckpointDB.org_id == org_id).first()


def save_checkpoint(db: Session, anchor: dict[str, Any], full_checked: bool = False) -> None:
    """Keeps a valid, non-empty anchor as the org's checkpoint; `full_checked` when a full check produced it (the time
    is kept until the next full check, so the worker knows when one is due)."""
    if anchor.get("chain_valid") is not True or not anchor.get("head_hash") or anchor.get("head_hash") == GENESIS_HASH:
        return
    body = json.dumps(anchor, sort_keys=True, separators=(",", ":"))
    for attempt in range(2):
        row = _checkpoint_row(db, anchor["org_id"])
        if row is None:
            row = AuditChainCheckpointDB(org_id=anchor["org_id"], anchor_json=body)
            db.add(row)
        else:
            row.anchor_json = body
        if full_checked:
            row.full_verified_at = utc_now()
        try:
            db.commit()
            return
        except IntegrityError:
            # Another process saved the org's first checkpoint at the same time: update that one instead.
            db.rollback()
            if attempt:
                raise


def forget_checkpoint(db: Session, org_id: str) -> None:
    """Drops the org's checkpoint once a full check found its chain broken: every later check is then a full one and
    keeps reporting it, instead of checking from the checkpoint and calling the chain valid."""
    deleted = db.query(AuditChainCheckpointDB).filter(AuditChainCheckpointDB.org_id == org_id).delete(synchronize_session=False)
    db.commit()
    if deleted:
        logger.error("AUDIT_CHAIN_BROKEN org=%s: checkpoint dropped, checks stay full until the chain is valid", org_id)


def full_check_due(db: Session, org_id: str, hours: Optional[int] = None) -> bool:
    """True when the org's chain had no full check in the last `hours` (AUDIT_FULL_VERIFY_HOURS)."""
    row = _checkpoint_row(db, org_id)
    if row is None or row.full_verified_at is None:
        return True
    last = parse_utc_datetime(row.full_verified_at)
    return last is None or utc_now() - last >= timedelta(hours=hours or audit_full_verify_hours())


def _checkpoint_info(anchor: dict[str, Any], full_verified_at: Any = None) -> dict[str, Any]:
    return {
        "record_count": anchor.get("record_count"),
        "head_id": anchor.get("head_id"),
        "issued_at": anchor.get("issued_at"),
        "full_verified_at": format_utc_iso(full_verified_at) if full_verified_at else None,
    }


def _verify_since_checkpoint(db: Session, org_id: str, checkpoint: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The check from the checkpoint on, or None when something doesn't add up (the caller then checks the full
    chain, which says what is wrong)."""
    query = org_audit_rows_query(db, org_id)
    row = _checkpoint_row(db, org_id)
    info = _checkpoint_info(checkpoint, row.full_verified_at if row else None)
    head = query.filter(AuditLogDB.entry_hash == checkpoint["head_hash"]).first()
    if head is None or head.id != checkpoint["head_id"] or expected_hash_for_row(head, org_id) != head.entry_hash:
        full = verify_org_audit_chain(db, org_id)
        if not full["valid"]:
            return {**full, "mode": "full", "checkpoint": info}
        # The chain links up, but not through the entry the signed checkpoint ends at: entries up to it were deleted
        # and the rest relinked, or the chain was rewritten. A full check alone can't see this.
        return {
            "org_id": org_id,
            "valid": False,
            "total_records": full["total_records"],
            "verified_records": 0,
            "chain_head_hash": None,
            "broken_at_id": checkpoint["head_id"],
            "reason": "CHECKPOINT_HEAD_MISSING",
            "message": "The audit record the last signed checkpoint ends at is gone or changed although the chain "
            "links up: records were deleted or the chain was rewritten.",
            "mode": "incremental",
            "checkpoint": info,
        }
    try:
        anchored_count = int(checkpoint.get("record_count") or 0)
    except (TypeError, ValueError):
        return None
    head_time = parse_utc_datetime(head.created_at)
    candidates = query
    if head_time is not None:
        candidates = candidates.filter(AuditLogDB.created_at >= head_time - CHECKPOINT_CLOCK_SKEW)
    by_prev: dict[str, AuditLogDB] = {}
    for row in candidates.all():
        if row.prev_hash in by_prev:
            return None  # a fork: the full check reports it
        by_prev[str(row.prev_hash)] = row
    walked = 0
    seen = {head.id}
    current = str(head.entry_hash)
    while current in by_prev:
        node = by_prev[current]
        if node.id in seen or not node.entry_hash or expected_hash_for_row(node, org_id) != node.entry_hash:
            return None
        seen.add(node.id)
        walked += 1
        current = str(node.entry_hash)
    total = query.count()
    if anchored_count + walked != total:
        return None  # deleted or inserted before the checkpoint, or out of time order: the full check decides
    return {
        "org_id": org_id,
        "valid": True,
        "total_records": total,
        "verified_records": total,
        "chain_head_hash": current,
        "broken_at_id": None,
        "reason": None,
        "message": f"Verified {walked} audit log record(s) added since the signed checkpoint of {anchored_count}; "
        f"{total} record(s) in an unbroken SHA-256 hash chain.",
        "mode": "incremental",
        "checked_since_checkpoint": walked,
        "checkpoint": info,
    }


def verify_audit_chain(db: Session, org_id: str, full: bool = False) -> dict[str, Any]:
    """Checks the org's audit chain from its signed checkpoint, or the whole chain when `full`, when there is no
    valid checkpoint, or when the check from the checkpoint doesn't add up. `mode` says which ran."""
    target_org = require_org_id(org_id)
    with _AUDIT_CHAIN_LOCK:
        result = None
        if not full:
            checkpoint = load_checkpoint(db, target_org)
            if checkpoint is not None:
                result = _verify_since_checkpoint(db, target_org, checkpoint)
        if result is None:
            result = {**verify_org_audit_chain(db, target_org), "mode": "full", "checkpoint": None}
        if result["mode"] == "full" and not result["valid"]:
            forget_checkpoint(db, target_org)
        return result


def build_audit_anchor(db: Session, org_id: str, full: bool = False) -> dict[str, Any]:
    """Builds a signed anchor for the org's current chain head and keeps it as the org's checkpoint when valid."""
    target_org = require_org_id(org_id)
    check = verify_audit_chain(db, target_org, full=full)
    head_hash = check.get("chain_head_hash") or GENESIS_HASH
    head: Optional[AuditLogDB] = None
    if check["valid"] and head_hash != GENESIS_HASH:
        head = org_audit_rows_query(db, target_org).filter(AuditLogDB.entry_hash == head_hash).first()

    key = _anchor_key()
    payload: dict[str, Any] = {
        "v": ANCHOR_VERSION,
        "org_id": target_org,
        "head_id": head.id if head else None,
        "head_hash": head_hash if check["valid"] else None,
        "record_count": int(check.get("verified_records") or 0) if check["valid"] else int(check.get("total_records") or 0),
        "head_created_at": format_utc_iso(head.created_at) if head and head.created_at else None,
        "chain_valid": bool(check["valid"]),
        "issued_at": format_utc_iso(utc_now()),
        "key_id": _key_id(key),
    }
    payload["sig"] = _sign(payload, key)
    if payload["chain_valid"]:
        save_checkpoint(db, payload, full_checked=check.get("mode") == "full")
    return payload


def _result(org_id: str, valid: bool, reason: Optional[str], message: str, **extra: Any) -> dict[str, Any]:
    return {"org_id": org_id, "valid": valid, "reason": reason, "message": message, **extra}


def verify_audit_anchor(db: Session, org_id: str, anchor: dict[str, Any]) -> dict[str, Any]:
    """Checks that the org's audit chain still contains everything up to the anchored head."""
    target_org = require_org_id(org_id)
    if not isinstance(anchor, dict):
        return _result(target_org, False, "MALFORMED_ANCHOR", "Anchor must be a JSON object.")
    if anchor.get("v") != ANCHOR_VERSION or not isinstance(anchor.get("sig"), str):
        return _result(target_org, False, "MALFORMED_ANCHOR", "Unsupported anchor version or missing signature.")
    if anchor.get("org_id") != target_org:
        return _result(target_org, False, "ORG_MISMATCH", "Anchor belongs to a different organization.")

    key = next((k for k in _known_anchor_keys() if _key_id(k) == anchor.get("key_id")), None)
    if key is None:
        return _result(
            target_org, False, "UNKNOWN_SIGNING_KEY", "Anchor was signed with a different key (rotated or forged)."
        )
    if not hmac.compare_digest(str(anchor["sig"]), _sign(anchor, key)):
        return _result(target_org, False, "BAD_SIGNATURE", "Anchor signature does not match; it was altered or forged.")
    if not anchor.get("chain_valid"):
        return _result(
            target_org, False, "ANCHOR_RECORDED_BROKEN_CHAIN", "This anchor recorded an already broken chain."
        )

    current = verify_org_audit_chain(db, target_org)
    if not current["valid"]:
        return _result(
            target_org,
            False,
            "CHAIN_INVALID",
            f"Current audit chain is broken: {current.get('message')}",
            chain=current,
        )

    try:
        anchor_count = int(anchor.get("record_count") or 0)
    except (TypeError, ValueError):
        return _result(target_org, False, "MALFORMED_ANCHOR", "record_count must be an integer.")
    anchor_hash = anchor.get("head_hash") or GENESIS_HASH
    current_total = int(current.get("verified_records") or 0)

    if anchor_hash == GENESIS_HASH:
        if anchor_count != 0:
            return _result(target_org, False, "MALFORMED_ANCHOR", "GENESIS anchor must have record_count 0.")
        return _result(
            target_org,
            True,
            None,
            "Anchor is an empty-chain anchor; nothing to compare.",
            records_since_anchor=current_total,
        )

    ordered = _ordered_chain(db, target_org)
    position = next((i + 1 for i, r in enumerate(ordered) if r.entry_hash == anchor_hash), None)
    if position is None:
        return _result(
            target_org,
            False,
            "ANCHOR_HEAD_MISSING",
            "The anchored chain head is gone: entries up to and including it were deleted or the chain was rebuilt.",
            anchored_record_count=anchor_count,
            current_record_count=current_total,
        )
    if position != anchor_count or (anchor.get("head_id") and ordered[position - 1].id != anchor.get("head_id")):
        return _result(
            target_org,
            False,
            "ANCHOR_POSITION_MISMATCH",
            "The anchored head is at a different position than when anchored; earlier entries were rewritten.",
            anchored_record_count=anchor_count,
            current_position=position,
        )
    return _result(
        target_org,
        True,
        None,
        f"Audit chain still contains all {anchor_count} anchored record(s).",
        records_since_anchor=current_total - anchor_count,
    )


def list_audit_orgs(db: Session) -> list[str]:
    return sorted({o for (o,) in db.query(distinct(AuditLogDB.org_id)).all()})


def build_all_audit_anchors(db: Session) -> list[dict[str, Any]]:
    """Builds one anchor per org that has audit rows and writes each to the `zelqora.audit.anchor` log."""
    anchors: list[dict[str, Any]] = []
    for org in list_audit_orgs(db):
        try:
            anchor = build_audit_anchor(db, org)
        except Exception as exc:
            logger.error("Failed to build audit anchor for org %s: %s", org, exc)
            continue
        if not anchor["chain_valid"]:
            logger.error("AUDIT_CHAIN_BROKEN org=%s; anchor records the broken state", org)
        logger.info("AUDIT_ANCHOR %s", json.dumps(anchor, sort_keys=True, separators=(",", ":")))
        anchors.append(anchor)
    return anchors


def verify_all_audit_chains_full(db: Session, only_due: bool = True) -> list[str]:
    """The worker's full check of each org's chain whose last full check is older than AUDIT_FULL_VERIFY_HOURS (all
    orgs when not `only_due`). It finds changes before the checkpoint that keep the entry count, which the check from
    the checkpoint can't. Refreshes each valid org's checkpoint; returns the orgs whose chain is broken."""
    broken: list[str] = []
    for org in list_audit_orgs(db):
        if only_due and not full_check_due(db, org):
            continue
        try:
            anchor = build_audit_anchor(db, org, full=True)
        except Exception as exc:
            logger.error("Full audit chain check failed for org %s: %s", org, exc)
            continue
        if not anchor["chain_valid"]:
            logger.error("AUDIT_CHAIN_BROKEN org=%s (full check)", org)
            broken.append(org)
    return broken


async def deliver_audit_anchors(anchors: list[dict[str, Any]]) -> bool:
    """POSTs anchors to AUDIT_ANCHOR_WEBHOOK_URL (if set) through the SSRF-safe egress client."""
    url = os.getenv("AUDIT_ANCHOR_WEBHOOK_URL", "").strip()
    if not url or not anchors:
        return False
    from app.core.egress import safe_async_http_client

    try:
        async with safe_async_http_client(url, timeout=10.0) as client:
            resp = await client.post(url, json={"type": "zelqora.audit_anchor", "anchors": anchors})
        if resp.status_code >= 300:
            logger.error("Audit anchor webhook returned HTTP %s", resp.status_code)
            return False
        return True
    except Exception as exc:
        logger.error("Audit anchor webhook delivery failed: %s", exc)
        return False
