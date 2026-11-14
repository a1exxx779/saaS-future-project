import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import create_access_token, decode_access_token, get_password_hash, verify_password
from app.db.database import get_db
from app.db.models import UserDB
from app.models.schemas import TokenResponse, UserLogin, UserRegister, UserResponse
from app.services.audit import get_client_ip, record_audit_event

router = APIRouter()
logger = logging.getLogger("auth_routes")
security_bearer = HTTPBearer(auto_error=False)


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
    org_id = (req.org_id or "").strip() or f"org-{uuid.uuid4().hex[:8]}"
    org_has_users = db.query(UserDB).filter(UserDB.org_id == org_id).first() is not None
    assigned_role = "viewer" if org_has_users else "admin"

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
    user = db.query(UserDB).filter(UserDB.email == req.email.lower()).first()
    if not user or not verify_password(req.password, user.hashed_password):
        record_audit_event(
            db,
            action="AUTH_LOGIN",
            org_id=user.org_id if user else "org-unknown",
            actor_id=user.id if user else None,
            actor_email=req.email.lower(),
            target="session",
            result="FAILURE",
            ip_address=get_client_ip(request),
        )
        raise HTTPException(status_code=401, detail="Invalid email or password.")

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
