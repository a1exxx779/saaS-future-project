"""Deleting the caller's organization (v5 item 8). The export of its data is `GET /org/export` (report_routes)."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.auth import (
    _build_login_lock_key,
    _clear_login_failures,
    _record_login_failure,
    _require_not_locked,
    security_bearer,
)
from app.core.rbac import require_role
from app.core.security import decode_access_token, verify_password
from app.core.session_cookie import clear_refresh_cookie
from app.db.database import get_db
from app.db.models import ClusterDB, OrganizationDB, UserDB
from app.services import mfa_service
from app.services.audit import get_client_ip, record_audit_event
from app.services.org_deletion import delete_organization, is_typed_name, why_not_deletable
from app.services.sessions import signed_in_within

router = APIRouter()

SSO_SIGN_IN_MINUTES = 10


class OrganizationDeleteRequest(BaseModel):
    name: str = Field(max_length=300)
    password: str | None = Field(default=None, max_length=200)
    code: str | None = Field(default=None, max_length=100)


def _uses_sso(user: UserDB) -> bool:
    """Accounts of an identity provider have no password here that their owner knows."""
    return bool(user.oidc_sub or user.scim_external_id)


def _signed_in_just_now(auth: HTTPAuthorizationCredentials | None) -> bool:
    payload = decode_access_token(auth.credentials) if auth else None
    return signed_in_within(payload or {}, SSO_SIGN_IN_MINUTES * 60)


@router.get("/deletion")
def get_deletion_terms(
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """What deleting the organization would remove, and what the admin has to give to confirm it."""
    org = db.get(OrganizationDB, user.org_id)
    sso = _uses_sso(user)
    return {
        "name": org.name if org else user.org_id,
        "problem": why_not_deletable(db, user.org_id),
        "clusters": db.query(ClusterDB).filter(ClusterDB.org_id == user.org_id).count(),
        "users": db.query(UserDB).filter(UserDB.org_id == user.org_id).count(),
        "needs_password": not sso,
        "needs_code": bool(user.mfa_enabled),
        "needs_new_sign_in": sso and not _signed_in_just_now(auth),
        "sign_in_minutes": SSO_SIGN_IN_MINUTES,
    }


@router.post("/delete")
def delete_own_organization(
    body: OrganizationDeleteRequest,
    request: Request,
    response: Response,
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Deletes the caller's organization with all its data, at once. The admin types its name and proves who they are, so
    a stolen session isn't enough: with their password, or, from single sign-on, by having just signed in; and with a
    code when they use two-step sign-in. Wrong passwords count with failed sign-ins."""
    org_id = user.org_id
    client_ip = get_client_ip(request)

    def refuse(code: int, detail: str, reason: str) -> HTTPException:
        record_audit_event(
            db,
            action="ORG_DELETE",
            org_id=org_id,
            actor_id=user.id,
            actor_email=user.email,
            target=org_id,
            result="FAILURE",
            ip_address=client_ip,
            details=reason,
        )
        return HTTPException(status_code=code, detail=detail)

    problem = why_not_deletable(db, org_id)
    if problem:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=problem)
    org = db.get(OrganizationDB, org_id)
    if org is None or not is_typed_name(body.name, org.name):
        raise HTTPException(status_code=400, detail="That isn't the organization's name.")

    lock_key = _build_login_lock_key(user.email, client_ip)
    _require_not_locked(lock_key)
    if _uses_sso(user):
        if not _signed_in_just_now(auth):
            raise refuse(
                403,
                f"Sign out, sign in again through single sign-on, and delete the organization within {SSO_SIGN_IN_MINUTES} minutes.",
                "not signed in recently",
            )
    elif not user.hashed_password or not verify_password(body.password or "", user.hashed_password):
        _record_login_failure(lock_key, time.time())
        raise refuse(400, "Password is incorrect.", "wrong password")
    if user.mfa_enabled:
        try:
            mfa_service.verify_second_factor(db, user, body.code or "")
        except HTTPException as exc:
            raise refuse(exc.status_code, exc.detail, f"code refused, status={exc.status_code}") from exc
    _clear_login_failures(lock_key)

    delete_organization(db, org_id)
    clear_refresh_cookie(response)  # it names the deleted account
    return {"status": "DELETED"}
