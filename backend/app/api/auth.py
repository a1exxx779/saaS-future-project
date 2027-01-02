import hashlib
import logging
import os
import secrets
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.cluster_access import allowed_clusters, limit_session, only_operates, stored_limit
from app.core.observability import metrics_registry
from app.core.redis_breaker import redis_failed, redis_usable
from app.core.secret_policy import is_dev_environment
from app.core.security import (
    STREAM_TOKEN_EXPIRE_SECONDS,
    consume_token_jti_once,
    create_access_token,
    create_refresh_token,
    create_stream_token,
    decode_access_token,
    get_password_hash,
    is_token_revoked,
    revoke_token,
    verify_password,
)
from app.core.session_cookie import clear_refresh_cookie, is_cookie_session, refresh_cookie, set_refresh_cookie
from app.db.database import get_db
from app.db.models import OrgInviteDB, UserDB
from app.models.schemas import (
    LoginResponse,
    LogoutRequest,
    MfaCodeRequest,
    MfaDisableRequest,
    MfaVerifyRequest,
    OidcCallbackRequest,
    OidcStartRequest,
    OrgInviteCreate,
    OrgMemberUpdate,
    OrgOidcConfigUpdate,
    OrgOidcVerifyRequest,
    OrgSamlConfigUpdate,
    OrgSecurityUpdate,
    PasswordChangeRequest,
    PasswordForgotRequest,
    PasswordResetRequest,
    RefreshTokenRequest,
    SamlExchangeRequest,
    SamlStartRequest,
    SignupConfirmRequest,
    TokenResponse,
    UserLogin,
    UserRegister,
    UserResponse,
)
from app.services import mfa_service, scim
from app.services.audit import get_client_ip, record_audit_event
from app.services.mailer import is_email_address
from app.services.oidc_service import (
    complete_oidc_callback_service,
    fetch_oidc_discovery,
    get_org_oidc_config_masked,
    get_org_oidc_config_raw,
    save_org_oidc_config,
    start_oidc_login_service,
)
from app.services.org_admin_service import (
    chosen_clusters,
    known_clusters,
    limit_text,
    limit_view,
    list_org_members_service,
    remove_org_member_service,
    revoke_org_invite_service,
    update_org_member_service,
)
from app.services.organizations import UNKNOWN_ACCOUNT_ORG_ID
from app.services.password_reset import (
    change_password,
    email_password_changed,
    email_reset_link,
    require_reset_email,
    reset_password,
)
from app.services.plans import plan_view, require_room_for_invite
from app.services.saml_service import (
    SamlError,
    callback_redirect,
    complete_saml_acs,
    decode_relay_state,
    exchange_saml_login_code,
    get_org_saml_config_raw,
    get_org_saml_config_view,
    saml_ready,
    save_org_saml_config,
    sp_metadata_xml,
    start_saml_login,
    validate_return_origin,
)
from app.services.server_operator import is_server_operator
from app.services.sessions import is_current_session, session_claims, session_version
from app.services.signup import (
    INVITE_EMAILED,
    awaits_confirmation,
    confirm_signup,
    email_invite,
    find_pending,
    invite_only,
    start_signup,
)

router = APIRouter()
org_router = APIRouter()
logger = logging.getLogger("auth_routes")
security_bearer = HTTPBearer(auto_error=False)
_LOGIN_FAILURES: dict[str, list[float]] = defaultdict(list)
_LOGIN_LOCKOUT_UNTIL: dict[str, float] = {}
_DUMMY_PASSWORD_HASH: str = get_password_hash("zelqora-constant-time-dummy-password-guard")
MFA_TOKEN_TTL_SECONDS = 300
_MFA_TOKEN_TYPES = ("mfa_challenge", "mfa_enroll")


def _user_response(user: UserDB) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        org_id=user.org_id,
        role=user.role or "viewer",
        created_at=user.created_at or "",
        mfa_enabled=bool(getattr(user, "mfa_enabled", False)),
        limited_to_clusters=allowed_clusters(user) is not None,
        operator_clusters=only_operates(user),
        can_invite_organizations=is_server_operator(user),
    )


def _hand_over(request: Request, response: Response, session: TokenResponse) -> TokenResponse:
    """The session as its caller keeps it: the browser app's refresh token goes in a cookie its scripts can't read, and
    is left out of the answer. Every endpoint that starts or renews a session answers through here."""
    if is_cookie_session(request) and session.refresh_token:
        set_refresh_cookie(response, session.refresh_token)
        session.refresh_token = None
    return session


def _issue_session(request: Request, response: Response, user: UserDB, signed_in_at: int | None = None) -> TokenResponse:
    """A new session; `signed_in_at` only when it continues one, which then keeps the time of its sign-in."""
    claims = {**session_claims(user), "signed_in_at": int(time.time()) if signed_in_at is None else signed_in_at}
    session = TokenResponse(
        access_token=create_access_token(data=claims),
        refresh_token=create_refresh_token(data=claims),
        user=_user_response(user),
    )
    return _hand_over(request, response, session)


def _issue_mfa_token(user: UserDB, token_type: str) -> str:
    # Only /auth/mfa/* accepts these: get_current_user rejects any token_type other than "access".
    return create_access_token(
        data={"sub": user.id, "org_id": user.org_id, "sv": session_version(user), "token_type": token_type},
        expires_delta=timedelta(seconds=MFA_TOKEN_TTL_SECONDS),
    )


