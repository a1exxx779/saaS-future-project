"""Which clusters somebody may see (Growth item 3).

An admin can limit a viewer or operator to chosen clusters. The limit is enforced twice, so that one forgotten place isn't a
leak: `rbac.scoped_query` asks only for allowed clusters, and every request's database session leaves out the rows of the others,
whatever the query was written like (`limit_session`, called where the request's user is found).

An admin runs the whole organization and is never limited. A limit that somebody had before becoming an admin is kept: it counts
again when they stop being one.

A limit is set by hand (`cluster_ids_json`) or comes from the person's teams (`team_access_json`, app.services.group_roles). Teams
can make somebody an operator of some clusters and a viewer of others, so a request that changes something goes one step
further: `require_role("operator")` leaves only the clusters where they are an operator (`act_as_operator`).
"""

from __future__ import annotations

import json
from typing import Any, Optional

from sqlalchemy import event, false
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.db.models import Base, ClusterDB, UserDB

_SESSION_KEY = "only_clusters"
# The event of removing every cluster names none of them.
ALL_CLUSTERS_EVENT = "all"


def stored_limit(raw: Optional[str]) -> Optional[list[str]]:
    """The clusters in a `cluster_ids_json` column. None: no limit. What can't be read allows nothing."""
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def team_access(raw: Optional[str]) -> Optional[list[tuple[str, Optional[list[str]]]]]:
    """What is in `users.team_access_json`: a role and its clusters for each of the person's teams, where no clusters (None) means
    those an admin lets them see anyway. None: no team chose clusters. An empty list allows nothing, and so does what can't be
    read."""
    if raw is None:
        return None
    try:
        return [(str(role), None if ids is None else [str(i) for i in list(ids)]) for role, ids in json.loads(raw)]
    except (TypeError, ValueError):
        return []


def allowed_clusters(user: UserDB, role: Optional[str] = None) -> Optional[frozenset[str]]:
    """The ids of the clusters the user may see, or with the role "operator" those they may change. None: every cluster of their
    organization. Without a role it is what the request is about: `act_as_operator` makes it the second."""
    if (getattr(user, "role", None) or "viewer").lower() == "admin":
        return None
    by_hand = stored_limit(getattr(user, "cluster_ids_json", None))
    teams = team_access(getattr(user, "team_access_json", None))
    if teams is None:
        return None if by_hand is None else frozenset(by_hand)
    wanted = role or getattr(user, "acts_as", "viewer")
    limits = [by_hand if ids is None else ids for given, ids in teams if wanted == "viewer" or given == "operator"]
    return None if None in limits else frozenset(i for ids in limits for i in ids or ())


def only_allowed_clusters(views: list[dict[str, Any]], user: UserDB) -> list[dict[str, Any]]:
    """Settings with `all_clusters` and `cluster_ids` (alert destinations, repositories), as the user may see them: without those
    for other clusters, and without naming those."""
    allowed = allowed_clusters(user)
    if allowed is None:
        return views
    mine = [{**v, "cluster_ids": [c for c in v["cluster_ids"] if c in allowed]} for v in views]
    return [v for v in mine if v["all_clusters"] or v["cluster_ids"]]


def cluster_column(model: Any) -> Any:
    """The column that says which cluster a row belongs to, or None for a table without one."""
    return ClusterDB.id if model is ClusterDB else getattr(model, "cluster_id", None)


def limit_session(db: Session, user: UserDB) -> None:
    """From here on, `db` finds only rows of the clusters the user may see."""
    db.info[_SESSION_KEY] = allowed_clusters(user)


def only_operates(user: UserDB) -> Optional[list[str]]:
    """The clusters an operator may change, when they see others too. None: no difference, or not an operator."""
    changes = allowed_clusters(user, "operator")
    if (getattr(user, "role", None) or "viewer").lower() != "operator" or changes is None or changes == allowed_clusters(user, "viewer"):
        return None
    return sorted(changes)


def act_as_operator(db: Session, user: UserDB) -> bool:
    """For a request that changes something: from here on the clusters where the user is only a viewer are like ones that don't
    exist. Returns whether that left any out."""
    sees = allowed_clusters(user, "viewer")
    user.acts_as = "operator"
    limit_session(db, user)
    return allowed_clusters(user) != sees


@event.listens_for(Session, "do_orm_execute")
def _leave_out_other_clusters(state: ORMExecuteState) -> None:
    allowed = state.session.info.get(_SESSION_KEY)
    if allowed is None or state.is_column_load:  # a column load completes a row that was found already
        return
    for mapper in Base.registry.mappers:
        column = cluster_column(mapper.class_)
        if column is not None:
            only = column.in_(sorted(allowed)) if allowed else false()
            state.statement = state.statement.options(with_loader_criteria(mapper.class_, only, include_aliases=True))


def event_for(allowed: Optional[frozenset[str]], event_data: dict[str, Any]) -> Optional[dict[str, Any]]:
    """What a live update tells somebody who may see only `allowed`, or None when it isn't about their clusters. One that names
    no cluster isn't sent to them. Of one about several, they learn only that something changed."""
    if allowed is None or event_data.get("cluster_id") in (*allowed, ALL_CLUSTERS_EVENT):
        return event_data
    if allowed.intersection(event_data.get("cluster_ids") or ()):
        return {k: event_data.get(k) for k in ("event", "org_id", "timestamp")}
    return None
