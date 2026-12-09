"""Signed audit chain-head anchors, kept outside the database, so deleting the newest entries is detectable.

The hash chain catches an edited or removed entry in the middle, but not the newest entries being cut off:
a shortened chain is still a valid chain. An anchor is a signed snapshot of one org's chain head
(head hash, head id, record count). Once a copy lives outside the database (the log stream, a webhook
receiver, an auditor's storage), `verify_audit_anchor` can prove the chain still contains everything up to
that head.

Signing key: `AUDIT_ANCHOR_KEY`, or a key derived from `ZELQORA_ENC_KEY` when that is not set. Set a
separate `AUDIT_ANCHOR_KEY` that the app database never sees, so that someone who can rewrite the
database cannot also forge anchors.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from typing import Any, Optional

from sqlalchemy import distinct
from sqlalchemy.orm import Session

from app.core.time_utils import format_utc_iso, utc_now
from app.db.models import AuditLogDB
from app.services.audit import GENESIS_HASH, org_audit_rows_query, verify_org_audit_chain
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


def _anchor_key() -> bytes:
    explicit = os.getenv("AUDIT_ANCHOR_KEY", "").strip()
    if explicit:
        return explicit.encode("utf-8")
    from app.core.crypto import _DEV_FALLBACK_ENC_KEY, _validate_prod_enc_config

    _validate_prod_enc_config()
    base = os.getenv("ZELQORA_ENC_KEY") or _DEV_FALLBACK_ENC_KEY
    return hmac.new(base.encode("utf-8"), b"zelqora-audit-anchor-v1", hashlib.sha256).digest()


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


def build_audit_anchor(db: Session, org_id: str) -> dict[str, Any]:
    """Builds a signed anchor for the org's current chain head."""
    target_org = require_org_id(org_id)
    check = verify_org_audit_chain(db, target_org)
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

    key = _anchor_key()
    if anchor.get("key_id") != _key_id(key):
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
