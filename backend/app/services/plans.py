"""Plans and their limits on clusters, nodes and users (roadmap item 22).

An organization's plan is set by the operator (`python -m app.manage_plans`); no API changes it, so a customer can't
raise their own limits. An organization without a plan has no limits: the operator's own, and every one from before
plans existed. Limits are checked only when something is added: going over one (a smaller plan) never disconnects a
cluster or signs a user out.

Nodes are never refused: a connected cluster adds them by itself, often when it's in trouble. An organization that uses
all its nodes can't connect another cluster, and `manage_plans list` shows the operator who is over a limit.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import and_, func, not_, or_
from sqlalchemy.orm import Session

from app.core.time_utils import utc_now
from app.db.locks import advisory_xact_lock
from app.db.models import ClusterDB, OrganizationDB, OrgInviteDB, UserDB

logger = logging.getLogger("zelqora.plans")


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    max_clusters: Optional[int]  # None: no limit
    max_nodes: Optional[int]  # in all its clusters together
    max_users: Optional[int]


PLANS = {
    plan.id: plan
    for plan in (
        Plan("free", "Free", max_clusters=1, max_nodes=10, max_users=3),
        Plan("pro", "Pro", max_clusters=10, max_nodes=50, max_users=25),
        Plan("enterprise", "Enterprise", max_clusters=None, max_nodes=None, max_users=None),
    )
}
SIGNUP_PLAN_SETTING = "SIGNUP_PLAN"
DEFAULT_SIGNUP_PLAN = "free"

# Accounts an organization may hold for each place in its plan, suspended ones included (see require_room_for_account).
ACCOUNTS_PER_PLACE = 10

# A demo cluster doesn't use up the plan, until an agent reports to it: then it shows a real cluster.
_IS_DEMO = and_(ClusterDB.is_mock.is_(True), ClusterDB.last_telemetry_pushed_at.is_(None))


def signup_plan() -> str:
    """The plan of an organization created by signing up: SIGNUP_PLAN, or Free."""
    wanted = os.getenv(SIGNUP_PLAN_SETTING, "").strip().lower() or DEFAULT_SIGNUP_PLAN
    if wanted not in PLANS:
        logger.error("%s=%r is not a plan (%s); using %s", SIGNUP_PLAN_SETTING, wanted, ", ".join(PLANS), DEFAULT_SIGNUP_PLAN)
        return DEFAULT_SIGNUP_PLAN
    return wanted


def organization_plan(db: Session, org_id: str) -> Optional[Plan]:
    """The organization's plan, or None when it has none (no limits)."""
    plan_id = db.query(OrganizationDB.plan).filter(OrganizationDB.id == org_id).scalar()
    if plan_id and plan_id not in PLANS:
        logger.error("Organization %s has an unknown plan %r: no limits apply to it", org_id, plan_id)
    return PLANS.get(plan_id or "")


def count_clusters(db: Session, org_id: str) -> int:
    return db.query(ClusterDB).filter(ClusterDB.org_id == org_id, not_(_IS_DEMO)).count()


def count_nodes(db: Session, org_id: str) -> int:
    """The nodes of its real clusters, as each one last reported them. A negative count must not hide other nodes."""
    return (
        db.query(func.coalesce(func.sum(ClusterDB.total_nodes), 0))
        .filter(ClusterDB.org_id == org_id, not_(_IS_DEMO), ClusterDB.total_nodes > 0)
        .scalar()
    )


def count_users(db: Session, org_id: str) -> int:
    """Suspended users don't count."""
    return db.query(UserDB).filter(UserDB.org_id == org_id, or_(UserDB.is_active.is_(None), UserDB.is_active.is_(True))).count()


def count_open_invites(db: Session, org_id: str) -> int:
    return (
        db.query(OrgInviteDB)
        .filter(OrgInviteDB.org_id == org_id, OrgInviteDB.used_at.is_(None), OrgInviteDB.expires_at > utc_now())
        .count()
    )


def _limited_plan(db: Session, org_id: str, *limits: str) -> Optional[Plan]:
    """The plan when it has one of `limits`, with the organization's additions held one at a time (PostgreSQL) until the
    caller commits: two requests must not both take the last place."""
    plan = organization_plan(db, org_id)
    if plan is None or all(getattr(plan, limit) is None for limit in limits):
        return None
    advisory_xact_lock(db, f"zelqora:plan:{org_id}")
    return plan


