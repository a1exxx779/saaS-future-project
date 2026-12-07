"""Tamper-evident, append-only audit logging service with per-organization SHA-256 cryptographic hash chaining."""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from typing import Any, Optional

from fastapi import Request
from sqlalchemy import event, inspect, text
from sqlalchemy.orm import Session

from app.db.models import AuditLogDB, gen_uuid

logger = logging.getLogger("zelqora.audit")

GENESIS_HASH = "GENESIS"
_AUDIT_CHAIN_LOCK = threading.RLock()


def get_client_ip(request: Optional[Request]) -> Optional[str]:
    """Extracts the client IP address, honoring X-Forwarded-For only from trusted proxies."""
    if not request:
        return None
    peer_ip = request.client.host if request.client else None
    trusted_proxies = {
        p.strip()
        for p in os.getenv("TRUSTED_PROXY_IPS", "127.0.0.1,::1").split(",")
        if p.strip()
    }
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded and peer_ip and ("*" in trusted_proxies or peer_ip in trusted_proxies):
        return forwarded.split(",")[0].strip()
    return peer_ip


def compute_audit_entry_hash(
    *,
    entry_id: Optional[str],
    org_id: Optional[str],
    actor_id: Optional[str],
    actor_email: Optional[str],
    action: Optional[str],
    target: Optional[str],
    result: Optional[str],
    ip_address: Optional[str],
    details: Optional[str],
    prev_hash: Optional[str],
) -> str:
    """Computes the canonical SHA-256 hex digest for an audit log record linked to `prev_hash`."""
    canonical = "|".join(
        [
            str(entry_id or ""),
            str(org_id or "org-default"),
            str(actor_id or ""),
            str(actor_email or ""),
            str(action or ""),
            str(target or ""),
            str(result or "SUCCESS"),
            str(ip_address or ""),
            str(details or ""),
            str(prev_hash or GENESIS_HASH),
        ]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def org_audit_rows_query(db: Session, org_id: str):
    if org_id == "org-default":
        return db.query(AuditLogDB).filter((AuditLogDB.org_id == org_id) | (AuditLogDB.org_id.is_(None)))
    return db.query(AuditLogDB).filter(AuditLogDB.org_id == org_id)


_org_audit_rows_query = org_audit_rows_query


def _audit_pg_lock_key(org_id: str) -> int:
    """Derives a deterministic signed 63-bit PostgreSQL advisory lock key per organization."""
    digest = hashlib.sha256(f"zelqora:audit:{org_id or 'org-default'}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") & 0x7FFFFFFFFFFFFFFF


def _acquire_pg_audit_lock_if_needed(db: Session, org_id: str) -> None:
    """Serializes multi-worker PostgreSQL audit hash-chain appends per org via transaction-scoped advisory lock."""
    try:
        bind = db.get_bind()
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    except Exception:
        dialect_name = ""
    if dialect_name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _audit_pg_lock_key(org_id)})


def backfill_audit_hash_chain(db: Session, org_id: Optional[str] = None) -> int:
    """Backfills `prev_hash` and `entry_hash` for any legacy audit_logs rows missing `entry_hash`."""
    with _AUDIT_CHAIN_LOCK:
        _acquire_pg_audit_lock_if_needed(db, org_id or "__all__")
        q = _org_audit_rows_query(db, org_id) if org_id else db.query(AuditLogDB)
        rows = q.order_by(AuditLogDB.created_at.asc(), AuditLogDB.id.asc()).all()
        if not rows or all(bool(r.entry_hash) for r in rows):
            return 0

        by_org: dict[str, list[AuditLogDB]] = {}
        for r in rows:
            by_org.setdefault(r.org_id or "org-default", []).append(r)

        updated_count = 0
        for target_org, org_rows in by_org.items():
            unhashed = [r for r in org_rows if not r.entry_hash]
            if not unhashed:
                continue
            hashed_rows = [r for r in org_rows if r.entry_hash]
            if hashed_rows:
                ref_prev = {r.prev_hash for r in hashed_rows if r.prev_hash}
                tips = [r for r in hashed_rows if r.entry_hash not in ref_prev]
                prev_h = str(tips[-1].entry_hash) if tips else str(hashed_rows[-1].entry_hash)
            else:
                prev_h = GENESIS_HASH
            for r in unhashed:
                expected_h = compute_audit_entry_hash(
                    entry_id=r.id,
                    org_id=target_org,
                    actor_id=r.actor_id,
                    actor_email=r.actor_email,
                    action=r.action,
                    target=r.target,
                    result=r.result,
                    ip_address=r.ip_address,
                    details=r.details,
                    prev_hash=prev_h,
                )
                r._allow_hash_backfill = True  # type: ignore[attr-defined]
                r.prev_hash = prev_h
                r.entry_hash = expected_h
                updated_count += 1
                prev_h = expected_h
        if updated_count > 0:
            db.commit()
        return updated_count


