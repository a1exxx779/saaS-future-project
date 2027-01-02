"""Domain service for Organization Admin Console: member management, role updates, suspension, and invite revocation."""

from __future__ import annotations

import json
import logging
from typing import Any, Iterable

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.cluster_access import allowed_clusters, only_operates
from app.core.time_utils import format_utc_iso
from app.db.models import (
    ClusterDB,
    NewOrgInviteDB,
    OrgInviteDB,
    ScimGroupDB,
    ScimGroupMemberDB,
    ScimTokenDB,
    TeamDB,
    TeamMemberDB,
    UserDB,
)
from app.services.audit import record_audit_event
from app.services.plans import require_room_for_user
from app.services.server_operator import is_operator_address

VALID_ROLES = ("viewer", "operator", "admin")


def _require_org_admin(user: UserDB) -> str:
    if (getattr(user, "role", None) or "viewer").lower() != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization admins can manage organization members and settings.",
        )
    return user.org_id


def _groups_giving_roles(db: Session, org_id: str, user_id: str | None = None) -> dict[str, list[str]]:
    """The names of the teams and the identity provider's groups that give each user the role they have, by user id. One with a
    lower role isn't named."""
    named: list[tuple[str, str]] = []
    for team, member, team_id in ((ScimGroupDB, ScimGroupMemberDB, ScimGroupMemberDB.group_id), (TeamDB, TeamMemberDB, TeamMemberDB.team_id)):
        query = (
            db.query(member.user_id, team.name)
            .join(team, team.id == team_id)
            .join(UserDB, UserDB.id == member.user_id)
            .filter(team.org_id == org_id, team.role == UserDB.role)
        )
        named += query.all() if user_id is None else query.filter(member.user_id == user_id).all()
    groups: dict[str, list[str]] = {}
    for member_id, name in sorted(named, key=lambda row: row[1].casefold()):
        groups.setdefault(member_id, []).append(name)
    return groups


def _role_from_group(user: UserDB) -> bool:
    """Groups don't decide the role of an address in OPERATOR_EMAILS, also when they did before it was added there."""
    return bool(user.role_from_group) and not is_operator_address(user.email)


def known_clusters(db: Session, org_id: str) -> set[str]:
    return {c for (c,) in db.query(ClusterDB.id).filter(ClusterDB.org_id == org_id)}


def limit_view(row: UserDB | OrgInviteDB | ScimGroupDB | TeamDB, known: set[str]) -> dict[str, Any]:
    """Which clusters a member may see, or an invite or a team gives. `operator_cluster_ids` is a list only for an operator who
    may change some of them and only look at the others. A cluster that was removed since isn't named."""
    sees, changes = allowed_clusters(row), only_operates(row)
    return {
        "all_clusters": sees is None,
        "cluster_ids": sorted(known.intersection(sees or ())),
        "operator_cluster_ids": None if changes is None else [c for c in changes if c in known],
    }


def limit_text(clusters: Iterable[str] | None) -> str:
    """For the audit log."""
    return "all" if clusters is None else "+".join(sorted(clusters)) or "none"


def chosen_clusters(db: Session, org_id: str, role: str, all_clusters: bool, cluster_ids: Iterable[str]) -> str | None:
    """What to store for an admin's choice, or a 400 that says what is wrong with it."""
    wanted = list(dict.fromkeys(c.strip() for c in cluster_ids if c.strip()))
    if all_clusters:
        if wanted:  # never "all" for somebody who meant to choose
            raise HTTPException(status_code=400, detail="Send all_clusters as false to limit somebody to these clusters.")
        return None
    if role == "admin":
        raise HTTPException(status_code=400, detail="An admin always sees every cluster. Choose the role viewer or operator to limit somebody to clusters.")
    if not wanted:
        raise HTTPException(status_code=400, detail="Choose at least one cluster, or let them see all clusters.")
    known = known_clusters(db, org_id)
    if unknown := [c for c in wanted if c not in known]:
        raise HTTPException(status_code=400, detail=f"Unknown cluster(s): {', '.join(unknown[:5])}.")
    return json.dumps(wanted)


def _serialize_member(u: UserDB, known: set[str], groups: list[str] | None = None) -> dict[str, Any]:
    created_str = format_utc_iso(u.created_at) if u.created_at and not isinstance(u.created_at, str) else u.created_at
    return {
        "id": u.id,
        "email": u.email,
        "full_name": u.full_name,
        "org_id": u.org_id,
        "role": (u.role or "viewer").lower(),
        "role_from_group": _role_from_group(u),
        "role_groups": (groups or []) if _role_from_group(u) else [],
        **limit_view(u, known),
        "clusters_from_group": _role_from_group(u) and u.team_access_json is not None,
        "is_active": True if u.is_active is None else bool(u.is_active),
        "mfa_enabled": bool(getattr(u, "mfa_enabled", False)),
        "created_at": created_str,
    }


