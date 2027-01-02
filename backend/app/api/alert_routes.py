"""Alert destinations per organization (roadmap item 5): where alerts for this org's clusters are sent.

Members can see the destinations (targets masked); admins add, change and delete them; operators and admins can send
a test message. Targets are validated per channel and stored encrypted.
"""

from __future__ import annotations

import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.cluster_access import only_allowed_clusters
from app.core.rbac import require_role, scoped_query
from app.db.database import get_db
from app.db.models import AlertDestinationDB, ClusterDB, UserDB
from app.services.alerting import (
    MAX_DESTINATIONS_PER_ORG,
    Alert,
    decode_list,
    deliver,
    destination_view,
    encrypt_target,
    new_signing_secret,
    normalize_target,
    smtp_settings,
    target_hint,
)
from app.services.audit import get_client_ip, record_audit_event

router = APIRouter()

Channel = Literal["slack", "teams", "discord", "webhook", "email"]
Severity = Literal["INFO", "WARNING", "HIGH", "CRITICAL"]
Event = Literal["incident", "agent_offline"]
Persona = Literal["devops_witty", "executive", "standard"]


class AlertDestinationBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    channel: Channel
    # Required when creating. When updating, leave it out (or empty) to keep the current target.
    target: Optional[str] = Field(default=None, max_length=4096)
    min_severity: Severity = "WARNING"
    all_clusters: bool = True
    cluster_ids: list[str] = Field(default_factory=list, max_length=500)
    events: list[Event] = Field(default_factory=lambda: ["incident", "agent_offline"], min_length=1)
    persona: Persona = "devops_witty"
    enabled: bool = True


def _own_destination(db: Session, user: UserDB, destination_id: str) -> AlertDestinationDB:
    row = scoped_query(db, AlertDestinationDB, user).filter(AlertDestinationDB.id == destination_id).first()
    if row is None or not only_allowed_clusters([destination_view(row)], user):
        raise HTTPException(status_code=404, detail="Alert destination not found.")
    return row


def _clean_cluster_ids(db: Session, user: UserDB, body: AlertDestinationBody) -> list[str]:
    if body.all_clusters:
        return []
    wanted = list(dict.fromkeys(c.strip() for c in body.cluster_ids if c and c.strip()))
    if not wanted:
        raise HTTPException(status_code=400, detail="Choose at least one cluster, or send alerts for all clusters.")
    known = {c for (c,) in scoped_query(db, ClusterDB, user).with_entities(ClusterDB.id).filter(ClusterDB.id.in_(wanted)).all()}
    unknown = [c for c in wanted if c not in known]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown cluster(s): {', '.join(unknown[:5])}.")
    return wanted


def _apply(row: AlertDestinationDB, body: AlertDestinationBody, cluster_ids: list[str]) -> None:
    row.name = body.name.strip()
    row.min_severity = body.min_severity
    row.all_clusters = body.all_clusters
    row.cluster_ids_json = json.dumps(cluster_ids)
    row.events_json = json.dumps(list(dict.fromkeys(body.events)))
    row.persona = body.persona
    row.enabled = body.enabled


def _audit(db: Session, request: Request, user: UserDB, action: str, row: AlertDestinationDB, result: str = "SUCCESS", extra: str = "") -> None:
    record_audit_event(
        db,
        action=action,
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"alert_destination:{row.id}",
        result=result,
        ip_address=get_client_ip(request),
        details=f"name={row.name}, channel={row.channel}{extra}",  # never the target
    )


@router.get("/alerts/capabilities")
def alert_capabilities(user: UserDB = Depends(require_role("viewer"))):
    return {"channels": ["slack", "teams", "discord", "webhook", "email"], "email_available": smtp_settings() is not None}


