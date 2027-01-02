"""What the identity provider's groups give (v5 item 22), and the teams made here (Growth item 3), for the organization's admins.
The groups themselves come through the SCIM API (scim_routes)."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.services import group_roles, teams
from app.services.audit import get_client_ip

router = APIRouter()


class GroupRoleRequest(BaseModel):
    # Required, and null for no role: a request that forgets it must not take a role away.
    role: Optional[Literal["viewer", "operator", "admin"]]
    # The clusters the role is for: all, or (`all_clusters` off) those in `cluster_ids`. Left out: as they are.
    all_clusters: Optional[bool] = None
    cluster_ids: list[str] = Field(default_factory=list, max_length=500)
    preview: bool = False


class TeamRequest(BaseModel):
    """A whole team: what is left out of a change would be lost, so nothing but `preview` may be."""

    name: str = Field(max_length=300)
    role: Literal["viewer", "operator", "admin"]
    all_clusters: bool
    cluster_ids: list[str] = Field(max_length=500)
    member_ids: list[str] = Field(max_length=10_000)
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
    """Gives a group a role. With `preview` nothing is saved: the answer says whose access would change."""
    return group_roles.set_group_role(
        db, actor=user, group_id=group_id, role=body.role, all_clusters=body.all_clusters, cluster_ids=body.cluster_ids,
        preview=body.preview, client_ip=get_client_ip(request),
    )


@router.delete("/groups/{group_id}")
def remove_group(
    group_id: str, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    return group_roles.remove_group(db, actor=user, group_id=group_id, client_ip=get_client_ip(request))


@router.get("/teams")
def list_teams(db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))):
    return teams.teams_view(db, user.org_id)


@router.post("/teams")
def create_team(
    body: TeamRequest, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    """Makes a team. With `preview` nothing is saved: the answer says whose access would change."""
    return teams.save_team(db, actor=user, team_id=None, client_ip=get_client_ip(request), **body.model_dump())


@router.put("/teams/{team_id}")
def change_team(
    team_id: str, body: TeamRequest, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    return teams.save_team(db, actor=user, team_id=team_id, client_ip=get_client_ip(request), **body.model_dump())


@router.delete("/teams/{team_id}")
def delete_team(
    team_id: str, request: Request, preview: bool = False, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    """Deletes a team, as if everybody left it."""
    return teams.delete_team(db, actor=user, team_id=team_id, preview=preview, client_ip=get_client_ip(request))
