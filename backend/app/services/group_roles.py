"""What people may do because of their teams (v5 item 22, Growth item 3).

A team is a group of the identity provider, which says who is in it (app.services.scim_groups), or one that an admin made here
(app.services.teams). An admin gives it a role and, for a viewer or operator, the clusters that role is for; a group without a
role decides nothing. What somebody's teams give is theirs, and it changes with the teams, not by hand (`users.role_from_group`).

- Each role counts for its own team's clusters only: an operator through one team and a viewer through another changes the first
  one's clusters and only looks at the other's (`users.team_access_json`, app.core.cluster_access). `users.role` is the highest.
- A team for all clusters gives those an admin lets the person see: a limit set by hand still holds.
- Leaving the last team takes away what it gave: the user gets the default role of the single sign-on settings, or keeps the
  one they have if that is lower. If a team had chosen clusters, they see none until an admin or a team gives them some.
- Taking the role off a group of the identity provider is an admin's own decision: its members keep what they have, and it is
  changed by hand again.
- Nobody else's access changes, and an organization always keeps an active admin.
- Teams never change an address in OPERATOR_EMAILS: with the admin role it runs the server.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.cluster_access import allowed_clusters, only_operates, stored_limit
from app.core.time_utils import format_utc_iso, utc_now
from app.db.locks import advisory_xact_lock
from app.db.models import ScimGroupDB, ScimGroupMemberDB, TeamDB, TeamMemberDB, UserDB
from app.services.audit import record_audit_event
from app.services.org_admin_service import (
    VALID_ROLES,
    active_admin_ids,
    chosen_clusters,
    known_clusters,
    limit_text,
    limit_view,
    revoke_open_invites_of,
)
from app.services.scim import new_user_role
from app.services.server_operator import is_operator_address

CHANGES_SHOWN = 5
_IDS_AT_A_TIME = 500


@dataclass(frozen=True)
class AccessChange:
    user_id: str
    email: str
    before: str  # the role
    after: str
    clusters_before: dict[str, Any]  # as `limit_view` shows them
    clusters_after: dict[str, Any]
    clusters_note: str = ""  # for the audit log; empty when they stay the same
    note: str = ""


@dataclass
class Settled:
    changes: list[AccessChange] = field(default_factory=list)
    released: int = 0  # keep what they have, which is changed by hand from now on


def _level(role: Optional[str]) -> int:
    return VALID_ROLES.index(role) if role in VALID_ROLES else 0


def in_parts(ids: Iterable[str]) -> Iterator[list[str]]:
    ordered = sorted(ids)
    for start in range(0, len(ordered), _IDS_AT_A_TIME):
        yield ordered[start:start + _IDS_AT_A_TIME]


def lock_groups(db: Session, org_id: str) -> None:
    """One change to an organization's groups and teams at a time, until the caller commits. Two at once would each work out a
    user's role without the other's change."""
    advisory_xact_lock(db, f"zelqora:groups:{org_id}")


def member_ids(db: Session, group_id: str) -> set[str]:
    return {user_id for (user_id,) in db.query(ScimGroupMemberDB.user_id).filter(ScimGroupMemberDB.group_id == group_id)}


def _given(db: Session, org_id: str, user_ids: list[str]) -> dict[str, list[tuple[str, Optional[str]]]]:
    """The role and the clusters (as stored) that each team of these users gives."""
    given: dict[str, list[tuple[str, Optional[str]]]] = {}
    groups = (
        db.query(ScimGroupMemberDB.user_id, ScimGroupDB.role, ScimGroupDB.cluster_ids_json)
        .join(ScimGroupDB, ScimGroupDB.id == ScimGroupMemberDB.group_id)
        .filter(ScimGroupDB.org_id == org_id, ScimGroupDB.role.isnot(None), ScimGroupMemberDB.user_id.in_(user_ids))
    )
    teams = (
        db.query(TeamMemberDB.user_id, TeamDB.role, TeamDB.cluster_ids_json)
        .join(TeamDB, TeamDB.id == TeamMemberDB.team_id)
        .filter(TeamDB.org_id == org_id, TeamMemberDB.user_id.in_(user_ids))
    )
    for rows in (groups, teams):
        for user_id, role, clusters in rows:
            given.setdefault(user_id, []).append((role, clusters))
    return given


def _access(role: str, given: list[tuple[str, Optional[str]]]) -> Optional[str]:
    """What `users.team_access_json` holds for somebody whose teams give this. Only needed when one chose clusters."""
    limits = {(r, None if clusters is None else tuple(sorted(stored_limit(clusters) or ()))) for r, clusters in given}
    if role == "admin" or all(ids is None for _, ids in limits):
        return None
    return json.dumps(sorted(limits, key=repr))


def _sees(user: UserDB) -> tuple[Any, ...]:
    return allowed_clusters(user, "viewer"), only_operates(user)


def _clusters_text(user: UserDB) -> str:
    sees, changes = _sees(user)
    return limit_text(sees) + ("" if changes is None else f" (operator:{limit_text(changes)})")


def settle_roles(db: Session, org_id: str, user_ids: set[str], *, keep_role: bool = False) -> Settled:
    """Gives these users the role and the clusters their teams now say, in the caller's transaction, which holds `lock_groups`.
    With `keep_role`, one who is in no team with a role any more keeps theirs. Refuses (400) to leave no active admin."""
    settled = Settled()
    if not user_ids:
        return settled
    db.flush()
    # Before any user is read or changed, and in one place: whoever else changes admins waits here.
    admins = active_admin_ids(db, org_id, lock_rows=True)
    left = set(admins)
    lowest, known = new_user_role(db, org_id), known_clusters(db, org_id)
    for ids in in_parts(user_ids):
        given = _given(db, org_id, ids)
        for user in db.query(UserDB).filter(UserDB.org_id == org_id, UserDB.id.in_(ids)).populate_existing():
            before, teams = (user.role or "viewer").lower(), given.get(user.id, [])
            if is_operator_address(user.email) or (not teams and not user.role_from_group):
                continue
            user.role_from_group = bool(teams)
            if not teams and keep_role:
                settled.released += 1
                continue
            saw, clusters_before, text_before = _sees(user), limit_view(user, known), _clusters_text(user)
            if teams:
                after = max((role for role, _ in teams), key=_level)
                user.team_access_json = _access(after, teams)
            else:
                after = min(before, lowest, key=_level)
                if user.team_access_json is not None:
                    user.team_access_json = "[]"  # nothing, rather than every cluster
            user.role = after
            if after == before and _sees(user) == saw:
                continue
            note = ""
            if after == "admin":
                if user.is_active is not False:
                    left.add(user.id)
            elif before == "admin":
                left.discard(user.id)
                note = revoke_open_invites_of(db, user)
            clusters_note = "" if _sees(user) == saw else f", clusters:{text_before}->{_clusters_text(user)}"
            settled.changes.append(AccessChange(
                user.id, user.email, before, after, clusters_before, limit_view(user, known), clusters_note, note,
            ))
    if admins and not left:
        raise HTTPException(
            status_code=400,
            detail="This would leave the organization without an active admin. Make somebody else an admin first, or change "
            "the group's role in Settings, under Sign-in, or the team's under People.",
        )
    db.flush()
    return settled


def audit_changes(
    db: Session, org_id: str, settled: Settled, *, group: str, actor_id: str, actor_email: str, client_ip: Optional[str]
) -> None:
    """One entry for each user whose role or clusters changed. After the commit."""
    for change in settled.changes:
        record_audit_event(
            db,
            action="GROUP_ROLE_CHANGE",
            org_id=org_id,
            actor_id=actor_id,
            actor_email=actor_email,
            target=change.email,
            result="SUCCESS",
            ip_address=client_ip,
            details=f"member_id={change.user_id}, role:{change.before}->{change.after}{change.note}, group={group}{change.clusters_note}"[:500],
        )


def changes_view(settled: Settled, actor_id: str) -> dict[str, Any]:
    """Whose access a change touches, for the admin who makes it."""
    settled.changes.sort(key=lambda c: c.user_id != actor_id)  # their own first: it must not hide among the others
    return {
        "changed": len(settled.changes),
        "released": settled.released,
        "changes": [
            {
                "user_id": c.user_id, "email": c.email, "from": c.before, "to": c.after,
                "clusters_from": c.clusters_before, "clusters_to": c.clusters_after,
            }
            for c in settled.changes[:CHANGES_SHOWN]
        ],
    }


# ---------------------------------------------------------------------------
# Settings, Sign-in (admins)


def groups_view(db: Session, org_id: str) -> dict[str, Any]:
    counts = dict(
        db.query(ScimGroupMemberDB.group_id, func.count()).filter(ScimGroupMemberDB.org_id == org_id).group_by(ScimGroupMemberDB.group_id).all()
    )
    rows = db.query(ScimGroupDB).filter(ScimGroupDB.org_id == org_id).order_by(ScimGroupDB.name_key.asc()).all()
    known = known_clusters(db, org_id)
    return {
        "default_role": new_user_role(db, org_id),
        "groups": [
            {
                "id": g.id, "name": g.name, "role": g.role, "members": counts.get(g.id, 0),
                **limit_view(g, known), "updated_at": format_utc_iso(g.updated_at),
            }
            for g in rows
        ],
    }


def _group(db: Session, org_id: str, group_id: str) -> ScimGroupDB:
    group = db.query(ScimGroupDB).filter(ScimGroupDB.id == group_id, ScimGroupDB.org_id == org_id).first()
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found.")
    return group


def set_group_role(
    db: Session, *, actor: UserDB, group_id: str, role: Optional[str], preview: bool, client_ip: Optional[str],
    all_clusters: Optional[bool] = None, cluster_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Gives a group a role and the clusters it is for, or none. Clusters that aren't mentioned stay as they are. With `preview`,
    only says whose access it would change: the same steps, taken back."""
    org_id, actor_id, actor_email = actor.org_id, actor.id, actor.email
    if role is not None and role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="Role must be viewer, operator, or admin, or none.")
    lock_groups(db, org_id)
    group = _group(db, org_id, group_id)
    name, before, clusters_before, cluster_ids = group.name, group.role, group.cluster_ids_json, list(cluster_ids)
    if role is None:
        if cluster_ids:
            raise HTTPException(status_code=400, detail="Clusters need a role: choose viewer or operator.")
        clusters = None
    elif all_clusters is not None or cluster_ids:
        clusters = chosen_clusters(db, org_id, role, all_clusters is not False, cluster_ids)
    else:
        clusters = None if role == "admin" else clusters_before
    settled, other = Settled(), (role, clusters) != (before, clusters_before)
    if other:
        group.role, group.cluster_ids_json, group.updated_at = role, clusters, utc_now()
        settled = settle_roles(db, org_id, member_ids(db, group_id), keep_role=True)
    if preview:
        db.rollback()
    else:
        db.commit()
        if other:
            record_audit_event(
                db, action="ORG_GROUP_ROLE_SET", org_id=org_id, actor_id=actor_id, actor_email=actor_email, target=name,
                result="SUCCESS", ip_address=client_ip, details=f"group_id={group_id}, role:{before or 'none'}->{role or 'none'}"
                + (f", clusters:{limit_text(stored_limit(clusters_before))}->{limit_text(stored_limit(clusters))}" if clusters != clusters_before else ""),
            )
            audit_changes(db, org_id, settled, group=name, actor_id=actor_id, actor_email=actor_email, client_ip=client_ip)
    return {"id": group_id, "role": role, **changes_view(settled, actor_id)}


def remove_group(db: Session, *, actor: UserDB, group_id: str, client_ip: Optional[str]) -> dict[str, Any]:
    """Forgets a group the identity provider left behind. Only one without a role, so nobody's role changes by it."""
    org_id = actor.org_id
    lock_groups(db, org_id)
    group = _group(db, org_id, group_id)
    if group.role is not None:
        raise HTTPException(status_code=409, detail="This group gives its members a role. Set it to no role first.")
    name = group.name
    db.delete(group)
    db.commit()
    record_audit_event(
        db, action="ORG_GROUP_REMOVE", org_id=org_id, actor_id=actor.id, actor_email=actor.email, target=name, result="SUCCESS",
        ip_address=client_ip, details=f"group_id={group_id}",
    )
    return {"status": "REMOVED", "id": group_id}
