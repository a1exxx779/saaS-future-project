"""The identity provider's groups and the role each gives (v5 item 22), for the organization's admins. The groups
themselves come through the SCIM API (scim_routes)."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.services import group_roles
from app.services.audit import get_client_ip

router = APIRouter()


class GroupRoleRequest(BaseModel):
    # Required, and null for no role: a request that forgets it must not take a role away.
    role: Optional[Literal["viewer", "operator", "admin"]]
    preview: bool = False


@router.get("/groups")
def list_groups(db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))):
    return group_roles.groups_view(db, user.org_id)


@router.put("/groups/{group_id}/role")
def set_group_role(
    group_id: str,
    body: GroupRoleRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Gives a group a role. With `preview` nothing is saved: the answer says whose role would change."""
    return group_roles.set_group_role(
        db, actor=user, group_id=group_id, role=body.role, preview=body.preview, client_ip=get_client_ip(request)
    )


@router.delete("/groups/{group_id}")
def remove_group(
    group_id: str, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    return group_roles.remove_group(db, actor=user, group_id=group_id, client_ip=get_client_ip(request))
