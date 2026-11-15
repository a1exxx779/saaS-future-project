import hashlib
import logging
import os
import secrets
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import create_access_token, decode_access_token, get_password_hash, verify_password
from app.db.database import get_db
from app.db.models import OrgInviteDB, UserDB
from app.models.schemas import OrgInviteCreate, TokenResponse, UserLogin, UserRegister, UserResponse
from app.services.audit import get_client_ip, record_audit_event

router = APIRouter()
org_router = APIRouter()
logger = logging.getLogger("auth_routes")
security_bearer = HTTPBearer(auto_error=False)
_LOGIN_FAILURES: dict[str, list[float]] = defaultdict(list)
_LOGIN_LOCKOUT_UNTIL: dict[str, float] = {}


def _get_redis_client():
    """Returns a short-timeout sync Redis client when configured, or None to fall back to memory."""
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url:
        return None
    try:
        import redis

        return redis.Redis.from_url(redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
    except Exception:
        return None


def _is_login_locked(email_key: str, now_ts: float) -> bool:
    r = _get_redis_client()
    if r is not None:
        try:
            if r.get(f"zelqora:auth_lock:{email_key}"):
                return True
        except Exception:
            pass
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
        except Exception:
            pass
    recent = [t for t in _LOGIN_FAILURES[email_key] if now_ts - t < 300.0]
    recent.append(now_ts)
    _LOGIN_FAILURES[email_key] = recent
    if len(recent) >= 5:
        _LOGIN_LOCKOUT_UNTIL[email_key] = now_ts + 60.0


def _clear_login_failures(email_key: str) -> None:
    r = _get_redis_client()
    if r is not None:
        try:
            r.delete(f"zelqora:auth_fail:{email_key}", f"zelqora:auth_lock:{email_key}")
        except Exception:
            pass
    _LOGIN_FAILURES.pop(email_key, None)
    _LOGIN_LOCKOUT_UNTIL.pop(email_key, None)


def get_current_user(
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
    token: str | None = None,
    db: Session = Depends(get_db),
) -> UserDB | None:
    raw_token = auth.credentials if (auth and auth.credentials) else token
    if not raw_token:
        return None

    payload = decode_access_token(raw_token)
    if not payload or "sub" not in payload:
        return None

    user_id = payload["sub"]
    user = db.query(UserDB).filter(UserDB.id == user_id).first()
    return user


def require_current_user(user: UserDB | None = Depends(get_current_user)) -> UserDB:
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required. Please provide a valid Bearer token.")
    return user


@router.post("/register", response_model=TokenResponse)
def register_user(req: UserRegister, request: Request, db: Session = Depends(get_db)):
    existing = db.query(UserDB).filter(UserDB.email == req.email.lower()).first()
    if existing:
        raise HTTPException(status_code=400, detail="User with this email already exists.")

    user_id = f"usr-{uuid.uuid4().hex[:8]}"
    hashed_pwd = get_password_hash(req.password)
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()

    invite_row = None
    if req.invite_token and req.invite_token.strip():
        token_hash = hashlib.sha256(req.invite_token.strip().encode("utf-8")).hexdigest()
        invite_row = db.query(OrgInviteDB).filter(OrgInviteDB.token_hash == token_hash).first()
        if not invite_row:
            raise HTTPException(status_code=400, detail="Invalid organization invite token.")
        if invite_row.used_at:
            raise HTTPException(status_code=400, detail="Organization invite token has already been used.")
        try:
            exp_dt = datetime.fromisoformat(invite_row.expires_at.replace("Z", "+00:00"))
        except Exception:
            exp_dt = now_dt - timedelta(seconds=1)
        if exp_dt <= now_dt:
            raise HTTPException(status_code=400, detail="Organization invite token has expired.")
        if invite_row.email and invite_row.email.lower() != req.email.lower():
            raise HTTPException(status_code=403, detail="Invite token is bound to a different email address.")
        org_id = invite_row.org_id
        assigned_role = invite_row.role if invite_row.role in ("viewer", "operator", "admin") else "viewer"
        claimed = (
            db.query(OrgInviteDB)
            .filter(OrgInviteDB.id == invite_row.id, OrgInviteDB.used_at.is_(None))
            .update({"used_at": now_iso}, synchronize_session=False)
        )
        if claimed != 1:
            db.rollback()
            raise HTTPException(status_code=400, detail="Organization invite token has already been used.")
    else:
        # Always isolate self-registered accounts into a brand-new organization (ignore client org_id)
        org_id = f"org-{uuid.uuid4().hex[:8]}"
        assigned_role = "admin"

    new_user = UserDB(
        id=user_id,
        email=req.email.lower(),
        hashed_password=hashed_pwd,
        full_name=req.full_name or req.email.split("@")[0].capitalize(),
        org_id=org_id,
        role=assigned_role,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    record_audit_event(
        db,
        action="AUTH_REGISTER",
        org_id=new_user.org_id,
        actor_id=new_user.id,
        actor_email=new_user.email,
        target=new_user.id,
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"role={new_user.role}",
    )

    token = create_access_token(data={"sub": new_user.id, "email": new_user.email, "org_id": new_user.org_id, "role": new_user.role})
    user_resp = UserResponse(
        id=new_user.id,
        email=new_user.email,
        full_name=new_user.full_name,
        org_id=new_user.org_id,
        role=new_user.role,
        created_at=new_user.created_at,
    )
    return TokenResponse(access_token=token, user=user_resp)


@router.post("/login", response_model=TokenResponse)
def login_user(req: UserLogin, request: Request, db: Session = Depends(get_db)):
    email_key = req.email.lower().strip()
    now_ts = time.time()
    if _is_login_locked(email_key, now_ts):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please wait before retrying.",
        )

    user = db.query(UserDB).filter(UserDB.email == email_key).first()
    if not user or not verify_password(req.password, user.hashed_password):
        _record_login_failure(email_key, now_ts)
        record_audit_event(
            db,
            action="AUTH_LOGIN",
            org_id=user.org_id if user else "org-unknown",
            actor_id=user.id if user else None,
            actor_email=email_key,
            target="session",
            result="FAILURE",
            ip_address=get_client_ip(request),
        )
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    _clear_login_failures(email_key)

    record_audit_event(
        db,
        action="AUTH_LOGIN",
        org_id=user.org_id or "org-default",
        actor_id=user.id,
        actor_email=user.email,
        target="session",
        result="SUCCESS",
        ip_address=get_client_ip(request),
    )

    token = create_access_token(
        data={"sub": user.id, "email": user.email, "org_id": user.org_id or "org-default", "role": user.role or "viewer"}
    )
    user_resp = UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        org_id=user.org_id or "org-default",
        role=user.role or "viewer",
        created_at=user.created_at or "",
    )
    return TokenResponse(access_token=token, user=user_resp)