def _resolve_org_chain_head_hash(db: Session, org_id: str) -> str:
    """Finds the current chain head hash for `org_id` by topological sink lookup."""
    rows = (
        _org_audit_rows_query(db, org_id)
        .order_by(AuditLogDB.created_at.asc(), AuditLogDB.id.asc())
        .all()
    )
    if not rows:
        return GENESIS_HASH

    hashed_rows = [r for r in rows if r.entry_hash]
    if len(hashed_rows) < len(rows):
        backfill_audit_hash_chain(db, org_id=org_id)
        rows = (
            _org_audit_rows_query(db, org_id)
            .order_by(AuditLogDB.created_at.asc(), AuditLogDB.id.asc())
            .all()
        )

    referenced_prev = {r.prev_hash for r in rows if r.prev_hash}
    tips = [r for r in rows if r.entry_hash and r.entry_hash not in referenced_prev]
    if tips:
        return str(tips[-1].entry_hash)
    last_row = rows[-1]
    if last_row.entry_hash:
        return str(last_row.entry_hash)
    return compute_audit_entry_hash(
        entry_id=last_row.id,
        org_id=last_row.org_id or org_id,
        actor_id=last_row.actor_id,
        actor_email=last_row.actor_email,
        action=last_row.action,
        target=last_row.target,
        result=last_row.result,
        ip_address=last_row.ip_address,
        details=last_row.details,
        prev_hash=last_row.prev_hash or GENESIS_HASH,
    )


def record_audit_event(
    db: Session,
    *,
    action: str,
    org_id: str = "org-default",
    actor_id: Optional[str] = None,
    actor_email: Optional[str] = None,
    target: Optional[str] = None,
    result: str = "SUCCESS",
    ip_address: Optional[str] = None,
    details: Optional[str] = None,
) -> Optional[AuditLogDB]:
    """Persists an append-only, cryptographically hash-chained audit log entry."""
    target_org = org_id or "org-default"
    with _AUDIT_CHAIN_LOCK:
        for attempt in range(3):
            try:
                _acquire_pg_audit_lock_if_needed(db, target_org)
                prev_hash = _resolve_org_chain_head_hash(db, target_org)
                entry_id = gen_uuid("aud")
                entry_hash = compute_audit_entry_hash(
                    entry_id=entry_id,
                    org_id=target_org,
                    actor_id=actor_id,
                    actor_email=actor_email,
                    action=action,
                    target=target,
                    result=result,
                    ip_address=ip_address,
                    details=details,
                    prev_hash=prev_hash,
                )
                entry = AuditLogDB(
                    id=entry_id,
                    org_id=target_org,
                    actor_id=actor_id,
                    actor_email=actor_email,
                    action=action,
                    target=target,
                    result=result,
                    ip_address=ip_address,
                    details=details,
                    prev_hash=prev_hash,
                    entry_hash=entry_hash,
                )
                db.add(entry)
                db.commit()
                db.refresh(entry)
                return entry
            except Exception as exc:
                try:
                    db.rollback()
                except Exception as rb_exc:
                    logger.debug("Audit DB rollback failed: %s", rb_exc)
                if attempt < 2 and (
                    "uq_audit_org_prev_hash" in str(exc) or "UNIQUE constraint failed" in str(exc)
                ):
                    continue
                logger.warning(f"Failed to write audit event '{action}': {exc}")
                return None
    return None


