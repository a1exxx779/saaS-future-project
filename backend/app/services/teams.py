"""Teams that an admin makes here (Growth item 3, part B): a name, members, a role and the clusters it is for.

They work like the identity provider's groups with a role, and the rules for both are in app.services.group_roles. They are kept
apart from those because a SCIM token must neither see nor change them, and both may have a team of the same name.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from fastapi import HTTPException
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.cluster_access import stored_limit
from app.core.time_utils import format_utc_iso, utc_now
from app.db.models import TeamDB, TeamMemberDB, UserDB
from app.services.audit import record_audit_event
from app.services.group_roles import Settled, audit_changes, changes_view, in_parts, lock_groups, settle_roles
from app.services.org_admin_service import chosen_clusters, known_clusters, limit_text, limit_view

MAX_TEAMS_PER_ORG = 200
MAX_NAME = 80


def teams_view(db: Session, org_id: str) -> dict[str, Any]:
    members: dict[str, list[str]] = {}
    for team_id, user_id in db.query(TeamMemberDB.team_id, TeamMemberDB.user_id).filter(TeamMemberDB.org_id == org_id):
        members.setdefault(team_id, []).append(user_id)
    known = known_clusters(db, org_id)
    rows = db.query(TeamDB).filter(TeamDB.org_id == org_id).order_by(TeamDB.name_key.asc()).all()
    return {
        "teams": [
            {
                "id": t.id, "name": t.name, "role": t.role, **limit_view(t, known), "member_ids": sorted(members.get(t.id, [])),
                "updated_at": format_utc_iso(t.updated_at),
            }
            for t in rows
        ]
    }


def _team(db: Session, org_id: str, team_id: str) -> TeamDB:
    team = db.query(TeamDB).filter(TeamDB.id == team_id, TeamDB.org_id == org_id).first()
    if team is None:
        raise HTTPException(status_code=404, detail="Team not found.")
    return team


def _name(raw: str) -> str:
    name = " ".join(raw.split())
    if not name or len(name) > MAX_NAME or not name.isprintable():
        raise HTTPException(status_code=400, detail=f"Give the team a name of at most {MAX_NAME} characters.")
    return name


def _members(db: Session, team_id: str) -> set[str]:
    return {user_id for (user_id,) in db.query(TeamMemberDB.user_id).filter(TeamMemberDB.team_id == team_id)}


def _require_members(db: Session, org_id: str, user_ids: set[str]) -> None:
    known: set[str] = set()
    for ids in in_parts(user_ids):
        known |= {i for (i,) in db.query(UserDB.id).filter(UserDB.org_id == org_id, UserDB.id.in_(ids))}
    if user_ids - known:  # the same answer for nobody's id and another organization's
        raise HTTPException(status_code=400, detail="Somebody you chose isn't in your organization any more. Reload the page.")


def _changed_meanwhile() -> HTTPException:
    return HTTPException(status_code=409, detail="Somebody else changed the team or one of its members at the same moment. Try again.")


def save_team(
    db: Session,
    *,
    actor: UserDB,
    team_id: Optional[str],
    name: str,
    role: str,
    all_clusters: bool,
    cluster_ids: Iterable[str],
    member_ids: Iterable[str],
    preview: bool,
    client_ip: Optional[str],
) -> dict[str, Any]:
    """Makes a team (without `team_id`) or changes one. With `preview`, only says whose access that would change: the same steps,
    taken back."""
    org_id, actor_id, actor_email = actor.org_id, actor.id, actor.email
    name = _name(name)
    lock_groups(db, org_id)
    team = None if team_id is None else _team(db, org_id, team_id)
    clusters, after = chosen_clusters(db, org_id, role, all_clusters, cluster_ids), set(member_ids)
    _require_members(db, org_id, after)
    same_name = db.query(TeamDB.id).filter(TeamDB.org_id == org_id, TeamDB.name_key == name.casefold(), TeamDB.id != (team_id or "")).first()
    if same_name:
        raise HTTPException(status_code=409, detail=f"There is already a team called {name}.")
    if team is None:
        if db.query(TeamDB).filter(TeamDB.org_id == org_id).count() >= MAX_TEAMS_PER_ORG:
            raise HTTPException(status_code=400, detail=f"An organization can have at most {MAX_TEAMS_PER_ORG} teams.")
        team, before, was = TeamDB(org_id=org_id), set(), ("none", "none", None)
        db.add(team)
    else:
        before, was = _members(db, team.id), (team.name, team.role, team.cluster_ids_json)
    joined, gone = after - before, before - after
    try:
        team.name, team.name_key, team.role, team.cluster_ids_json, team.updated_at = name, name.casefold(), role, clusters, utc_now()
        db.flush()
        for ids in in_parts(gone):
            db.query(TeamMemberDB).filter(TeamMemberDB.team_id == team.id, TeamMemberDB.user_id.in_(ids)).delete(synchronize_session=False)
        if joined:
            db.execute(insert(TeamMemberDB), [{"team_id": team.id, "user_id": i, "org_id": org_id} for i in sorted(joined)])
        settled = settle_roles(db, org_id, before | after)
        saved_id = team.id
        db.rollback() if preview else db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _changed_meanwhile() from exc
    if not preview:
        notes = [f"team_id={saved_id}", f"members:+{len(joined)}-{len(gone)}", f"role:{was[1]}->{role}"]
        notes.append(f"clusters:{limit_text(stored_limit(was[2])) if team_id else 'none'}->{limit_text(stored_limit(clusters))}")
        if team_id and was[0] != name:
            notes.append(f"name:{was[0]}->{name}")
        _audit(db, "TEAM_UPDATE" if team_id else "TEAM_CREATE", org_id, actor_id, actor_email, name, client_ip, ", ".join(notes), settled)
    return {"id": None if preview and team_id is None else saved_id, "role": role, **changes_view(settled, actor_id)}


def delete_team(db: Session, *, actor: UserDB, team_id: str, preview: bool, client_ip: Optional[str]) -> dict[str, Any]:
    """Deletes a team. Its members lose what it gave, as if each had left."""
    org_id, actor_id, actor_email = actor.org_id, actor.id, actor.email
    lock_groups(db, org_id)
    team = _team(db, org_id, team_id)
    name, members = team.name, _members(db, team_id)
    db.query(TeamMemberDB).filter(TeamMemberDB.team_id == team_id).delete(synchronize_session=False)
    db.delete(team)
    settled = settle_roles(db, org_id, members)
    db.rollback() if preview else db.commit()
    if not preview:
        _audit(db, "TEAM_DELETE", org_id, actor_id, actor_email, name, client_ip, f"team_id={team_id}, members={len(members)}", settled)
    return {"id": team_id, "role": None, **changes_view(settled, actor_id)}


def _audit(
    db: Session, action: str, org_id: str, actor_id: str, actor_email: str, name: str, client_ip: Optional[str], details: str, settled: Settled
) -> None:
    record_audit_event(
        db, action=action, org_id=org_id, actor_id=actor_id, actor_email=actor_email, target=name, result="SUCCESS", ip_address=client_ip,
        details=details[:500],
    )
    audit_changes(db, org_id, settled, group=name, actor_id=actor_id, actor_email=actor_email, client_ip=client_ip)
