"""Settings, Your data: the keys an organization's own scripts read the public API with (admins)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.services import api_keys
from app.services.audit import get_client_ip

router = APIRouter()


class NewApiKey(BaseModel):
    """All of it is required: a forgotten end date or a forgotten choice of clusters must not become the widest one."""

    name: str = Field(max_length=300)
    expires_days: int = Field(strict=True)
    all_clusters: bool
    cluster_ids: list[str] = Field(max_length=500)


@router.get("/api-keys")
def list_api_keys(db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))):
    return api_keys.keys_view(db, user.org_id)


@router.post("/api-keys", status_code=201)
def create_api_key(body: NewApiKey, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))):
    """Makes a key. The answer is the only one that holds it."""
    return api_keys.create_key(db, actor=user, client_ip=get_client_ip(request), **body.model_dump())


@router.delete("/api-keys/{api_key_id}")
def withdraw_api_key(api_key_id: str, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))):
    """Withdraws a key: from the next request on it is refused."""
    return api_keys.withdraw_key(db, actor=user, key_id=api_key_id, client_ip=get_client_ip(request))
