import logging
from typing import Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.db.models import AuditLogDB

logger = logging.getLogger("zelqora.audit")


def get_client_ip(request: Optional[Request]) -> Optional[str]:
    """Extracts the client IP address from the request headers or socket."""
    if not request:
        return None
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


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
        except Exception:
            pass
        return None
