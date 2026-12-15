"""Audit log exports (roadmap item 22, part A): where an organization's audit events are sent.

Admins only, like the audit log itself. URLs, Splunk tokens and signing secrets are stored encrypted and never
returned; a webhook's signing secret is shown once, when the export is created.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.rbac import require_role, scoped_query
from app.db.database import get_db
from app.db.models import AuditExportDB, AuditLogDB, UserDB
from app.services.alerting import encrypt_target, new_signing_secret
from app.services.audit import (
    get_client_ip,
    org_audit_rows_query,
    record_audit_event,
    resolve_org_chain_head_hash,
)
from app.services.audit_export import (
    MAX_EXPORTS_PER_ORG,
    export_url_hint,
    export_view,
    normalize_export_url,
    receiver_for,
    sample_event,
    send_events,
)

router = APIRouter()


class AuditExportSettings(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    # Required when creating. When updating, leave them out (or empty) to keep the stored ones.
    url: Optional[str] = Field(default=None, max_length=2048)
    splunk_token: Optional[str] = Field(default=None, max_length=200, pattern=r"^[\x21-\x7e]*$")
    # Empty: the token's default index.
    splunk_index: Optional[str] = Field(default=None, max_length=80, pattern=r"^([a-z0-9][a-z0-9_-]*)?$")
    enabled: bool = True

    @field_validator("name", "url", "splunk_token", "splunk_index", mode="before")
    @classmethod
    def _strip(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class AuditExportCreate(AuditExportSettings):
    kind: Literal["splunk", "webhook"]
    start: Literal["now", "beginning"] = "now"


def _own_export(db: Session, user: UserDB, export_id: str) -> AuditExportDB:
    row = scoped_query(db, AuditExportDB, user).filter(AuditExportDB.id == export_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Audit export not found.")
    return row


def _checked_url(kind: str, url: Optional[str]) -> str:
    try:
        return normalize_export_url(kind, url or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _stored_url(row: AuditExportDB) -> Optional[str]:
    try:
        return receiver_for(row).url
    except ValueError:
        return None


def _set_url(row: AuditExportDB, url: str) -> None:
    row.url_enc = encrypt_target(url)
    row.url_hint = export_url_hint(row.kind, url)


def _retry_now(row: AuditExportDB) -> None:
    row.failures = 0
    row.next_attempt_at = None


def _audit(db: Session, request: Request, user: UserDB, action: str, row: AuditExportDB, result: str = "SUCCESS") -> None:
    record_audit_event(
        db,
        action=action,
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"audit_export:{row.id}",
        result=result,
        ip_address=get_client_ip(request),
        details=f"name={row.name}, kind={row.kind}, enabled={row.enabled}",  # never the URL or a secret
    )


@router.get("/audit-logs/exports")
def list_audit_exports(db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))):
    rows = scoped_query(db, AuditExportDB, user).order_by(AuditExportDB.created_at.asc()).all()
    return {"exports": [export_view(db, r) for r in rows]}


@router.post("/audit-logs/exports", status_code=201)
def create_audit_export(
    body: AuditExportCreate, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    if scoped_query(db, AuditExportDB, user).count() >= MAX_EXPORTS_PER_ORG:
        raise HTTPException(status_code=400, detail=f"An organization can have at most {MAX_EXPORTS_PER_ORG} audit exports.")
    if body.kind == "splunk" and not body.splunk_token:
        raise HTTPException(status_code=400, detail="Splunk needs an HTTP Event Collector token.")
    url = _checked_url(body.kind, body.url)
    secret = body.splunk_token if body.kind == "splunk" else new_signing_secret()
    row = AuditExportDB(
        org_id=user.org_id,
        name=body.name,
        kind=body.kind,
        secret_enc=encrypt_target(secret),
        splunk_index=(body.splunk_index or None) if body.kind == "splunk" else None,
        enabled=body.enabled,
        created_by=user.email,
    )
    _set_url(row, url)
    if body.start == "now":
        # The first entry sent is then the one that records this export's creation.
        row.cursor_hash = resolve_org_chain_head_hash(db, user.org_id)
        head = org_audit_rows_query(db, user.org_id).filter(AuditLogDB.entry_hash == row.cursor_hash).first()
        row.cursor_at = head.created_at if head else None
    db.add(row)
    db.flush()
    _audit(db, request, user, "AUDIT_EXPORT_CREATED", row)
    db.commit()
    out = export_view(db, row)
    if body.kind == "webhook":
        out["signing_secret"] = secret  # shown once, like an API token
    return out


@router.put("/audit-logs/exports/{export_id}")
def update_audit_export(
    export_id: str,
    body: AuditExportSettings,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Changes an export. It keeps its place: entries written while it was paused are sent when it is turned back on."""
    row = _own_export(db, user, export_id)
    if body.url:
        url = _checked_url(row.kind, body.url)
        if row.kind == "splunk" and not body.splunk_token and url != _stored_url(row):
            # Otherwise the stored token, which nobody can read here, could be sent to any address.
            raise HTTPException(status_code=400, detail="Changing the Splunk address needs the token again.")
        _set_url(row, url)
    if row.kind == "splunk":
        if body.splunk_token:
            row.secret_enc = encrypt_target(body.splunk_token)
        row.splunk_index = body.splunk_index or None
    row.name = body.name
    row.enabled = body.enabled
    _retry_now(row)
    _audit(db, request, user, "AUDIT_EXPORT_UPDATED", row)
    db.commit()
    return export_view(db, row)


@router.delete("/audit-logs/exports/{export_id}")
def delete_audit_export(
    export_id: str, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    row = _own_export(db, user, export_id)
    _audit(db, request, user, "AUDIT_EXPORT_DELETED", row)
    db.delete(row)
    db.commit()
    return {"status": "deleted", "id": export_id}


@router.post("/audit-logs/exports/{export_id}/test")
async def test_audit_export(
    export_id: str, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    """Sends one test event. When it arrives, entries waiting after a failure are sent in the worker's next pass."""
    row = _own_export(db, user, export_id)
    try:
        receiver = receiver_for(row)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    error = await send_events(receiver, [sample_event(user.org_id, user.email)], is_test=True)
    if error is None:
        _retry_now(row)
    _audit(db, request, user, "AUDIT_EXPORT_TESTED", row, result="FAILURE" if error else "SUCCESS")
    db.commit()
    return {"delivered": error is None, "error": error}
