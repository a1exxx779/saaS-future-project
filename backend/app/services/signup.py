"""Sign-up with a password (roadmap item 31).

With email set up (SMTP_HOST, SMTP_FROM), an account is only created once its address is confirmed:

1. `start_signup` stores the sign-up in `pending_signups` and emails a link that works once, for 24 hours.
2. `confirm_signup` takes the link's token and the password chosen at sign-up, and creates the account. The password is
   needed because anyone can sign up with somebody else's address: if the link alone were enough, the owner opening it
   would switch on an account whose password a stranger chose.

An unconfirmed sign-up doesn't hold the address: others can sign up with it, and the first to confirm gets it. The answer
to a sign-up is the same whether or not the address has an account; its owner gets an email that says so.

Somebody who opens an invite ZELQORA emailed has already shown the address is theirs, so they skip step 2. The token shown to
the admin doesn't prove that, so the emailed link has its own.

Without email, development creates the account at once and every other environment refuses to sign anybody up.

With SIGNUP_INVITE_ONLY on, nobody signs up without an invite, so nobody starts an organization of their own; the operator
still can (`app.manage_users`).
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import uuid
from datetime import timedelta
from typing import Optional, Union
from urllib.parse import urlencode

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.secret_policy import is_dev_environment
from app.core.security import get_password_hash, verify_password
from app.core.time_utils import parse_utc_datetime, utc_now
from app.db.models import AuditLogDB, NewOrgInviteDB, OrgInviteDB, PendingSignupDB, UserDB, gen_uuid
from app.models.schemas import UserRegister
from app.services.mailer import is_email_address, send_email, smtp_settings
from app.services.organizations import create_organization
from app.services.plans import require_room_for_user
from app.services.saml_service import sp_base_url

logger = logging.getLogger("zelqora.signup")

CONFIRM_TTL = timedelta(hours=24)
ROLES = ("viewer", "operator", "admin")
# Sign-ups anyone may start for one address in an hour: each sends an email to somebody who may not have asked for it.
MAX_SIGNUP_EMAILS_PER_HOUR = 5
# Invites ZELQORA emails for one organization in a day, in all and to one address. More can be made, but not emailed.
MAX_INVITE_EMAILS_PER_DAY = 50
MAX_INVITE_EMAILS_PER_ADDRESS = 5
INVITE_EMAILED = "emailed=true"  # in the audit entry of an emailed invite, which the two limits count
INVITE_ACTIONS = ("ORG_INVITE_CREATE", "NEW_ORG_INVITE_CREATE")
# Into the sender's organization, or to start a new one (app.services.new_organizations).
Invite = Union[OrgInviteDB, NewOrgInviteDB]
# The one-click demo admin (AuthModal.tsx): its address has no mailbox, and only development offers it.
DEMO_ADMIN_EMAIL = "admin@zelqora.io"

_INVITE_ONLY = "Accounts here are by invitation only. Ask an admin of your organization to invite you."
_ALREADY_EXISTS = "User with this email already exists."
_LINK_INVALID = (
    "This confirmation link has expired or was already used. If you confirmed your address before, sign in. "
    "Otherwise, sign up again to get a new link."
)


def invite_only() -> bool:
    """Whether signing up needs an invite (SIGNUP_INVITE_ONLY). A value that isn't clearly "no" counts as yes: a typo
    must not open the server to everybody."""
    return os.getenv("SIGNUP_INVITE_ONLY", "").strip().lower() not in ("", "0", "false", "no", "off")


def _hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8", "replace")).hexdigest()


def _refuse(detail: str, code: int = status.HTTP_400_BAD_REQUEST) -> HTTPException:
    return HTTPException(status_code=code, detail=detail)


def _link(path: str, **params: str) -> str:
    """An app link with its secret in the fragment, which browsers don't send: it stays out of servers' logs."""
    return f"{sp_base_url()}{path}#{urlencode(params)}"


# --- invites ---------------------------------------------------------------------------------------------------


def _require_open(invite: Optional[Invite], email: str) -> Invite:
    if invite is None:
        raise _refuse("Invalid organization invite token.")
    if invite.used_at:
        raise _refuse("Organization invite token has already been used.")
    expires_at = parse_utc_datetime(invite.expires_at)
    if expires_at is None or expires_at <= utc_now():
        raise _refuse("Organization invite token has expired.")
    if invite.email and invite.email.lower() != email:
        raise _refuse("Invite token is bound to a different email address.", status.HTTP_403_FORBIDDEN)
    return invite


def _find_invite(db: Session, raw_token: Optional[str], email: str) -> tuple[Optional[Invite], bool]:
    """The open invite for the token, and whether the token is the one ZELQORA emailed to `email`."""
    if not raw_token or not raw_token.strip():
        return None, False
    token_hash = _hash(raw_token)
    invite = None
    for model in (OrgInviteDB, NewOrgInviteDB):
        invite = invite or db.query(model).filter(or_(model.token_hash == token_hash, model.email_token_hash == token_hash)).first()
    invite = _require_open(invite, email)
    return invite, bool(invite.email) and invite.email_token_hash == token_hash


def _invite_email_refusal(db: Session, org_id: str, email: str) -> Optional[str]:
    """Why ZELQORA won't email this invite, or None. An invite reaches somebody who didn't ask for it, so it is limited;
    the audit log is counted because revoking an invite deletes its row."""
    sent = db.query(AuditLogDB).filter(
        AuditLogDB.org_id == org_id,
        AuditLogDB.action.in_(INVITE_ACTIONS),
        AuditLogDB.created_at > utc_now() - timedelta(days=1),
        AuditLogDB.details.contains(INVITE_EMAILED),
    )
    if sent.count() >= MAX_INVITE_EMAILS_PER_DAY:
        return f"ZELQORA emails at most {MAX_INVITE_EMAILS_PER_DAY} invites a day for one organization."
    if sent.filter(AuditLogDB.target == email).count() >= MAX_INVITE_EMAILS_PER_ADDRESS:
        return "This address was already emailed several invites today."
    return None


def email_invite(db: Session, invite: Invite, sender: UserDB) -> tuple[bool, Optional[str]]:
    """Emails a committed invite to its address. Returns whether it was sent and, if it should have been, why not."""
    if not invite.email or smtp_settings() is None:
        return False, None
    starts_org, invited_by = isinstance(invite, NewOrgInviteDB), sender.email
    problem = _invite_email_refusal(db, sender.org_id, invite.email)
    if problem:
        return False, problem
    raw_token = f"zq_inv_{secrets.token_urlsafe(32)}"
    try:
        link = _link("/auth/invite", token=raw_token, email=invite.email, **({"new_org": "1"} if starts_org else {}))
    except HTTPException as exc:  # the operator hasn't set the public address
        return False, str(exc.detail)
    invite.email_token_hash = _hash(raw_token)
    email, expires_at = invite.email, parse_utc_datetime(invite.expires_at)
    role = "admin" if starts_org else invite.role
    db.commit()
    # Only the inviter's own address: names are free text, and would let anyone word an email that ZELQORA sends.
    inviter = invited_by if is_email_address(invited_by) else "An organization admin"
    what = (
        "to use ZELQORA. You get an organization of your own, with only your clusters and the people you invite, and are its admin."
        if starts_org
        else f"to join their organization on ZELQORA, as {role}."
    )
    sent, _error = send_email(
        email,
        "You're invited to ZELQORA",
        f"{inviter} invited you {what}\n\n"
        f"Open this link to create your account:\n\n{link}\n\n"
        f"It works once, until {expires_at:%d %B %Y %H:%M} UTC. If you don't know the sender, ignore this email.\n",
    )
    return sent, None if sent else "The email couldn't be sent."


# --- accounts --------------------------------------------------------------------------------------------------


def _claim_invite(db: Session, invite: Invite) -> None:
    model = type(invite)
    claimed = (
        db.query(model)
        .filter(model.id == invite.id, model.used_at.is_(None))
        .update({"used_at": utc_now()}, synchronize_session=False)
    )
    if claimed != 1:
        db.rollback()
        raise _refuse("Organization invite token has already been used.")


def create_account(
    db: Session,
    *,
    email: str,
    hashed_password: str,
    full_name: Optional[str],
    invite: Optional[Invite] = None,
    org_id: Optional[str] = None,
    role: str = "viewer",
) -> UserDB:
    """Creates the account and commits: in the invite's organization, in `org_id` with `role` (the operator's command), or
    as the admin of a new one, which the server operator's invite names. All of it happens in this transaction: if
    anything fails, neither the user nor the organization is kept."""
    new_org_name = cluster_ids_json = None
    if isinstance(invite, NewOrgInviteDB):
        new_org_name = invite.org_name
        _claim_invite(db, invite)
    elif invite is not None:
        org_id, role = invite.org_id, invite.role if invite.role in ROLES else "viewer"
        cluster_ids_json = invite.cluster_ids_json
    if org_id is not None:
        require_room_for_user(db, org_id)  # before the invite is used up, so it still works once there is room
        if invite is not None:
            _claim_invite(db, invite)
    else:
        display_name = (full_name or "").strip() or email.split("@")[0]
        org_id = create_organization(db, new_org_name or f"{display_name}'s organization").id
        role = "admin"
        if new_org_name is not None:
            db.query(NewOrgInviteDB).filter(NewOrgInviteDB.id == invite.id).update({"org_id": org_id}, synchronize_session=False)
    user = UserDB(
        id=f"usr-{uuid.uuid4().hex[:8]}",
        email=email,
        hashed_password=hashed_password,
        full_name=full_name or email.split("@")[0].capitalize(),
        org_id=org_id,
        role=role,
        cluster_ids_json=cluster_ids_json,
    )
    db.add(user)
    # Other sign-ups for the address can't be confirmed any more.
    db.query(PendingSignupDB).filter(PendingSignupDB.email == email).delete(synchronize_session=False)
    try:
        db.commit()
    except IntegrityError as exc:  # the address was taken since it was looked up
        db.rollback()
        raise _refuse(_ALREADY_EXISTS) from exc
    db.refresh(user)
    return user


def start_signup(db: Session, req: UserRegister) -> Optional[UserDB]:
    """The new account, or None when a confirmation email was sent instead."""
    email = req.email.lower()
    invite, address_proven = _find_invite(db, req.invite_token, email)
    if invite is None and invite_only():
        raise _refuse(_INVITE_ONLY, status.HTTP_403_FORBIDDEN)
    by_email = smtp_settings() is not None and not (is_dev_environment() and email == DEMO_ADMIN_EMAIL)
    if not address_proven and not by_email and not is_dev_environment():
        raise _refuse(
            "Sign-up isn't available on this server: it can't send the email that confirms your address. The operator "
            "must set SMTP_HOST and SMTP_FROM.",
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    if by_email and not is_email_address(email):
        raise _refuse("Invalid email address format.")
    exists = db.query(UserDB.id).filter(UserDB.email == email).first() is not None
    if not by_email or address_proven:
        if exists:
            raise _refuse(_ALREADY_EXISTS)
        return create_account(
            db, email=email, hashed_password=get_password_hash(req.password), full_name=req.full_name, invite=invite
        )
    _send_confirmation(db, req, email, invite.id if invite else None, exists)
    return None


def _send_confirmation(db: Session, req: UserRegister, email: str, invite_id: Optional[str], exists: bool) -> None:
    """Stores the sign-up and sends its email. An address that has an account goes through the same steps, so neither
    the answer nor its timing tells the two apart; its link is never sent."""
    now = utc_now()
    recent = db.query(PendingSignupDB).filter(
        PendingSignupDB.email == email, PendingSignupDB.created_at > now - timedelta(hours=1)
    )
    if recent.count() >= MAX_SIGNUP_EMAILS_PER_HOUR:
        raise _refuse(
            "Several emails were sent to this address in the last hour. Check its inbox and spam folder, or try again later.",
            status.HTTP_429_TOO_MANY_REQUESTS,
        )
    raw_token = f"zq_confirm_{secrets.token_urlsafe(32)}"
    link = _link("/auth/confirm", token=raw_token)
    pending_id = gen_uuid("signup")
    db.add(PendingSignupDB(
        id=pending_id,
        email=email,
        hashed_password=get_password_hash(req.password),
        full_name=req.full_name,
        invite_id=invite_id,
        token_hash=_hash(raw_token),
        created_at=now,
        expires_at=now + CONFIRM_TTL,
    ))
    db.commit()  # no transaction stays open while the mail server is waited for
    if exists:
        subject = "You already have a ZELQORA account"
        body = (
            "Somebody signed up to ZELQORA with this email address, but it already has an account.\n\n"
            f"If it was you, sign in with it instead, or choose \"Forgot password?\" there:\n\n{sp_base_url()}\n\n"
            "If it wasn't you, there is nothing to do: your account hasn't changed.\n"
        )
    else:
        subject = "Confirm your email address for ZELQORA"
        body = (
            "Somebody signed up to ZELQORA with this email address. If it was you, open this link and enter the password "
            f"you chose:\n\n{link}\n\n"
            "It works once, for 24 hours. If it wasn't you, ignore this email: no account is created.\n"
        )
    sent, _error = send_email(email, subject, body)
    if not sent:
        db.query(PendingSignupDB).filter(PendingSignupDB.id == pending_id).delete(synchronize_session=False)
        db.commit()
        raise _refuse("The confirmation email couldn't be sent. Try again in a few minutes.", status.HTTP_502_BAD_GATEWAY)


def find_pending(db: Session, raw_token: str) -> PendingSignupDB:
    """The sign-up the link belongs to, while it can still be confirmed."""
    pending = db.query(PendingSignupDB).filter(PendingSignupDB.token_hash == _hash(raw_token)).first()
    if pending is None or parse_utc_datetime(pending.expires_at) <= utc_now():
        raise _refuse(_LINK_INVALID)
    return pending


def confirm_signup(db: Session, pending: PendingSignupDB) -> UserDB:
    """Creates the account of a sign-up whose link was opened and whose password was entered."""
    email, hashed_password, full_name, invite_id = (
        pending.email, pending.hashed_password, pending.full_name, pending.invite_id,
    )
    invite = None
    if invite_id:
        try:
            invite = _require_open(db.get(OrgInviteDB, invite_id) or db.get(NewOrgInviteDB, invite_id), email)
        except HTTPException as exc:
            raise _refuse(
                "Your address is right, but the invite you signed up with was used, revoked or has expired. "
                "Ask for a new one, then sign up again."
            ) from exc
    elif invite_only():  # signed up before the setting was turned on
        raise _refuse(_INVITE_ONLY, status.HTTP_403_FORBIDDEN)
    # Deleting the row is what makes the link work once: of two requests, one deletes it.
    if db.query(PendingSignupDB).filter(PendingSignupDB.id == pending.id).delete(synchronize_session=False) != 1:
        db.rollback()
        raise _refuse(_LINK_INVALID)
    return create_account(db, email=email, hashed_password=hashed_password, full_name=full_name, invite=invite)


def awaits_confirmation(db: Session, email: str, password: str) -> bool:
    """Whether this is the address and password of an unconfirmed sign-up (the latest one), to tell the person who
    signs in too early what is missing. It says nothing about an account: signing up works the same with and without."""
    pending = (
        db.query(PendingSignupDB)
        .filter(PendingSignupDB.email == email, PendingSignupDB.expires_at > utc_now())
        .order_by(PendingSignupDB.created_at.desc())
        .first()
    )
    return pending is not None and verify_password(password, pending.hashed_password)


def purge_expired_signups(db: Session) -> int:
    """Deletes the addresses and password hashes of people who never confirmed."""
    deleted = db.query(PendingSignupDB).filter(PendingSignupDB.expires_at <= utc_now()).delete(synchronize_session=False)
    db.commit()
    return deleted
