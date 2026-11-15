import logging
import os
from typing import Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.db.models import AuditLogDB

logger = logging.getLogger("zelqora.audit")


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
    """Persists an immutable audit log entry for security-sensitive operations."""
    try:
        entry = AuditLogDB(
            org_id=org_id or "org-default",
            actor_id=actor_id,
            actor_email=actor_email,
            action=action,
            target=target,
            result=result,
            ip_address=ip_address,
            details=details,
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return entry
    except Exception as exc:
        logger.warning(f"Failed to write audit event '{action}': {exc}")
        try:
            db.rollback()
        except Exception as rb_exc:
            logger.debug("Audit DB rollback failed: %s", rb_exc)
        return None