def _refuse(message: str) -> HTTPException:
    # 402 and not 403: 403 says the role or token isn't allowed, and an address whose agents get it often is cut off.
    return HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=message)


def _several(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def require_room_for_clusters(db: Session, org_id: str, adding: int = 1) -> None:
    """Refuses (402) when `adding` more real clusters don't fit the plan, or its nodes are all used. Call it in the
    transaction that adds them."""
    plan = _limited_plan(db, org_id, "max_clusters", "max_nodes") if adding > 0 else None
    if plan is None:
        return
    used = count_clusters(db, org_id)
    if plan.max_clusters is not None and used + adding > plan.max_clusters:
        raise _refuse(
            f"The {plan.name} plan includes {_several(plan.max_clusters, 'cluster')}. This organization has {used}, and "
            f"this would add {adding}. Remove a cluster or move to a bigger plan. Demo clusters don't count."
        )
    nodes = count_nodes(db, org_id)
    if plan.max_nodes is not None and nodes >= plan.max_nodes:
        raise _refuse(
            f"The {plan.name} plan includes {_several(plan.max_nodes, 'node')} in all clusters together. This organization's "
            f"clusters have {nodes}, so no cluster can be added. Remove a cluster or move to a bigger plan. The connected "
            "clusters keep working."
        )


def require_room_for_user(db: Session, org_id: str) -> None:
    """Refuses (402) when one more active user doesn't fit the plan. Call it in the transaction that adds them."""
    plan = _limited_plan(db, org_id, "max_users")
    if plan is not None and count_users(db, org_id) >= plan.max_users:
        raise _refuse(
            f"This organization's {plan.name} plan includes {_several(plan.max_users, 'user')}, and every place is taken. "
            "An organization admin can free one by suspending or removing a user, or move to a bigger plan."
        )


def require_room_for_account(db: Session, org_id: str) -> None:
    """Refuses (402) when the organization holds as many accounts as it may, suspended ones included. Those take no
    place in the plan, but each keeps its email address from being used anywhere else, so SCIM can't add them without
    end. Call it in the transaction that adds one."""
    plan = _limited_plan(db, org_id, "max_users")
    if plan is None:
        return
    most = plan.max_users * ACCOUNTS_PER_PLACE
    if db.query(UserDB).filter(UserDB.org_id == org_id).count() >= most:
        raise _refuse(
            f"This organization holds {most} accounts, suspended ones included, the most its {plan.name} plan allows. An "
            "organization admin can remove suspended users, or move to a bigger plan."
        )


def require_room_for_invite(db: Session, org_id: str) -> None:
    """Refuses (402) an invite that nobody could use: open invites count, each is a place already promised."""
    plan = _limited_plan(db, org_id, "max_users")
    if plan is None:
        return
    users, invites = count_users(db, org_id), count_open_invites(db, org_id)
    if users + invites >= plan.max_users:
        raise _refuse(
            f"The {plan.name} plan includes {_several(plan.max_users, 'user')}. This organization has "
            f"{_several(users, 'active user')} and {_several(invites, 'open invite')}. Suspend or remove a user, revoke an "
            "invite, or move to a bigger plan."
        )


def limits_exceeded(db: Session, org_id: str) -> list[str]:
    """What the organization uses more of than its plan includes, for the operator: nothing is cut off for it."""
    plan = organization_plan(db, org_id)
    if plan is None:
        return []
    used = (
        ("clusters", count_clusters(db, org_id), plan.max_clusters),
        ("nodes", count_nodes(db, org_id), plan.max_nodes),
        ("users", count_users(db, org_id), plan.max_users),
    )
    return [name for name, count, most in used if most is not None and count > most]


def plan_view(db: Session, org_id: str) -> dict[str, Any]:
    """What the organization sees: its plan, the limits (null: none) and what it uses of them."""
    plan = organization_plan(db, org_id)
    return {
        "plan": plan.id if plan else None,
        "name": plan.name if plan else None,
        "limits": {
            "clusters": plan.max_clusters if plan else None,
            "nodes": plan.max_nodes if plan else None,
            "users": plan.max_users if plan else None,
        },
        "usage": {
            "clusters": count_clusters(db, org_id),
            "nodes": count_nodes(db, org_id),
            "users": count_users(db, org_id),
            "open_invites": count_open_invites(db, org_id),
        },
    }
