"""Inviting somebody to start an organization of their own (v5 item 24).

An ordinary invite adds a person to the sender's organization, where they see its clusters. This one is for a new
customer: the server's operator (app.services.server_operator) invites an address, and whoever signs up with the invite
becomes the admin of a new, empty organization on the sign-up plan. The account itself is created by
app.services.signup, as for every other sign-up.
"""

from __future__ import annotations

import hashlib
import secrets
import unicodedata
from datetime import timedelta
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.time_utils import utc_now
from app.db.models import NewOrgInviteDB, UserDB
from app.services.audit import record_audit_event
from app.services.mailer import is_email_address
from app.services.signup import INVITE_EMAILED, email_invite

MAX_NAME_LENGTH = 100


def _view(invite: NewOrgInviteDB) -> dict[str, Any]:
    return {
        "id": invite.id,
        "email": invite.email,
        "org_name": invite.org_name,
        "created_by": invite.created_by,
        "created_at": invite.created_at,
        "expires_at": invite.expires_at,
        "used_at": invite.used_at,
    }


def _organization_name(text: str) -> str:
    """The name on one line. The new admin types it to delete the organization, so nothing invisible may be in it."""
    name = " ".join(text.split())
    if not name or len(name) > MAX_NAME_LENGTH:
        raise HTTPException(status_code=400, detail=f"Give the organization a name of at most {MAX_NAME_LENGTH} characters.")
    if any(unicodedata.category(char) in ("Cc", "Cf", "Co", "Cs") for char in name):
        raise HTTPException(status_code=400, detail="The organization's name has characters that can't be shown.")
    return name


def list_new_org_invites(db: Session) -> list[dict[str, Any]]:
    return [_view(i) for i in db.query(NewOrgInviteDB).order_by(NewOrgInviteDB.created_at.desc()).all()]


def create_new_org_invite(
    db: Session, *, operator: UserDB, email: str, org_name: str, expires_hours: int, client_ip: Optional[str]
) -> dict[str, Any]:
    """Creates a single-use invite and emails it when a mail server is set. The token in the answer works too, but whoever
    uses that one confirms their address first."""
    address, name = email.strip().lower(), _organization_name(org_name)
    if not is_email_address(address):
        raise HTTPException(status_code=400, detail="That isn't a valid email address.")
    if db.query(UserDB.id).filter(UserDB.email == address).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This address already has an account, and an account belongs to one organization. Use another address, "
            "or remove the account from its organization first.",
        )
    raw_token = f"zq_inv_{secrets.token_urlsafe(24)}"
    invite = NewOrgInviteDB(
        org_name=name,
        email=address,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        created_by=operator.email,
        expires_at=utc_now() + timedelta(hours=expires_hours),
    )
    db.add(invite)
    db.commit()
    emailed, email_problem = email_invite(db, invite, operator)
    record_audit_event(
        db,
        action="NEW_ORG_INVITE_CREATE",
        org_id=operator.org_id,
        actor_id=operator.id,
        actor_email=operator.email,
        target=address,
        result="SUCCESS",
        ip_address=client_ip,
        details=f"organization={name}, invite_id={invite.id}" + (f", {INVITE_EMAILED}" if emailed else ""),
    )
    return {**_view(invite), "invite_token": raw_token, "emailed": emailed, "email_problem": email_problem}


def withdraw_new_org_invite(db: Session, *, operator: UserDB, invite_id: str, client_ip: Optional[str]) -> dict[str, str]:
    invite = db.get(NewOrgInviteDB, invite_id)
    if invite is None:
        raise HTTPException(status_code=404, detail="This invite no longer exists.")
    email, name = invite.email, invite.org_name
    # In one step, so an invite used at this moment stays in the list, with its organization.
    open_invite = db.query(NewOrgInviteDB).filter(NewOrgInviteDB.id == invite_id, NewOrgInviteDB.used_at.is_(None))
    if open_invite.delete(synchronize_session=False) != 1:
        db.rollback()
        raise HTTPException(status_code=400, detail="This invite was already used, so it can't be withdrawn.")
    db.commit()
    record_audit_event(
        db,
        action="NEW_ORG_INVITE_REVOKE",
        org_id=operator.org_id,
        actor_id=operator.id,
        actor_email=operator.email,
        target=email,
        result="SUCCESS",
        ip_address=client_ip,
        details=f"organization={name}, invite_id={invite_id}",
    )
    return {"status": "REVOKED", "invite_id": invite_id}