def _mfa_step_response(db: Session, user: UserDB) -> LoginResponse | None:
    """After a correct password: returns the MFA step the user must complete, or None for a direct session."""
    if user.mfa_enabled:
        return LoginResponse(
            mfa_required=True,
            mfa_token=_issue_mfa_token(user, "mfa_challenge"),
            mfa_token_expires_in=MFA_TOKEN_TTL_SECONDS,
        )
    if mfa_service.org_requires_mfa(db, user.org_id):
        return LoginResponse(
            mfa_enrollment_required=True,
            mfa_token=_issue_mfa_token(user, "mfa_enroll"),
            mfa_token_expires_in=MFA_TOKEN_TTL_SECONDS,
        )
    return None


_MFA_REQUIRED = "Your organization requires MFA. Sign in again to set it up."


def _must_set_up_mfa(db: Session, user: UserDB) -> bool:
    """The org started requiring MFA after this session began: the user has to sign in, and enroll, again."""
    return not user.mfa_enabled and not user.oidc_sub and mfa_service.org_requires_mfa(db, user.org_id)


def _decode_mfa_token(raw: str | None, expected_type: str, db: Session) -> tuple[UserDB, dict]:
    payload = decode_access_token(raw) if raw else None
    if not payload or payload.get("token_type") != expected_type or "sub" not in payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="MFA session expired. Sign in again.")
    user = _resolve_user_from_payload(payload, db)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="MFA session expired. Sign in again.")
    return user, payload


def _build_login_lock_key(email_key: str, client_ip: str | None = None) -> str:
    """Builds a composite (client_ip, email) lockout key so an attacker cannot DoS a victim email globally."""
    ip_part = (client_ip or "unknown").strip() or "unknown"
    return f"{ip_part}:{email_key.lower().strip()}"


_LOCKOUT_REDIS: dict[str, object] = {}