def active_admin_ids(db: Session, org_id: str, *, lock_rows: bool = False) -> set[str]:
    q = db.query(UserDB).filter(UserDB.org_id == org_id, UserDB.role == "admin")
    if lock_rows:
        try:
            dialect = getattr(getattr(db.get_bind(), "dialect", None), "name", "")
            if dialect == "postgresql":
                q = q.with_for_update()
        except Exception as lock_exc:
            logging.getLogger(__name__).debug("Admin row lock skipped: %s", lock_exc)
    rows = q.all()
    return {r.id for r in rows if r.is_active is not False}


def active_admin_emails(db: Session, org_id: str) -> set[str]:
    rows = db.query(UserDB.email).filter(UserDB.org_id == org_id, UserDB.role == "admin", UserDB.is_active.isnot(False))
    return {email.lower() for (email,) in rows}


def refuse_losing_last_admin(db: Session, member: UserDB, detail: str) -> None:
    """Refuses (400) when `member`, about to be suspended, demoted or removed, is the only active admin left."""
    if (member.role or "").lower() == "admin" and member.is_active is not False:
        if len(active_admin_ids(db, member.org_id, lock_rows=True)) <= 1:
            raise HTTPException(status_code=400, detail=detail)


def revoke_open_invites_of(db: Session, member: UserDB) -> str:
    """Deletes the unused invites of a member who stops being an active admin, in the caller's transaction: with one
    they kept, they could sign up again. Returns what to add to the audit entry's details."""
    revoked = (
        db.query(OrgInviteDB)
        .filter(
            OrgInviteDB.org_id == member.org_id,
            OrgInviteDB.used_at.is_(None),
            func.lower(OrgInviteDB.created_by) == member.email.lower(),
        )
        .delete(synchronize_session=False)
    )
    revoked += (
        db.query(NewOrgInviteDB)
        .filter(NewOrgInviteDB.used_at.is_(None), func.lower(NewOrgInviteDB.created_by) == member.email.lower())
        .delete(synchronize_session=False)
    )
    return f", open_invites_revoked={revoked}" if revoked else ""


def follow_changed_email(db: Session, org_id: str, old: str, new: str) -> None:
    """Invites and SCIM tokens name their creator by email: keeps that true when it changes (caller's transaction)."""
    for model in (OrgInviteDB, ScimTokenDB):
        db.query(model).filter(model.org_id == org_id, func.lower(model.created_by) == old.lower()).update(
            {"created_by": new}, synchronize_session=False
        )
    db.query(NewOrgInviteDB).filter(func.lower(NewOrgInviteDB.created_by) == old.lower()).update(
        {"created_by": new}, synchronize_session=False
    )


def delete_member(db: Session, member: UserDB) -> str:
    """Deletes an account and its unused invites, and commits. The clusters it registered stay with the organization.
    Returns what to add to the audit entry's details."""
    invites = revoke_open_invites_of(db, member)
    # Detach owned clusters first and expire the ORM relationship so UserDB.clusters cascade='all, delete-orphan' never deletes org clusters
    db.query(ClusterDB).filter(ClusterDB.owner_id == member.id).update({"owner_id": None}, synchronize_session=False)
    db.flush()
    db.expire(member, ["clusters"])
    db.delete(member)
    db.commit()
    return invites


def list_org_members_service(db: Session, *, actor: UserDB) -> dict[str, Any]:
    org_id = _require_org_admin(actor)
    rows = (
        db.query(UserDB)
        .filter(UserDB.org_id == org_id)
        .order_by(UserDB.created_at.asc(), UserDB.email.asc())
        .all()
    )
    groups, known = _groups_giving_roles(db, org_id), known_clusters(db, org_id)
    return {
        "org_id": org_id,
        "total": len(rows),
        "members": [_serialize_member(u, known, groups.get(u.id)) for u in rows],
    }


