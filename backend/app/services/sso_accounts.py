"""The account a single sign-on (OIDC or SAML) identity signs in to: found by its bound identity, linked by email in the
same organization, or created on first sign-in when the organization allows it."""

from __future__ import annotations

import secrets
import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.security import get_password_hash
from app.db.models import UserDB
from app.services.audit import record_audit_event
from app.services.org_admin_service import follow_changed_email
from app.services.organizations import ensure_organization
from app.services.plans import require_room_for_user
from app.services.server_operator import is_operator_address


def sign_in_sso_identity(
    db: Session,
    *,
    org_id: str,
    issuer: str,
    subject: str,
    email: str,
    full_name: str,
    cfg: dict[str, Any],
    protocol: str,
    audit_action: str,
    audit_target: str,
    client_ip: str | None = None,
) -> UserDB:
    """Returns the organization's account for an identity the identity provider vouched for.

    The identity is bound by (issuer, subject), stored in `users.oidc_issuer` / `users.oidc_sub` for both protocols.
    An account in another organization is never taken over, a suspended one never signs in, and one bound to a
    different identity is refused. `cfg` supplies `allowed_domains`, `auto_provision` and `default_role`.
    `protocol` ("OIDC" or "SAML") names the sign-in in error messages.
    """
    allowed_domains = cfg.get("allowed_domains") or []
    email_domain = email.split("@")[-1]
    if allowed_domains and email_domain not in allowed_domains:
        raise HTTPException(
            status_code=403,
            detail=f"Email domain '{email_domain}' is not permitted for organization '{org_id}' SSO.",
        )

    user = (
        db.query(UserDB)
        .filter(
            UserDB.org_id == org_id,
            UserDB.oidc_issuer == issuer,
            UserDB.oidc_sub == subject,
        )
        .first()
    )
    matched_by_subject = user is not None
    if user is None:
        user = db.query(UserDB).filter(UserDB.email == email).first()

    if is_operator_address(email) or (user is not None and is_operator_address(user.email)):
        # An organization's identity provider says who its people are. It must not decide who runs the server.
        raise HTTPException(status_code=403, detail="This address can't use single sign-on here. Sign in with its password.")
    if user is not None:
        if user.org_id != org_id:
            raise HTTPException(
                status_code=403,
                detail="This email belongs to a different organization.",
            )
        if user.is_active is False:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account has been suspended by an organization administrator.",
            )
        if user.oidc_sub and (user.oidc_sub != subject or (user.oidc_issuer and user.oidc_issuer != issuer)):
            raise HTTPException(
                status_code=403,
                detail=f"{protocol} identity subject does not match the bound organization account.",
            )
        dirty_user = False
        if not user.oidc_sub or user.oidc_issuer != issuer:
            user.oidc_issuer = issuer
            user.oidc_sub = subject
            dirty_user = True
        if matched_by_subject and user.email != email:
            email_conflict = db.query(UserDB).filter(UserDB.email == email, UserDB.id != user.id).first()
            if email_conflict is None:
                follow_changed_email(db, org_id, user.email, email)
                user.email = email
                dirty_user = True
        if dirty_user:
            db.commit()
            db.refresh(user)
    else:
        if not cfg.get("auto_provision", True):
            raise HTTPException(
                status_code=403,
                detail="Just-in-time provisioning is disabled for this organization. Ask an admin to invite you first.",
            )
        # SSO set up through OIDC_* settings names its organization in OIDC_DEFAULT_ORG_ID, which the operator
        # chose, so it may not exist yet; an organization's saved SSO settings can only exist for one that does.
        ensure_organization(db, org_id)
        require_room_for_user(db, org_id)
        user = UserDB(
            id=f"usr-{uuid.uuid4().hex[:8]}",
            email=email,
            hashed_password=get_password_hash(secrets.token_urlsafe(32)),
            full_name=full_name or email.split("@")[0].capitalize(),
            org_id=org_id,
            role=cfg.get("default_role") or "viewer",
            is_active=True,
            oidc_issuer=issuer,
            oidc_sub=subject,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

    record_audit_event(
        db,
        action=audit_action,
        org_id=org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=audit_target,
        result="SUCCESS",
        ip_address=client_ip,
        details=f"sub={subject}, role={user.role}",
    )
    return user