@router.get("/alerts/destinations")
def list_alert_destinations(db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    rows = scoped_query(db, AlertDestinationDB, user).order_by(AlertDestinationDB.created_at.asc()).all()
    return {"destinations": only_allowed_clusters([destination_view(r) for r in rows], user)}


@router.post("/alerts/destinations", status_code=201)
def create_alert_destination(
    body: AlertDestinationBody, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    if scoped_query(db, AlertDestinationDB, user).count() >= MAX_DESTINATIONS_PER_ORG:
        raise HTTPException(status_code=400, detail=f"An organization can have at most {MAX_DESTINATIONS_PER_ORG} alert destinations.")
    try:
        target = normalize_target(body.channel, body.target or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    cluster_ids = _clean_cluster_ids(db, user, body)
    row = AlertDestinationDB(org_id=user.org_id, channel=body.channel, created_by=user.email)
    row.target_enc = encrypt_target(target)
    row.target_hint = target_hint(body.channel, target)
    signing_secret = new_signing_secret() if body.channel == "webhook" else None
    if signing_secret:
        row.signing_secret_enc = encrypt_target(signing_secret)
    _apply(row, body, cluster_ids)
    db.add(row)
    db.flush()
    _audit(db, request, user, "ALERT_DESTINATION_CREATED", row)
    db.commit()
    db.refresh(row)
    out = destination_view(row)
    if signing_secret:
        out["signing_secret"] = signing_secret  # shown once, like an API token
    return out


@router.put("/alerts/destinations/{destination_id}")
def update_alert_destination(
    destination_id: str,
    body: AlertDestinationBody,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    row = _own_destination(db, user, destination_id)
    if body.channel != row.channel and not (body.target or "").strip():
        raise HTTPException(status_code=400, detail="Changing the channel needs a new target.")
    signing_secret = None
    if (body.target or "").strip():
        try:
            target = normalize_target(body.channel, body.target or "")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        row.target_enc = encrypt_target(target)
        row.target_hint = target_hint(body.channel, target)
    if body.channel != row.channel:
        if body.channel == "webhook":
            signing_secret = new_signing_secret()
            row.signing_secret_enc = encrypt_target(signing_secret)
        else:
            row.signing_secret_enc = None
        row.channel = body.channel
    _apply(row, body, _clean_cluster_ids(db, user, body))
    _audit(db, request, user, "ALERT_DESTINATION_UPDATED", row)
    db.commit()
    db.refresh(row)
    out = destination_view(row)
    if signing_secret:
        out["signing_secret"] = signing_secret
    return out


@router.delete("/alerts/destinations/{destination_id}")
def delete_alert_destination(
    destination_id: str, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    row = _own_destination(db, user, destination_id)
    _audit(db, request, user, "ALERT_DESTINATION_DELETED", row)
    db.delete(row)
    db.commit()
    return {"status": "deleted", "id": destination_id}


@router.post("/alerts/destinations/{destination_id}/test")
async def test_alert_destination(
    destination_id: str, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("operator"))
):
    from app.core.crypto import decrypt_secret
    from app.core.time_utils import utc_now

    row = _own_destination(db, user, destination_id)
    target = decrypt_secret(row.target_enc)
    if not target:
        raise HTTPException(status_code=409, detail="This destination's target can't be read; enter it again.")
    clusters = scoped_query(db, ClusterDB, user)
    cluster_ids = decode_list(row.cluster_ids_json)
    cluster = (clusters.filter(ClusterDB.id.in_(cluster_ids)) if cluster_ids else clusters).first()
    alert = Alert(
        org_id=user.org_id,
        cluster_id=cluster.id if cluster else "test",
        cluster_name=cluster.name if cluster else "Test cluster",
        event="incident",
        severity="INFO",
        issue_type="TEST",
        summary=f"Test message for the '{row.name}' alert destination, sent by {user.email}.",
        details=["If you can read this, alerts for this organization reach this destination."],
    )
    dest = {
        "id": row.id,
        "channel": row.channel,
        "target": target,
        "persona": row.persona,
        "signing_secret": decrypt_secret(row.signing_secret_enc) if row.signing_secret_enc else None,
    }
    delivered, error = await deliver(dest, alert, is_test=True)
    row.last_delivery_at = utc_now()
    row.last_delivery_ok = delivered
    row.last_delivery_error = None if delivered else (error or "Delivery failed")[:300]
    _audit(db, request, user, "ALERT_DESTINATION_TESTED", row, result="SUCCESS" if delivered else "FAILURE")
    db.commit()
    return {"delivered": delivered, "error": error}