def update_org_member_service(
    db: Session,
    *,
    actor: UserDB,
    member_id: str,
    role: str | None = None,
    is_active: bool | None = None,
    all_clusters: bool | None = None,
    cluster_ids: Iterable[str] = (),
    client_ip: str | None = None,
) -> dict[str, Any]:
    org_id = _require_org_admin(actor)
    member = db.query(UserDB).filter(UserDB.id == member_id, UserDB.org_id == org_id).first()
    if not member:
        raise HTTPException(status_code=404, detail=f"Member '{member_id}' not found in organization.")

    saw = allowed_clusters(member)
    new_role = (member.role or "viewer").lower()
    if role is not None:
        role_clean = role.strip().lower()
        if role_clean not in VALID_ROLES:
            raise HTTPException(status_code=400, detail="Role must be viewer, operator, or admin.")
        new_role = role_clean
        if new_role != (member.role or "viewer").lower():
            if _role_from_group(member):
                raise HTTPException(
                    status_code=409,
                    detail="This member's role comes from a team or a group in your identity provider. Change who is in it, or "
                    "what it may do: a team's under People, a group's under Sign-in.",
                )
            member.role_from_group = False

    new_limit, by_hand = member.cluster_ids_json, new_role != (member.role or "viewer").lower()
    if all_clusters is not None or cluster_ids:
        if _role_from_group(member) and member.team_access_json is not None:
            raise HTTPException(
                status_code=409,
                detail="The clusters this member sees come from their teams. Change the team's clusters, or who is in it.",
            )
        new_limit, by_hand = chosen_clusters(db, org_id, new_role, all_clusters is not False, cluster_ids), True
    elif by_hand and member.team_access_json is not None:  # what their former teams left them, from now on set by hand
        new_limit = None if saw is None else json.dumps(sorted(saw))

    new_active = True if member.is_active is None else bool(member.is_active)
    if is_active is not None:
        new_active = bool(is_active)

    if not (new_role == "admin" and new_active):
        refuse_losing_last_admin(db, member, "Cannot demote or suspend the last active admin of the organization.")

    prev_role = member.role
    prev_active = True if member.is_active is None else bool(member.is_active)
    if new_active and not prev_active:
        require_room_for_user(db, org_id)
    member.role = new_role
    member.is_active = new_active
    member.cluster_ids_json = new_limit
    if by_hand:
        member.team_access_json = None
    invites = "" if new_role == "admin" and new_active else revoke_open_invites_of(db, member)
    db.commit()
    db.refresh(member)

    record_audit_event(
        db,
        action="ORG_MEMBER_UPDATE",
        org_id=org_id,
        actor_id=actor.id,
        actor_email=actor.email,
        target=member.email,
        result="SUCCESS",
        ip_address=client_ip,
        details=f"member_id={member.id}, role:{prev_role}->{new_role}, active:{prev_active}->{new_active}"
        + (f", clusters:{limit_text(saw)}->{limit_text(allowed_clusters(member))}" if allowed_clusters(member) != saw else "")
        + invites,
    )
    return _serialize_member(member, known_clusters(db, org_id), _groups_giving_roles(db, org_id, member.id).get(member.id))


def remove_org_member_service(
    db: Session,
    *,
    actor: UserDB,
    member_id: str,
    client_ip: str | None = None,
) -> dict[str, Any]:
    org_id = _require_org_admin(actor)
    if member_id == actor.id:
        raise HTTPException(status_code=400, detail="Admins cannot remove their own account from the organization.")

    member = db.query(UserDB).filter(UserDB.id == member_id, UserDB.org_id == org_id).first()
    if not member:
        raise HTTPException(status_code=404, detail=f"Member '{member_id}' not found in organization.")

    refuse_losing_last_admin(db, member, "Cannot remove the last active admin of the organization.")
    member_email = member.email
    invites = delete_member(db, member)

    record_audit_event(
        db,
        action="ORG_MEMBER_REMOVE",
        org_id=org_id,
        actor_id=actor.id,
        actor_email=actor.email,
        target=member_email,
        result="SUCCESS",
        ip_address=client_ip,
        details=f"member_id={member_id}{invites}",
    )
    return {"status": "REMOVED", "member_id": member_id, "email": member_email}


def revoke_org_invite_service(
    db: Session,
    *,
    actor: UserDB,
    invite_id: str,
    client_ip: str | None = None,
) -> dict[str, Any]:
    org_id = _require_org_admin(actor)
    inv = db.query(OrgInviteDB).filter(OrgInviteDB.id == invite_id, OrgInviteDB.org_id == org_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail=f"Invite '{invite_id}' not found.")
    if inv.used_at:
        raise HTTPException(status_code=400, detail="Cannot revoke an invite that has already been redeemed.")

    target_label = inv.email or inv.id
    db.delete(inv)
    db.commit()

    record_audit_event(
        db,
        action="ORG_INVITE_REVOKE",
        org_id=org_id,
        actor_id=actor.id,
        actor_email=actor.email,
        target=target_label,
        result="SUCCESS",
        ip_address=client_ip,
        details=f"invite_id={invite_id}",
    )
    return {"status": "REVOKED", "invite_id": invite_id}
