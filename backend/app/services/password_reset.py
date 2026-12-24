"""New passwords: forgotten ones (roadmap item 31, part B), and the change by a signed-in user (`change_password`).

1. `email_reset_link` emails the account's owner a link for an hour. The answer to the request is given before this runs and
   is always the same, so neither it nor its timing tells whether the address has an account.
2. `reset_password` takes the link's token and a new password. It ends every session of the account and signs nobody in:
   the user signs in with the new password, and with their second factor if they have one.

The token is signed and names the account's session version, which a new password raises: that is what makes the link work
once, and ends the other links that were sent. Nothing has to be stored for it.

An account that signs in through single sign-on gets no link: with a password it could still sign in after the identity
provider removed its user.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.password_policy import password_policy_violation
from app.core.security import create_access_token, decode_access_token, get_password_hash
from app.core.time_utils import utc_now
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, UserDB
from app.services.audit import record_audit_event
from app.services.mailer import send_email, smtp_settings
from app.services.saml_service import sp_base_url
from app.services.scim import active_sso
from app.services.sessions import is_current_session, session_version

logger = logging.getLogger("zelqora.password_reset")

RESET_TTL = timedelta(hours=1)
RESET_TOKEN_TYPE = "password_reset"  # no other endpoint accepts it
# Anyone can ask for a link to anyone's address. More requests get the same answer, but no email.
MAX_RESET_EMAILS_PER_HOUR = 5
REQUEST_ACTION = "AUTH_PASSWORD_RESET_REQUEST"

_LINK_INVALID = "This link has expired or was already used. Ask for a new one with \"Forgot password?\" on the sign-in page."


def require_reset_email() -> None:
    """Refuses (503) when this server can't send the link, whoever asks."""
    if smtp_settings() is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="This server can't send email, so passwords can't be reset here. Ask the operator to set a new one.",
        )
    sp_base_url()


def _uses_sso(db: Session, user: UserDB) -> bool:
    """Only while the organization's single sign-on is on: without it, a password is the user's only way in."""
    return bool(user.oidc_sub or user.scim_external_id) and bool(active_sso(db, user.org_id))


def _message(db: Session, user: UserDB) -> tuple[str, str]:
    if user.is_active is False:
        return "suspended", (
            "Somebody asked to reset the password of your ZELQORA account. The account is suspended, so its password can't be "
            "reset. An admin of your organization can reactivate it.\n"
        )
    if _uses_sso(db, user):
        return "sso", (
            "Somebody asked to reset the password of your ZELQORA account. You sign in through your company's single "
            f"sign-on, so there is no password to reset. Sign in with it here:\n\n{sp_base_url()}\n"
        )
    token = create_access_token(
        {"sub": user.id, "email": user.email, "sv": session_version(user), "token_type": RESET_TOKEN_TYPE}, RESET_TTL
    )
    return "link", (
        "Somebody asked to reset the password of your ZELQORA account. If it was you, open this link and choose a new one:\n\n"
        f"{sp_base_url()}/auth/reset#token={token}\n\n"
        "It works once, for an hour. If it wasn't you, ignore this email: your password hasn't changed.\n"
    )


def email_reset_link(email: str, client_ip: Optional[str]) -> None:
    """Runs after the request was answered, so it has its own database session and only logs what goes wrong."""
    try:
        with SessionLocal() as db:
            user = db.query(UserDB).filter(UserDB.email == email).first()
            if user is None:
                return
            recent = db.query(AuditLogDB).filter(
                AuditLogDB.org_id == user.org_id,
                AuditLogDB.action == REQUEST_ACTION,
                AuditLogDB.target == user.id,
                AuditLogDB.created_at > utc_now() - timedelta(hours=1),
            )
            if recent.count() >= MAX_RESET_EMAILS_PER_HOUR:
                return
            org_id, user_id = user.org_id, user.id
            kind, body = _message(db, user)
            db.commit()  # no transaction stays open while the mail server is waited for
            sent, _error = send_email(email, "Reset your ZELQORA password", body)
            # Whoever asked isn't signed in: the entry names the account as its target, not as the one who acted.
            record_audit_event(
                db,
                action=REQUEST_ACTION,
                org_id=org_id,
                target=user_id,
                result="SUCCESS" if sent else "FAILURE",
                ip_address=client_ip,
                details=f"email={kind}",
            )
    except Exception:
        logger.exception("A password reset email could not be prepared")


def set_password(db: Session, user: UserDB, password: str) -> bool:
    """Sets the password, ends the account's sessions and commits. False when another change came first."""
    changed = (
        db.query(UserDB)
        .filter(UserDB.id == user.id, UserDB.session_version == session_version(user))
        .update(
            {"hashed_password": get_password_hash(password), "session_version": UserDB.session_version + 1},
            synchronize_session=False,
        )
    )
    db.commit()  # the caller's `user` is read again when it is next used
    return changed == 1


def _require_acceptable(user: UserDB, password: str) -> None:
    reason = password_policy_violation(password, email=user.email)
    if reason:
        raise HTTPException(status_code=422, detail=reason)


def change_password(db: Session, user: UserDB, *, current: str, password: str, client_ip: Optional[str]) -> None:
    """Sets the password a signed-in user chose, once the caller has checked the current one, and ends every session of
    the account. This includes the user's own: the caller starts a new one."""
    _require_acceptable(user, password)
    if password == current:
        raise HTTPException(status_code=422, detail="This is already your password. Choose a different one.")
    if not set_password(db, user, password):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Your password was just changed elsewhere. Sign in again.")
    record_audit_event(
        db,
        action="AUTH_PASSWORD_CHANGE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=user.id,
        ip_address=client_ip,
        details="sessions_ended=true",
    )


def reset_password(db: Session, *, token: str, password: str, client_ip: Optional[str]) -> UserDB:
    """Sets the new password of the account the emailed link belongs to."""
    payload = decode_access_token(token)
    user = db.get(UserDB, payload["sub"]) if payload and payload.get("token_type") == RESET_TOKEN_TYPE and "sub" in payload else None
    # Checked again: since the email, the account may have been suspended, moved to single sign-on or to another address.
    if (
        user is None
        or not is_current_session(payload, user)
        or user.email != payload.get("email")
        or user.is_active is False
        or _uses_sso(db, user)
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_LINK_INVALID)
    _require_acceptable(user, password)
    if not set_password(db, user, password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_LINK_INVALID)
    record_audit_event(
        db,
        action="AUTH_PASSWORD_RESET",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=user.id,
        ip_address=client_ip,
        details="sessions_ended=true",
    )
    return user


def email_password_changed(email: str, *, by_link: bool) -> None:
    """Tells the owner, who may not be the one who changed it. Runs after the request was answered."""
    if by_link:
        ended = "every device was signed out"
        advice = "somebody else can read your email: secure your mailbox first, then reset your ZELQORA password"
    else:
        ended = "every other device was signed out"
        advice = "somebody else knew your password: choose a new one with \"Forgot password?\" on the sign-in page"
    send_email(
        email,
        "Your ZELQORA password was changed",
        f"The password of your ZELQORA account was just changed, and {ended}.\n\n"
        f"If it wasn't you, {advice} and tell an admin of your organization.\n",
    )