def _get_redis_client():
    """A short-timeout sync Redis client when configured (one per URL, reusing its connections), or None.

    Lockout state lives in Redis so it holds across API processes. When Redis can't be reached, each process
    falls back to its own memory (logins keep working; the limit then counts per process): that is reported in
    the zelqora_background_errors_total metric (component auth_lockout_redis).
    """
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url or not redis_usable():
        return None
    client = _LOCKOUT_REDIS.get(redis_url)
    if client is None:
        try:
            import redis

            client = redis.Redis.from_url(redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
        except Exception as exc:
            _lockout_redis_failed(exc)
            return None
        _LOCKOUT_REDIS[redis_url] = client
    return client


def _lockout_redis_failed(exc: Exception) -> None:
    logger.warning("Redis login lockout unavailable (%s); counting failed logins in this process only", exc)
    metrics_registry.inc_error("auth_lockout_redis")
    redis_failed("login lockout", exc)


def _is_login_locked(email_key: str, now_ts: float) -> bool:
    r = _get_redis_client()
    if r is not None:
        try:
            if r.get(f"zelqora:auth_lock:{email_key}"):
                return True
        except Exception as exc:
            _lockout_redis_failed(exc)
    return _LOGIN_LOCKOUT_UNTIL.get(email_key, 0.0) > now_ts


def _record_login_failure(email_key: str, now_ts: float) -> None:
    r = _get_redis_client()
    if r is not None:
        try:
            fail_key = f"zelqora:auth_fail:{email_key}"
            count = r.incr(fail_key)
            if count == 1:
                r.expire(fail_key, 300)
            if count >= 5:
                r.setex(f"zelqora:auth_lock:{email_key}", 60, "1")
            return
        except Exception as exc:
            _lockout_redis_failed(exc)
    recent = [t for t in _LOGIN_FAILURES[email_key] if now_ts - t < 300.0]
    recent.append(now_ts)
    _LOGIN_FAILURES[email_key] = recent
    if len(recent) >= 5:
        _LOGIN_LOCKOUT_UNTIL[email_key] = now_ts + 60.0
    if len(_LOGIN_FAILURES) > 2000:
        stale_fail_keys = [k for k, ts_list in _LOGIN_FAILURES.items() if not any(now_ts - t < 300.0 for t in ts_list)]
        for k in stale_fail_keys:
            _LOGIN_FAILURES.pop(k, None)
    if len(_LOGIN_LOCKOUT_UNTIL) > 2000:
        stale_lock_keys = [k for k, until_ts in _LOGIN_LOCKOUT_UNTIL.items() if until_ts <= now_ts]
        for k in stale_lock_keys:
            _LOGIN_LOCKOUT_UNTIL.pop(k, None)


def _clear_login_failures(email_key: str) -> None:
    r = _get_redis_client()
    if r is not None:
        try:
            r.delete(f"zelqora:auth_fail:{email_key}", f"zelqora:auth_lock:{email_key}")
        except Exception as exc:
            _lockout_redis_failed(exc)
    _LOGIN_FAILURES.pop(email_key, None)
    _LOGIN_LOCKOUT_UNTIL.pop(email_key, None)


def _resolve_user_from_payload(payload: dict | None, db: Session) -> UserDB | None:
    if not payload or "sub" not in payload:
        return None
    if is_token_revoked(payload.get("jti"), db):
        return None
    user = db.query(UserDB).filter(UserDB.id == payload["sub"]).first()
    if not user or user.is_active is False or not is_current_session(payload, user):
        return None
    limit_session(db, user)
    return user


def get_current_user(
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
    db: Session = Depends(get_db),
) -> UserDB | None:
    """Authenticates REST requests strictly via Authorization: Bearer access token (never query-string ?token=)."""
    raw_token = auth.credentials if (auth and auth.credentials) else None
    if not raw_token:
        return None

    payload = decode_access_token(raw_token)
    if not payload or payload.get("token_type") not in (None, "access"):
        return None
    return _resolve_user_from_payload(payload, db)


def require_current_user(user: UserDB | None = Depends(get_current_user)) -> UserDB:
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required. Please provide a valid Bearer token.")
    return user


def get_stream_user(
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
    token: str | None = None,
    db: Session = Depends(get_db),
) -> UserDB | None:
    """Authenticates SSE streams via Bearer header or short-lived ?token=<stream_token>."""
    if auth and auth.credentials:
        payload = decode_access_token(auth.credentials)
        if not payload or payload.get("token_type") not in (None, "access", "stream"):
            return None
        return _resolve_user_from_payload(payload, db)
    if token:
        payload = decode_access_token(token)
        if not payload or payload.get("token_type") != "stream":
            return None
        return _resolve_user_from_payload(payload, db)
    return None


def require_stream_user(user: UserDB | None = Depends(get_stream_user)) -> UserDB:
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Stream authentication required.")
    return user


def _signed_up(db: Session, user: UserDB, request: Request, response: Response, how: str) -> LoginResponse | TokenResponse:
    """The answer to somebody whose account was just created."""
    record_audit_event(
        db,
        action="AUTH_REGISTER",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=user.id,
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"role={user.role}{how}",
    )
    # Invited into an org that requires MFA: enroll before getting a session.
    return _mfa_step_response(db, user) or _issue_session(request, response, user)


@router.post("/register", response_model=LoginResponse)
def register_user(req: UserRegister, request: Request, response: Response, db: Session = Depends(get_db)):
    """Signs somebody up: the client's org_id is ignored, only an invite puts a user in an existing organization. With
    email set up, nothing is created until the address is confirmed (`email_confirmation_required`)."""
    user = start_signup(db, req)
    if user is None:
        return LoginResponse(email_confirmation_required=True)
    return _signed_up(db, user, request, response, "")


@router.post("/register/confirm", response_model=LoginResponse)
def confirm_registration(
    req: SignupConfirmRequest, request: Request, response: Response, db: Session = Depends(get_db)
):
    """Creates the account of a sign-up: the link in the email shows the address is theirs, and the password that they
    are the one who signed up. Signs them in."""
    pending = find_pending(db, req.token)
    lock_key = _build_login_lock_key(pending.email, get_client_ip(request))
    now_ts = time.time()
    if _is_login_locked(lock_key, now_ts):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Please wait before retrying.",
        )
    if not verify_password(req.password, pending.hashed_password):
        _record_login_failure(lock_key, now_ts)
        raise HTTPException(status_code=401, detail="That isn't the password you chose when you signed up.")
    _clear_login_failures(lock_key)
    return _signed_up(db, confirm_signup(db, pending), request, response, ", email_confirmed=true")


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(req: PasswordForgotRequest, request: Request, tasks: BackgroundTasks):
    """Emails a link to choose a new password, if the address has an account. The answer doesn't tell whether it has."""
    email = req.email.strip().lower()
    if not is_email_address(email):
        raise HTTPException(status_code=400, detail="That isn't a valid email address.")
    require_reset_email()
    tasks.add_task(email_reset_link, email, get_client_ip(request))
    return {"message": "If this address has an account, an email is on its way."}


@router.post("/password/reset")
def choose_new_password(req: PasswordResetRequest, request: Request, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """Sets a new password with the token of the emailed link, and ends every session of the account. It starts none: the
    user signs in afterwards, with their second factor if they have one."""
    client_ip = get_client_ip(request)
    user = reset_password(db, token=req.token, password=req.password, client_ip=client_ip)
    _clear_login_failures(_build_login_lock_key(user.email, client_ip))
    tasks.add_task(email_password_changed, user.email, by_link=True)
    return {"email": user.email}


def _require_not_locked(lock_key: str) -> None:
    if _is_login_locked(lock_key, time.time()):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please wait before retrying.",
        )