@router.get("/me", response_model=UserResponse)
def get_user_profile(user: UserDB = Depends(require_current_user)):
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        org_id=user.org_id or "org-default",
        role=user.role or "viewer",
        created_at=user.created_at or "",
    )


@org_router.post("/invites")
def create_org_invite(
    payload: OrgInviteCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Creates a single-use, expiring invite token for the caller's organization (admin only)."""
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can create invites.")

    role_clean = (payload.role or "viewer").strip().lower()
    if role_clean not in ("viewer", "operator", "admin"):
        raise HTTPException(status_code=400, detail="Role must be viewer, operator, or admin.")

    hours = min(max(int(payload.expires_hours or 72), 1), 720)
    raw_token = f"zq_inv_{secrets.token_urlsafe(24)}"
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()

    inv = OrgInviteDB(
        org_id=user.org_id or "org-default",
        email=payload.email.strip().lower() if payload.email else None,
        role=role_clean,
        token_hash=token_hash,
        created_by=user.email,
        expires_at=expires_at,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    record_audit_event(
        db,
        action="ORG_INVITE_CREATE",
        org_id=user.org_id or "org-default",
        actor_id=user.id,
        actor_email=user.email,
        target=inv.email or "any-email",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"role={role_clean}, invite_id={inv.id}",
    )
    return {
        "invite_id": inv.id,
        "org_id": inv.org_id,
        "email": inv.email,
        "role": inv.role,
        "expires_at": inv.expires_at,
        "invite_token": raw_token,
    }


@org_router.get("/invites")
def list_org_invites(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_current_user),
):
    """Lists active and past invite tokens for the caller's organization (admin only)."""
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only organization admins can view invites.")
    org_id = user.org_id or "org-default"
    rows = db.query(OrgInviteDB).filter(OrgInviteDB.org_id == org_id).order_by(OrgInviteDB.created_at.desc()).all()
    return {
        "org_id": org_id,
        "invites": [
            {
                "id": r.id,
                "email": r.email,
                "role": r.role,
                "created_by": r.created_by,
                "expires_at": r.expires_at,
                "used_at": r.used_at,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }
