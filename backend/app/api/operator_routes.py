"""What only the people who run this server may do (OPERATOR_EMAILS): invite somebody to start an organization, see how
the replacement of the encryption key goes, and try the email that tells them about problems of the server."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.models.schemas import NewOrgInviteCreate
from app.services.audit import get_client_ip
from app.services.encryption_key import key_status
from app.services.new_organizations import create_new_org_invite, list_new_org_invites, withdraw_new_org_invite
from app.services.server_operator import is_server_operator
from app.services.server_watch import alerts_status, send_test

router = APIRouter()


def require_server_operator(user: UserDB = Depends(require_role("admin"))) -> UserDB:
    if not is_server_operator(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the people who run this ZELQORA server can do this.",
        )
    return user


@router.get("/organization-invites")
def get_organization_invites(db: Session = Depends(get_db), _operator: UserDB = Depends(require_server_operator)):
    """The invites to start an organization, whoever of the operators made them."""
    return {"invites": list_new_org_invites(db)}


@router.post("/organization-invites")
def post_organization_invite(
    body: NewOrgInviteCreate,
    request: Request,
    db: Session = Depends(get_db),
    operator: UserDB = Depends(require_server_operator),
):
    """Invites somebody to start an organization of their own, as its admin."""
    return create_new_org_invite(
        db, operator=operator, email=body.email, org_name=body.org_name, expires_hours=body.expires_hours,
        client_ip=get_client_ip(request),
    )


@router.delete("/organization-invites/{org_invite_id}")
def delete_organization_invite(
    org_invite_id: str,
    request: Request,
    db: Session = Depends(get_db),
    operator: UserDB = Depends(require_server_operator),
):
    """Withdraws an invite nobody has used yet."""
    return withdraw_new_org_invite(db, operator=operator, invite_id=org_invite_id, client_ip=get_client_ip(request))


@router.get("/encryption-key")
def get_encryption_key_status(db: Session = Depends(get_db), _operator: UserDB = Depends(require_server_operator)):
    """How many stored secrets still need the previous ZELQORA_ENC_KEY, and which ones no key of this server reads."""
    return key_status(db)


@router.get("/server-alerts")
def get_server_alerts(_operator: UserDB = Depends(require_server_operator)):
    """Who is emailed when this server has a problem of its own, and whether it can send email."""
    return alerts_status()


@router.post("/server-alerts/test")
def post_server_alerts_test(db: Session = Depends(get_db), _operator: UserDB = Depends(require_server_operator)):
    """Sends a test email to everybody in OPERATOR_EMAILS."""
    db.rollback()  # no transaction stays open while the mail server answers
    sent, problem = send_test()
    if not sent:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"The test email wasn't sent. {problem}")
    return alerts_status()