@router.post("/password/change", response_model=TokenResponse)
def change_own_password(
    req: PasswordChangeRequest,
    request: Request,
    response: Response,
    tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Replaces the password of the signed-in user, who gives the current one. Every session of the account ends; the
    answer is a new one for this device. Wrong passwords count with failed sign-ins, so a stolen session can't be used to
    guess the password."""
    client_ip = get_client_ip(request)
    lock_key = _build_login_lock_key(user.email, client_ip)
    _require_not_locked(lock_key)
    if not user.hashed_password or not verify_password(req.current_password, user.hashed_password):
        _record_login_failure(lock_key, time.time())
        record_audit_event(
            db,
            action="AUTH_PASSWORD_CHANGE",
            org_id=user.org_id,
            actor_id=user.id,
            actor_email=user.email,
            target=user.id,
            result="FAILURE",
            ip_address=client_ip,
        )
        detail = "That isn't your current password."
        if user.oidc_sub or user.scim_external_id:
            detail += " If you have only ever signed in through single sign-on, you have no password here."
        raise HTTPException(status_code=400, detail=detail)  # 401 would tell the browser that the session ended
    if _must_set_up_mfa(db, user):  # the new session would get around the organization's rule
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_MFA_REQUIRED)
    change_password(db, user, current=req.current_password, password=req.password, client_ip=client_ip)
    _clear_login_failures(lock_key)
    tasks.add_task(email_password_changed, user.email, by_link=False)
    return _issue_session(request, response, user)


@router.post("/login", response_model=LoginResponse)
def login_user(req: UserLogin, request: Request, response: Response, db: Session = Depends(get_db)):
    email_key = req.email.lower().strip()
    client_ip = get_client_ip(request)
    lock_key = _build_login_lock_key(email_key, client_ip)
    now_ts = time.time()
    _require_not_locked(lock_key)

    user = db.query(UserDB).filter(UserDB.email == email_key).first()
    target_hash = user.hashed_password if (user and user.hashed_password) else _DUMMY_PASSWORD_HASH
    password_ok = verify_password(req.password, target_hash)
    if not user or not password_ok:
        if awaits_confirmation(db, email_key, req.password):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Confirm your email address first: open the link in the email you got when you signed up.",
            )
        _record_login_failure(lock_key, now_ts)
        record_audit_event(
            db,
            action="AUTH_LOGIN",
            org_id=user.org_id if user else UNKNOWN_ACCOUNT_ORG_ID,
            actor_id=user.id if user else None,
            actor_email=email_key,
            target="session",
            result="FAILURE",
            ip_address=client_ip,
        )
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    if user.is_active is False:
        record_audit_event(
            db,
            action="AUTH_LOGIN",
            org_id=user.org_id,
            actor_id=user.id,
            actor_email=user.email,
            target="session",
            result="FAILURE",
            ip_address=client_ip,
            details="account_suspended",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been suspended by an organization administrator.",
        )

    _clear_login_failures(lock_key)

    mfa_step = _mfa_step_response(db, user)
    if mfa_step is not None:
        record_audit_event(
            db,
            action="AUTH_LOGIN",
            org_id=user.org_id,
            actor_id=user.id,
            actor_email=user.email,
            target="session",
            result="PENDING_MFA",
            ip_address=client_ip,
            details="mfa_challenge" if mfa_step.mfa_required else "mfa_enrollment_required",
        )
        return mfa_step

    record_audit_event(
        db,
        action="AUTH_LOGIN",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target="session",
        result="SUCCESS",
        ip_address=client_ip,
    )

    return _issue_session(request, response, user)


@router.post("/stream-token")
def issue_stream_token(user: UserDB = Depends(require_current_user)):
    """Issues a short-lived (<=5m) scoped token for the event stream's address, which can't carry a header."""
    stream_tok = create_stream_token(data=session_claims(user), expires_seconds=STREAM_TOKEN_EXPIRE_SECONDS)
    return {"stream_token": stream_tok, "expires_in": STREAM_TOKEN_EXPIRE_SECONDS}


@router.post("/refresh", response_model=TokenResponse)
def refresh_access_token(
    request: Request, response: Response, body: RefreshTokenRequest | None = None, db: Session = Depends(get_db)
):
    """Rotates a valid, unrevoked refresh token into a fresh access + refresh token pair. The token comes from the body or,
    for the browser app, from its cookie. A token in the body goes first: a browser that signed in before the cookie
    existed sends the one it kept, once, and gets the cookie.

    A refusal leaves the cookie alone: when two tabs send the same token, the refused answer can arrive after the new
    cookie and would delete it."""
    token = (body.refresh_token if body else None) or refresh_cookie(request)
    payload = decode_access_token(token) if token else None
    if not payload or payload.get("token_type") != "refresh" or "sub" not in payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token.")
    if is_token_revoked(payload.get("jti"), db):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token has been revoked.")

    user = db.query(UserDB).filter(UserDB.id == payload["sub"]).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found.")
    if user.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been suspended by an organization administrator.",
        )
    if not is_current_session(payload, user):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token has been revoked.")

    if _must_set_up_mfa(db, user):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_MFA_REQUIRED)
    if not consume_token_jti_once(payload.get("jti"), payload.get("exp"), db):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token has been revoked.")
    return _issue_session(request, response, user, signed_in_at=payload.get("signed_in_at") or 0)


@router.post("/logout")
def logout_user(
    request: Request,
    response: Response,
    body: LogoutRequest | None = None,
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
    db: Session = Depends(get_db),
    user: UserDB | None = Depends(get_current_user),
):
    """Revokes the caller's access token and refresh token (from the body or the browser app's cookie) server-side, and
    removes the cookie."""
    revoked_any = False
    target_sub = user.id if user else None

    if user and auth and auth.credentials:
        acc_payload = decode_access_token(auth.credentials)
        if acc_payload:
            revoke_token(acc_payload.get("jti"), acc_payload.get("exp"), db)
            revoked_any = True

    if body and body.refresh_token:
        ref_payload = decode_access_token(body.refresh_token)
        if ref_payload and ref_payload.get("token_type") == "refresh" and "sub" in ref_payload:
            if target_sub is None or ref_payload.get("sub") == target_sub:
                revoke_token(ref_payload.get("jti"), ref_payload.get("exp"), db)
                revoked_any = True

    cookie_token = refresh_cookie(request)
    cookie_payload = decode_access_token(cookie_token) if cookie_token else None
    if cookie_payload and cookie_payload.get("token_type") == "refresh":
        revoke_token(cookie_payload.get("jti"), cookie_payload.get("exp"), db)
        revoked_any = True
    if is_cookie_session(request):
        clear_refresh_cookie(response)

    if not revoked_any:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required to revoke session.",
        )
    return {"ok": True, "message": "Session revoked."}


@router.get("/me", response_model=UserResponse)
def get_user_profile(user: UserDB = Depends(require_current_user)):
    return _user_response(user)


# --- MFA (TOTP) -----------------------------------------------------------------------------------------------


def _mfa_enrollment_actor(
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
    db: Session = Depends(get_db),
) -> tuple[UserDB, dict | None]:
    """Accepts a normal access token, or the short-lived mfa_enroll token from a login in an MFA-required org."""
    raw = auth.credentials if (auth and auth.credentials) else None
    payload = decode_access_token(raw) if raw else None
    if payload and payload.get("token_type") == "mfa_enroll":
        user, enroll_payload = _decode_mfa_token(raw, "mfa_enroll", db)
        return user, enroll_payload
    if payload and payload.get("token_type") in (None, "access"):
        user = _resolve_user_from_payload(payload, db)
        if user:
            return user, None
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")


@router.post("/mfa/verify", response_model=TokenResponse)
def verify_mfa_login(body: MfaVerifyRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    """Second login step: exchanges the mfa_challenge token plus a TOTP or recovery code for a session."""
    user, payload = _decode_mfa_token(body.mfa_token, "mfa_challenge", db)
    client_ip = get_client_ip(request)
    try:
        method = mfa_service.verify_second_factor(db, user, body.code)
    except HTTPException as exc:
        record_audit_event(
            db,
            action="AUTH_MFA_VERIFY",
            org_id=user.org_id,
            actor_id=user.id,
            actor_email=user.email,
            target="session",
            result="FAILURE",
            ip_address=client_ip,
            details=f"status={exc.status_code}",
        )
        raise
    if not consume_token_jti_once(payload.get("jti"), payload.get("exp"), db):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="MFA session expired. Sign in again.")
    record_audit_event(
        db,
        action="AUTH_LOGIN",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target="session",
        result="SUCCESS",
        ip_address=client_ip,
        details=f"mfa={method}",
    )
    return _issue_session(request, response, user)


@router.get("/mfa/status")
def get_mfa_status(db: Session = Depends(get_db), user: UserDB = Depends(require_current_user)):
    return mfa_service.mfa_status(db, user)


@router.post("/mfa/setup")
def start_mfa_setup(
    db: Session = Depends(get_db),
    actor: tuple[UserDB, dict | None] = Depends(_mfa_enrollment_actor),
):
    """Creates a pending TOTP secret and returns it with an otpauth:// URI for the authenticator app."""
    user, _ = actor
    if user.mfa_enabled:
        raise HTTPException(status_code=400, detail="MFA is already enabled. Disable it first to re-enroll.")
    return mfa_service.begin_enrollment(db, user)


