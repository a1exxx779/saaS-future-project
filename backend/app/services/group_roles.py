"""Roles that come from the identity provider's groups (v5 item 22).

The identity provider says who is in which group (app.services.scim_groups). An organization's admin says here which role
a group gives; a group without one decides nothing. A user in groups with roles has the highest of them, and it changes
with the groups, not by hand (`users.role_from_group`).

- Leaving the last such group takes the role away: the user gets the default role of the single sign-on settings, or keeps
  the one they have if that is lower.
- Taking the role off a group is an admin's own decision, not the identity provider's: its members keep the role they
  have, and it is changed by hand again.
- Nobody else's role changes, and an organization always keeps an active admin.
- Groups never change the role of an address in OPERATOR_EMAILS: with the admin role it runs the server.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.time_utils import format_utc_iso, utc_now
from app.db.locks import advisory_xact_lock
from app.db.models import ScimGroupDB, ScimGroupMemberDB, UserDB
from app.services.audit import record_audit_event
from app.services.org_admin_service import VALID_ROLES, active_admin_ids, revoke_open_invites_of
from app.services.scim import new_user_role
from app.services.server_operator import is_operator_address

CHANGES_SHOWN = 5
_IDS_AT_A_TIME = 500


@dataclass(frozen=True)
class RoleChange:
    user_id: str
    email: str
    before: str
    after: str
    note: str = ""


@dataclass
class Settled:
    changes: list[RoleChange] = field(default_factory=list)
    released: int = 0  # keep their role, which is changed by hand from now on


def _level(role: Optional[str]) -> int:
    return VALID_ROLES.index(role) if role in VALID_ROLES else 0


def in_parts(ids: Iterable[str]) -> Iterator[list[str]]:
    ordered = sorted(ids)
    for start in range(0, len(ordered), _IDS_AT_A_TIME):
        yield ordered[start:start + _IDS_AT_A_TIME]


def lock_groups(db: Session, org_id: str) -> None:
    """One change to an organization's groups at a time, until the caller commits. Two at once would each work out a
    user's role without the other's change."""
    advisory_xact_lock(db, f"zelqora:groups:{org_id}")


def member_ids(db: Session, group_id: str) -> set[str]:
    return {user_id for (user_id,) in db.query(ScimGroupMemberDB.user_id).filter(ScimGroupMemberDB.group_id == group_id)}


def settle_roles(db: Session, org_id: str, user_ids: set[str], *, keep_role: bool = False) -> Settled:
    """Gives these users the role their groups now say, in the caller's transaction, which holds `lock_groups`. With
    `keep_role`, one who is in no group with a role any more keeps theirs. Refuses (400) to leave no active admin."""
    settled = Settled()
    if not user_ids:
        return settled
    db.flush()
    # Before any user is read or changed, and in one place: whoever else changes admins waits here.
    admins = active_admin_ids(db, org_id, lock_rows=True)
    left = set(admins)
    lowest = new_user_role(db, org_id)
    for ids in in_parts(user_ids):
        given: dict[str, str] = {}
        for user_id, role in (
            db.query(ScimGroupMemberDB.user_id, ScimGroupDB.role)
            .join(ScimGroupDB, ScimGroupDB.id == ScimGroupMemberDB.group_id)
            .filter(ScimGroupDB.org_id == org_id, ScimGroupDB.role.isnot(None), ScimGroupMemberDB.user_id.in_(ids))
        ):
            given[user_id] = max(given.get(user_id, role), role, key=_level)
        for user in db.query(UserDB).filter(UserDB.org_id == org_id, UserDB.id.in_(ids)).populate_existing():
            before, after = (user.role or "viewer").lower(), given.get(user.id)
            if is_operator_address(user.email) or (after is None and not user.role_from_group):
                continue
            user.role_from_group = after is not None
            if after is None:
                settled.released += keep_role
                after = before if keep_role else min(before, lowest, key=_level)
            if after == before:
                continue
            user.role = after
            note = ""
            if after == "admin":
                if user.is_active is not False:
                    left.add(user.id)
            elif before == "admin":
                left.discard(user.id)
                note = revoke_open_invites_of(db, user)
            settled.changes.append(RoleChange(user.id, user.email, before, after, note))
    if admins and not left:
        raise HTTPException(
            status_code=400,
            detail="This would leave the organization without an active admin. Make somebody else an admin first, or change "
            "the group's role on the Organization page.",
        )
    db.flush()
    return settled


def audit_changes(
    db: Session, org_id: str, settled: Settled, *, group: str, actor_id: str, actor_email: str, client_ip: Optional[str]
) -> None:
    """One entry for each user whose role changed. After the commit."""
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
            details=f"member_id={change.user_id}, role:{change.before}->{change.after}{change.note}, group={group}"[:500],
        )


# ---------------------------------------------------------------------------
# The Organization page (admins)


def groups_view(db: Session, org_id: str) -> dict[str, Any]:
    counts = dict(
        db.query(ScimGroupMemberDB.group_id, func.count()).filter(ScimGroupMemberDB.org_id == org_id).group_by(ScimGroupMemberDB.group_id).all()
    )
    rows = db.query(ScimGroupDB).filter(ScimGroupDB.org_id == org_id).order_by(ScimGroupDB.name_key.asc()).all()
    return {
        "default_role": new_user_role(db, org_id),
        "groups": [
            {
                "id": g.id, "name": g.name, "role": g.role, "members": counts.get(g.id, 0),
                "updated_at": format_utc_iso(g.updated_at),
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
    db: Session, *, actor: UserDB, group_id: str, role: Optional[str], preview: bool, client_ip: Optional[str]
) -> dict[str, Any]:
    """Gives a group a role, or none. With `preview`, only says whose role it would change: the same steps, taken back."""
    org_id, actor_id, actor_email = actor.org_id, actor.id, actor.email
    if role is not None and role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="Role must be viewer, operator, or admin, or none.")
    lock_groups(db, org_id)
    group = _group(db, org_id, group_id)
    name, before = group.name, group.role
    settled = Settled()
    if role != before:
        group.role, group.updated_at = role, utc_now()
        settled = settle_roles(db, org_id, member_ids(db, group_id), keep_role=True)
    if preview:
        db.rollback()
    else:
        db.commit()
        if role != before:
            record_audit_event(
                db, action="ORG_GROUP_ROLE_SET", org_id=org_id, actor_id=actor_id, actor_email=actor_email, target=name,
                result="SUCCESS", ip_address=client_ip, details=f"group_id={group_id}, role:{before or 'none'}->{role or 'none'}",
            )
            audit_changes(db, org_id, settled, group=name, actor_id=actor_id, actor_email=actor_email, client_ip=client_ip)
    settled.changes.sort(key=lambda c: c.user_id != actor_id)  # their own role first: it must not hide among the others
    return {
        "id": group_id,
        "role": role,
        "changed": len(settled.changes),
        "released": settled.released,
        "changes": [
            {"user_id": c.user_id, "email": c.email, "from": c.before, "to": c.after} for c in settled.changes[:CHANGES_SHOWN]
        ],
    }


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