def verify_org_audit_chain(db: Session, org_id: str = "org-default") -> dict[str, Any]:
    """Verifies the cryptographic SHA-256 hash chain integrity of all audit logs for an organization."""
    target_org = org_id or "org-default"
    with _AUDIT_CHAIN_LOCK:
        rows = (
            _org_audit_rows_query(db, target_org)
            .order_by(AuditLogDB.created_at.asc(), AuditLogDB.id.asc())
            .all()
        )
        if not rows:
            return {
                "org_id": target_org,
                "valid": True,
                "total_records": 0,
                "verified_records": 0,
                "chain_head_hash": GENESIS_HASH,
                "broken_at_id": None,
                "reason": None,
                "message": "Audit log chain is empty (GENESIS).",
            }

        # 1. Verify each row's own entry_hash matches its canonical content + prev_hash
        for r in rows:
            expected_h = compute_audit_entry_hash(
                entry_id=r.id,
                org_id=r.org_id or target_org,
                actor_id=r.actor_id,
                actor_email=r.actor_email,
                action=r.action,
                target=r.target,
                result=r.result,
                ip_address=r.ip_address,
                details=r.details,
                prev_hash=r.prev_hash,
            )
            if not r.entry_hash or r.entry_hash != expected_h:
                return {
                    "org_id": target_org,
                    "valid": False,
                    "total_records": len(rows),
                    "verified_records": 0,
                    "chain_head_hash": None,
                    "broken_at_id": r.id,
                    "reason": "ENTRY_HASH_MISMATCH",
                    "message": f"Tampering detected on audit record '{r.id}': content does not match entry_hash.",
                }

        # 2. Verify topological chain continuity from GENESIS through all records (no forks, gaps, or deletions)
        by_prev: dict[str, AuditLogDB] = {}
        for r in rows:
            ph = r.prev_hash or ""
            if ph in by_prev:
                return {
                    "org_id": target_org,
                    "valid": False,
                    "total_records": len(rows),
                    "verified_records": 0,
                    "chain_head_hash": None,
                    "broken_at_id": r.id,
                    "reason": "CHAIN_FORK_DETECTED",
                    "message": f"Audit chain fork detected at record '{r.id}' (duplicate prev_hash).",
                }
            by_prev[ph] = r

        if GENESIS_HASH not in by_prev:
            return {
                "org_id": target_org,
                "valid": False,
                "total_records": len(rows),
                "verified_records": 0,
                "chain_head_hash": None,
                "broken_at_id": rows[0].id,
                "reason": "MISSING_GENESIS_RECORD",
                "message": "Audit chain is missing its GENESIS root record (initial record was deleted or altered).",
            }

        visited = 0
        curr_prev = GENESIS_HASH
        last_hash = GENESIS_HASH
        visited_ids: set[str] = set()
        while curr_prev in by_prev:
            node = by_prev[curr_prev]
            if node.id in visited_ids:
                break
            visited_ids.add(node.id)
            visited += 1
            last_hash = str(node.entry_hash)
            curr_prev = last_hash

        if visited != len(rows):
            unvisited = [r for r in rows if r.id not in visited_ids]
            broken_id = unvisited[0].id if unvisited else rows[-1].id
            return {
                "org_id": target_org,
                "valid": False,
                "total_records": len(rows),
                "verified_records": visited,
                "chain_head_hash": None,
                "broken_at_id": broken_id,
                "reason": "CHAIN_LINK_BROKEN",
                "message": f"Audit chain discontinuity detected before record '{broken_id}' (intermediate record deleted).",
            }

        return {
            "org_id": target_org,
            "valid": True,
            "total_records": len(rows),
            "verified_records": visited,
            "chain_head_hash": last_hash,
            "broken_at_id": None,
            "reason": None,
            "message": f"Verified {visited} immutable audit log record(s) in unbroken SHA-256 hash chain.",
        }


@event.listens_for(AuditLogDB, "before_update")
def _prevent_audit_log_update(mapper, connection, target: AuditLogDB) -> None:
    if getattr(target, "_allow_hash_backfill", False):
        target._allow_hash_backfill = False  # type: ignore[attr-defined]
        return
    state = inspect(target)
    for attr in state.attrs:
        hist = attr.history
        if hist.has_changes():
            raise ValueError(
                f"Security Violation: AuditLogDB is append-only and immutable (attempted to modify '{attr.key}' on '{target.id}')."
            )


@event.listens_for(AuditLogDB, "before_delete")
def _prevent_audit_log_delete(mapper, connection, target: AuditLogDB) -> None:
    raise ValueError(
        f"Security Violation: AuditLogDB is append-only and immutable (attempted to delete record '{target.id}')."
    )