@router.post("/mfa/enable")
def enable_mfa(
    body: MfaCodeRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    actor: tuple[UserDB, dict | None] = Depends(_mfa_enrollment_actor),
):
    """Confirms the pending secret with a code. Returns recovery codes once; enrollment-at-login also gets a session."""
    user, enroll_payload = actor
    if user.mfa_enabled:
        raise HTTPException(status_code=400, detail="MFA is already enabled.")
    codes = mfa_service.complete_enrollment(db, user, body.code)
    record_audit_event(
        db,
        action="AUTH_MFA_ENABLE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=user.id,
        result="SUCCESS",
        ip_address=get_client_ip(request),
    )
    result: dict = {"enabled": True, "recovery_codes": codes}
    if enroll_payload is not None:
        if not consume_token_jti_once(enroll_payload.get("jti"), enroll_payload.get("exp"), db):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="MFA session expired. Sign in again.")
        result["session"] = _issue_session(request, response, user).model_dump()
    return result


@router.post("/mfa/disable")
def disable_mfa(
    body: MfaDisableRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Turns MFA off after re-checking the password and a current code. Refused while the org requires MFA. Wrong
    passwords count with failed sign-ins and wrong codes with those of the second sign-in step, so a stolen session
    can't be used to guess either."""
    if mfa_service.org_requires_mfa(db, user.org_id):
        raise HTTPException(status_code=403, detail="Your organization requires MFA; it cannot be turned off.")
    client_ip = get_client_ip(request)

    def audit(result: str, details: str | None = None) -> None:
        record_audit_event(
            db,
            action="AUTH_MFA_DISABLE",
            org_id=user.org_id,
            actor_id=user.id,
            actor_email=user.email,
            target=user.id,
            result=result,
            ip_address=client_ip,
            details=details,
        )

    lock_key = _build_login_lock_key(user.email, client_ip)
    _require_not_locked(lock_key)
    if not user.hashed_password or not verify_password(body.password, user.hashed_password):
        _record_login_failure(lock_key, time.time())
        audit("FAILURE", "wrong password")
        raise HTTPException(status_code=400, detail="Password is incorrect.")
    try:
        mfa_service.verify_second_factor(db, user, body.code)
    except HTTPException as exc:
        audit("FAILURE", f"code refused, status={exc.status_code}")
        raise
    mfa_service.disable_mfa(db, user)
    _clear_login_failures(lock_key)
    audit("SUCCESS")
    return {"enabled": False}


@router.post("/mfa/recovery-codes")
def regenerate_mfa_recovery_codes(
    body: MfaCodeRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Replaces all recovery codes after checking a current authenticator code."""
    codes = mfa_service.regenerate_recovery_codes(db, user, body.code)
    record_audit_event(
        db,
        action="AUTH_MFA_RECOVERY_CODES_REGENERATED",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=user.id,
        result="SUCCESS",
        ip_address=get_client_ip(request),
    )
    return {"recovery_codes": codes}


@org_router.get("/security")
def get_org_security_policy(db: Session = Depends(get_db), user: UserDB = Depends(require_current_user)):
    if (user.role or "viewer").lower() != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can view security settings.")
    org_id = user.org_id
    return {"org_id": org_id, "require_mfa": mfa_service.org_requires_mfa(db, org_id)}


@org_router.put("/security")
def update_org_security_policy(
    payload: OrgSecurityUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Turns the org-wide MFA requirement on or off (admin only)."""
    if (user.role or "viewer").lower() != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can change security settings.")
    org_id = user.org_id
    result = mfa_service.set_org_requires_mfa(db, org_id, payload.require_mfa)
    record_audit_event(
        db,
        action="ORG_SECURITY_UPDATE",
        org_id=org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=org_id,
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"require_mfa={payload.require_mfa}",
    )
    return result


@org_router.post("/members/{member_id}/mfa/reset")
def reset_member_mfa(
    member_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Clears another member's MFA (lost device). They re-enroll at next sign-in if the org requires MFA."""
    if (user.role or "viewer").lower() != "admin":
        raise HTTPException(status_code=403, detail="Only organization admins can reset member MFA.")
    if member_id == user.id:
        raise HTTPException(status_code=400, detail="Use your own MFA settings to change your MFA.")
    org_id = user.org_id
    member = db.query(UserDB).filter(UserDB.id == member_id, UserDB.org_id == org_id).first()
    if not member:
        raise HTTPException(status_code=404, detail="Member not found.")
    mfa_service.disable_mfa(db, member)
    record_audit_event(
        db,
        action="ORG_MEMBER_MFA_RESET",
        org_id=org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=member.id,
        result="SUCCESS",
        ip_address=get_client_ip(request),
    )
    return {"id": member.id, "mfa_enabled": False}


@org_router.post("/invites")
def create_org_invite(
    payload: OrgInviteCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Creates a single-use, expiring invite for the caller's organization (admin only). With an address and email set up,
    ZELQORA sends the invite itself; the token in the answer works too, but its user confirms their address first."""
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can create invites.")

    role_clean = (payload.role or "viewer").strip().lower()
    if role_clean not in ("viewer", "operator", "admin"):
        raise HTTPException(status_code=400, detail="Role must be viewer, operator, or admin.")

    email = (payload.email or "").strip().lower() or None
    if email and not is_email_address(email):
        raise HTTPException(status_code=400, detail="That isn't a valid email address.")

    cluster_ids = chosen_clusters(db, user.org_id, role_clean, payload.all_clusters, payload.cluster_ids)
    require_room_for_invite(db, user.org_id)
    hours = min(max(int(payload.expires_hours or 72), 1), 720)
    raw_token = f"zq_inv_{secrets.token_urlsafe(24)}"
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()

    inv = OrgInviteDB(
        org_id=user.org_id,
        email=email,
        role=role_clean,
        cluster_ids_json=cluster_ids,
        token_hash=token_hash,
        created_by=user.email,
        expires_at=expires_at,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    emailed, email_problem = email_invite(db, inv, user)
    record_audit_event(
        db,
        action="ORG_INVITE_CREATE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=inv.email or "any-email",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"role={role_clean}, clusters={limit_text(stored_limit(cluster_ids))}, invite_id={inv.id}" + (f", {INVITE_EMAILED}" if emailed else ""),
    )
    return {
        "invite_id": inv.id,
        "org_id": inv.org_id,
        "email": inv.email,
        "role": inv.role,
        **limit_view(inv, known_clusters(db, user.org_id)),
        "expires_at": inv.expires_at,
        "invite_token": raw_token,
        "emailed": emailed,
        "email_problem": email_problem,
    }


@router.get("/options")
def get_auth_options():
    """Public sign-in options for the login screen. The one-click demo admin (fixed, publicly known
    credentials) is offered only in development; every other environment hides it. With `invite_only`, signing up
    needs an invite."""
    return {"demo_login": is_dev_environment(), "invite_only": invite_only()}


@router.get("/oidc/providers")
def get_oidc_provider_info(org_id: str = "org-default", db: Session = Depends(get_db)):
    """Public discovery endpoint indicating whether OIDC SSO is enabled for a given organization."""
    target_org = (org_id or "org-default").strip() or "org-default"
    cfg = get_org_oidc_config_raw(db, target_org)
    enabled = bool(cfg.get("enabled") and cfg.get("issuer_url") and cfg.get("client_id"))
    return {
        "org_id": target_org,
        "enabled": enabled,
        "provider_name": cfg.get("provider_name", "OIDC SSO") if enabled else None,
    }


@router.post("/oidc/start")
async def start_oidc_login(payload: OidcStartRequest, db: Session = Depends(get_db)):
    """Initiates an OIDC Authorization Code + PKCE login flow for the specified organization."""
    return await start_oidc_login_service(
        db,
        org_id=payload.org_id,
        redirect_uri=payload.redirect_uri,
    )


@router.post("/oidc/callback", response_model=TokenResponse)
async def complete_oidc_callback(
    payload: OidcCallbackRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Exchanges the OIDC authorization code, verifies the ID token via JWKS, and returns a ZELQORA session."""
    result = await complete_oidc_callback_service(
        db,
        code=payload.code,
        state=payload.state,
        client_ip=get_client_ip(request),
    )
    session = TokenResponse(
        access_token=result["access_token"], refresh_token=result["refresh_token"], user=_user_response(result["user"])
    )
    return _hand_over(request, response, session)


# The identity provider posts its answer as a form: a base64 SAMLResponse (capped at 512 KiB) and the RelayState.
_SAML_ACS_MAX_BODY = 1024 * 1024


@router.get("/saml/providers")
def get_saml_provider_info(org_id: str = "org-default", db: Session = Depends(get_db)):
    """Public: whether SAML sign-in is on for an organization."""
    target_org = (org_id or "org-default").strip()[:64] or "org-default"
    cfg = get_org_saml_config_raw(db, target_org)
    enabled = saml_ready(cfg)
    return {"org_id": target_org, "enabled": enabled, "provider_name": cfg["provider_name"] if enabled else None}


@router.post("/saml/start")
def start_saml_sign_in(payload: SamlStartRequest, db: Session = Depends(get_db)):
    """Returns the identity provider address that starts a SAML sign-in."""
    return start_saml_login(db, org_id=payload.org_id, return_origin=payload.return_origin, challenge=payload.challenge)


@router.post("/saml/{org_id}/acs", include_in_schema=False)
async def saml_assertion_consumer(org_id: str, request: Request, db: Session = Depends(get_db)):
    """The identity provider's answer arrives here. The browser goes back to the app with a one-time code, or with
    the reason the sign-in failed; without a valid RelayState there is no app origin to go back to."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > _SAML_ACS_MAX_BODY:
        return PlainTextResponse("Sign-in failed: the identity provider's answer is too large.", status_code=413)
    body = await request.body()
    if len(body) > _SAML_ACS_MAX_BODY:
        return PlainTextResponse("Sign-in failed: the identity provider's answer is too large.", status_code=413)
    try:
        form = parse_qs(body.decode("latin-1"), max_num_fields=20)
    except ValueError:
        return PlainTextResponse("Sign-in failed: the identity provider's answer couldn't be read.", status_code=400)
    saml_response = (form.get("SAMLResponse") or [""])[0]
    relay_state = (form.get("RelayState") or [""])[0]
    try:
        state = decode_relay_state(relay_state)
        return_origin = validate_return_origin(str(state["ret"]))
    except SamlError as exc:
        return PlainTextResponse(f"Sign-in failed: {exc}", status_code=400)
    except HTTPException as exc:
        return PlainTextResponse(f"Sign-in failed: {exc.detail}", status_code=400)
    try:
        # In a thread: signature checks, bcrypt (new accounts) and the database would hold up every other request.
        code = await run_in_threadpool(
            complete_saml_acs, db, org_id=org_id, saml_response_b64=saml_response, state=state, client_ip=get_client_ip(request)
        )
    except SamlError as exc:
        return RedirectResponse(callback_redirect(return_origin, error=str(exc)), status_code=303)
    except HTTPException as exc:
        return RedirectResponse(callback_redirect(return_origin, error=str(exc.detail)), status_code=303)
    return RedirectResponse(callback_redirect(return_origin, code=code), status_code=303)


@router.post("/saml/exchange", response_model=TokenResponse)
def exchange_saml_sign_in(
    payload: SamlExchangeRequest, request: Request, response: Response, db: Session = Depends(get_db)
):
    """Turns the one-time code from a SAML sign-in, with the browser's secret, into a session."""
    user = exchange_saml_login_code(db, code=payload.code, verifier=payload.verifier)
    return _issue_session(request, response, user)


@org_router.get("/plan")
def get_org_plan(db: Session = Depends(get_db), user: UserDB = Depends(require_current_user)):
    """The caller's organization's plan, its limits and what is used of them. Only the operator changes a plan."""
    view = plan_view(db, user.org_id)
    if allowed_clusters(user) is not None:  # how many there are in all isn't theirs to know, and theirs aren't what the plan counts
        view["usage"].update(clusters=None, nodes=None)
    return view


@org_router.get("/members")
def list_org_members(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Lists all members in the caller's organization (admin only)."""
    return list_org_members_service(db, actor=user)


@org_router.patch("/members/{member_id}")
def update_org_member(
    member_id: str,
    payload: OrgMemberUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Updates an organization member's role, active status or the clusters they may see (admin only)."""
    return update_org_member_service(
        db,
        actor=user,
        member_id=member_id,
        role=payload.role,
        is_active=payload.is_active,
        all_clusters=payload.all_clusters,
        cluster_ids=payload.cluster_ids,
        client_ip=get_client_ip(request),
    )


@org_router.delete("/members/{member_id}")
def remove_org_member(
    member_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Removes a member from the caller's organization without deleting org clusters (admin only)."""
    return remove_org_member_service(
        db,
        actor=user,
        member_id=member_id,
        client_ip=get_client_ip(request),
    )


@org_router.delete("/invites/{invite_id}")
def revoke_org_invite(
    invite_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Revokes an unused organization invite token (admin only)."""
    return revoke_org_invite_service(
        db,
        actor=user,
        invite_id=invite_id,
        client_ip=get_client_ip(request),
    )


@org_router.get("/sso/oidc")
def get_org_oidc_settings(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Returns the organization's OIDC SSO configuration with secrets masked (admin only)."""
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can view SSO settings.")
    return get_org_oidc_config_masked(db, user.org_id)


@org_router.put("/sso/oidc")
def update_org_oidc_settings(
    payload: OrgOidcConfigUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Updates the organization's OIDC SSO configuration (admin only)."""
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can update SSO settings.")
    return save_org_oidc_config(
        db,
        org_id=user.org_id,
        payload=payload.model_dump(),
        actor=user,
        client_ip=get_client_ip(request),
    )


@org_router.get("/sso/saml")
def get_org_saml_settings(db: Session = Depends(get_db), user: UserDB = Depends(require_current_user)):
    """The organization's SAML settings and the addresses to give its identity provider (admin only)."""
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can view SSO settings.")
    return get_org_saml_config_view(db, user.org_id)


@org_router.get("/sso/saml/metadata")
def get_org_saml_metadata(user: UserDB = Depends(require_current_user)):
    """This service's SAML metadata for the organization, to load into its identity provider (admin only). Not public,
    so that it doesn't tell anyone which organizations exist."""
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can view SSO settings.")
    return Response(
        content=sp_metadata_xml(user.org_id),
        media_type="application/samlmetadata+xml",
        headers={"Content-Disposition": 'attachment; filename="zelqora-saml-metadata.xml"'},
    )


@org_router.put("/sso/saml")
def update_org_saml_settings(
    payload: OrgSamlConfigUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Updates the organization's SAML settings (admin only)."""
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can update SSO settings.")
    return save_org_saml_config(
        db, org_id=user.org_id, payload=payload.model_dump(), actor=user, client_ip=get_client_ip(request)
    )


def _require_scim_admin(user: UserDB) -> None:
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can manage user provisioning.")


@org_router.get("/scim")
def get_org_scim_settings(db: Session = Depends(get_db), user: UserDB = Depends(require_current_user)):
    """The SCIM address to give the identity provider and the organization's SCIM tokens, never their values."""
    _require_scim_admin(user)
    return scim.settings_view(db, user.org_id)


@org_router.post("/scim/tokens", status_code=201)
def create_org_scim_token(request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_current_user)):
    """Makes a SCIM token, returned only in this answer."""
    _require_scim_admin(user)
    return scim.create_token(db, actor=user, client_ip=get_client_ip(request))


@org_router.delete("/scim/tokens/{scim_token_id}")
def revoke_org_scim_token(
    scim_token_id: str, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_current_user)
):
    _require_scim_admin(user)
    return scim.revoke_token(db, actor=user, token_id=scim_token_id, client_ip=get_client_ip(request))


@org_router.post("/sso/oidc/verify")
async def verify_org_oidc_discovery(
    payload: OrgOidcVerifyRequest,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Verifies OIDC discovery connectivity for the given or saved issuer URL (admin only)."""
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can verify SSO settings.")
    org_id = user.org_id
    issuer = (payload.issuer_url or "").strip() or get_org_oidc_config_raw(db, org_id).get("issuer_url", "")
    doc = await fetch_oidc_discovery(issuer)
    return {
        "valid": True,
        "issuer": doc.get("issuer"),
        "authorization_endpoint": doc.get("authorization_endpoint"),
        "token_endpoint": doc.get("token_endpoint"),
        "jwks_uri": doc.get("jwks_uri"),
    }


@org_router.get("/invites")
def list_org_invites(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Lists active and past invite tokens for the caller's organization (admin only)."""
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can view invites.")
    org_id = user.org_id
    rows = db.query(OrgInviteDB).filter(OrgInviteDB.org_id == org_id).order_by(OrgInviteDB.created_at.desc()).all()
    known = known_clusters(db, org_id)
    return {
        "org_id": org_id,
        "invites": [
            {
                "id": r.id,
                "email": r.email,
                "role": r.role,
                **limit_view(r, known),
                "created_by": r.created_by,
                "expires_at": r.expires_at,
                "used_at": r.used_at,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }
