"""The incident list behind the Incidents page (issue #163, item 3): filtering and paging in the database, the counts
and choices the page's filters show, and which events and fixes belong to one incident."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from fastapi import Query
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.core.rbac import scoped_query
from app.core.time_utils import parse_utc_datetime
from app.db.models import IncidentDB, IncidentEventDB, UserDB
from app.services.incidents import namespace_of
from app.services.remediation_policy import parse_assigned_to_detail

UNASSIGNED = "unassigned"
# How long before an incident opened (a deployment that caused it), and after it was resolved (a fix that didn't
# hold), an event of its pod still belongs to its story.
AROUND_INCIDENT = timedelta(hours=1)


@dataclass(frozen=True)
class IncidentFilters:
    status: Optional[str] = None
    since_hours: Optional[int] = None
    cluster_id: Optional[str] = None
    namespace: Optional[str] = None
    severity: Optional[str] = None
    owner: Optional[str] = None
    q: Optional[str] = None
    q_types: tuple[str, ...] = ()


def incident_filters(
    status: Optional[Literal["ACTIVE", "RESOLVED"]] = Query(None),
    since_hours: Optional[int] = Query(None, ge=1, le=24 * 366, description="Open at some point in the last N hours."),
    cluster_id: Optional[str] = Query(None, max_length=200),
    namespace: Optional[str] = Query(None, max_length=253),
    severity: Optional[Literal["CRITICAL", "WARNING"]] = Query(None),
    owner: Optional[str] = Query(None, max_length=320, description='An owner, "me", or "unassigned".'),
    q: Optional[str] = Query(None, max_length=200, description="Text in the pod, namespace, cluster, error or message."),
    q_types: list[str] = Query([], max_length=40, description="Error types that `q` names in other words: they match it too."),
) -> IncidentFilters:
    """The filters of GET /incidents and GET /incidents/summary, as a FastAPI dependency."""
    return IncidentFilters(status, since_hours, cluster_id, namespace, severity, owner, q, tuple(q_types))


def _latest_assignment() -> Any:
    """The details of the incident's newest ASSIGNED event ("assigned_to=<owner> (by <who>)"), as a SQL expression.
    An incident's owner is not a column: it is the last assignment in its history."""
    return (
        select(IncidentEventDB.details)
        .where(IncidentEventDB.incident_id == IncidentDB.id, IncidentEventDB.event_type == "ASSIGNED")
        .order_by(IncidentEventDB.ts.desc())
        .limit(1)
        .correlate(IncidentDB)
        .scalar_subquery()
    )


def _filtered(db: Session, user: UserDB, f: IncidentFilters) -> Any:
    query = scoped_query(db, IncidentDB, user)
    if f.status:
        query = query.filter(IncidentDB.status == f.status)
    if f.since_hours:
        since = datetime.now(timezone.utc) - timedelta(hours=f.since_hours)
        ended = func.coalesce(IncidentDB.resolved_at, IncidentDB.created_at)
        query = query.filter(or_(IncidentDB.status == "ACTIVE", ended >= since))
    if f.cluster_id:
        query = query.filter(IncidentDB.cluster_id == f.cluster_id)
    if f.namespace:
        # An incident recorded without a namespace counts as "default" (app.services.incidents).
        query = query.filter(func.coalesce(IncidentDB.namespace, "default") == f.namespace)
    if f.severity:
        query = query.filter(IncidentDB.severity == f.severity)
    if f.owner:
        latest = _latest_assignment()
        owner = user.email if f.owner == "me" else f.owner
        assigned_to = latest.startswith(f"assigned_to={owner} (by ", autoescape=True)
        query = query.filter(or_(latest.is_(None), assigned_to) if owner == UNASSIGNED else assigned_to)
    text = (f.q or "").strip().lower()
    if text:
        searched = (IncidentDB.pod_name, IncidentDB.namespace, IncidentDB.cluster_name, IncidentDB.issue_type, IncidentDB.message)
        query = query.filter(or_(*(func.lower(column).contains(text, autoescape=True) for column in searched), IncidentDB.issue_type.in_(f.q_types)))
    return query


def list_org_incidents(
    db: Session, user: UserDB, filters: IncidentFilters = IncidentFilters(), limit: int = 50, offset: int = 0, critical_first: bool = False
) -> list[dict[str, Any]]:
    """One page of the organization's incidents, newest first, each with its owner."""
    severity = [case((IncidentDB.severity == "CRITICAL", 0), else_=1)] if critical_first else []
    rows = (
        _filtered(db, user, filters)
        .add_columns(_latest_assignment())
        .order_by(*severity, IncidentDB.created_at.desc(), IncidentDB.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [
        {
            "id": inc.id,
            "cluster_id": inc.cluster_id,
            "cluster_name": inc.cluster_name,
            "issue_type": inc.issue_type,
            "namespace": inc.namespace,
            "pod_name": inc.pod_name,
            "severity": inc.severity,
            "message": inc.message,
            "status": inc.status,
            "assigned_to": parse_assigned_to_detail(assignment) or UNASSIGNED,
            "created_at": inc.created_at,
            "resolved_at": inc.resolved_at,
        }
        for inc, assignment in rows
    ]


def count_org_incidents(db: Session, user: UserDB, filters: IncidentFilters = IncidentFilters()) -> int:
    return _filtered(db, user, filters).count()


def summarize_org_incidents(db: Session, user: UserDB, filters: IncidentFilters = IncidentFilters()) -> dict[str, Any]:
    """How many open and resolved incidents the other filters leave, and what the organization's incidents can be
    filtered by."""
    counts = dict(
        _filtered(db, user, replace(filters, status=None))
        .with_entities(IncidentDB.status, func.count(IncidentDB.id))
        .group_by(IncidentDB.status)
        .all()
    )
    namespaces = scoped_query(db, IncidentDB, user).with_entities(func.coalesce(IncidentDB.namespace, "default")).distinct().all()
    clusters = scoped_query(db, IncidentDB, user).with_entities(IncidentDB.cluster_id, func.max(IncidentDB.cluster_name))
    assignments = (
        scoped_query(db, IncidentEventDB, user)
        .filter(IncidentEventDB.event_type == "ASSIGNED")
        .with_entities(IncidentEventDB.details)
        .distinct()
        .all()
    )
    owners = {parse_assigned_to_detail(details) for (details,) in assignments} - {None, UNASSIGNED}
    return {
        "open": counts.get("ACTIVE", 0),
        "resolved": counts.get("RESOLVED", 0),
        "namespaces": sorted(name for (name,) in namespaces),
        "clusters": sorted(
            ({"id": cid, "name": name} for cid, name in clusters.group_by(IncidentDB.cluster_id).all()),
            key=lambda c: (str(c["name"]).lower(), c["id"]),
        ),
        "owners": sorted(owners, key=str.lower),
    }


def last_diagnosis(db: Session, incident_id: str) -> Optional[str]:
    """The details of the incident's newest DIAGNOSED event, or None."""
    return db.scalar(
        select(IncidentEventDB.details)
        .where(IncidentEventDB.incident_id == incident_id, IncidentEventDB.event_type == "DIAGNOSED")
        .order_by(IncidentEventDB.ts.desc())
        .limit(1)
    )


def without_repeated_diagnoses(timeline: list[IncidentEventDB]) -> list[IncidentEventDB]:
    """The timeline with each diagnosis once, until it changes. Earlier versions recorded one with every agent report."""
    kept, last = [], None
    for event in timeline:
        if event.event_type == "DIAGNOSED":
            if event.details == last:
                continue
            last = event.details
        kept.append(event)
    return kept


Window = tuple[Optional[datetime], Optional[datetime]]


def incident_window(db: Session, inc: IncidentDB) -> Window:
    """The time in which an event or fix of this incident's pod belongs to it. (None: no limit on that side.)

    Fixes and workload changes are recorded for a pod, not for an incident, and a StatefulSet's pod keeps its name:
    without this, its next incident would show the approvals and fixes of the last one as its own.
    """
    return incident_windows(db, [inc])[inc.id]


def incident_windows(db: Session, incidents: list[IncidentDB]) -> dict[str, Window]:
    """The `incident_window` of each, with one query."""
    names = {inc.pod_name for inc in incidents}
    of_pod: dict[tuple[str, str, Optional[str]], list[tuple[datetime, Optional[datetime]]]] = {}
    rows = db.query(
        IncidentDB.cluster_id, IncidentDB.namespace, IncidentDB.pod_name, IncidentDB.created_at, IncidentDB.resolved_at
    ).filter(
        IncidentDB.cluster_id.in_({inc.cluster_id for inc in incidents}),
        or_(IncidentDB.pod_name.in_(names - {None}), *([IncidentDB.pod_name.is_(None)] if None in names else [])),
    )
    for cluster_id, namespace, pod_name, created_at, resolved_at in rows:
        if created := parse_utc_datetime(created_at):
            of_pod.setdefault((cluster_id, namespace_of(namespace), pod_name), []).append((created, parse_utc_datetime(resolved_at)))
    return {inc.id: _window(inc, of_pod.get((inc.cluster_id, namespace_of(inc.namespace), inc.pod_name), [])) for inc in incidents}


def _window(inc: IncidentDB, same: list[tuple[datetime, Optional[datetime]]]) -> Window:
    """`same`: when each incident of its pod opened and was resolved, itself included."""
    opened, resolved = parse_utc_datetime(inc.created_at), parse_utc_datetime(inc.resolved_at)
    if opened is None:
        return None, None
    previous = max((times for times in same if times[0] < opened), key=lambda times: times[0], default=None)
    following = min((created for created, _ in same if created > opened), default=None)

    start = opened - AROUND_INCIDENT
    if previous is not None:
        start = min(max(start, previous[1] or previous[0]), opened)
    ends = [resolved + AROUND_INCIDENT] if resolved else []
    if following is not None:
        ends.append(following)
    return start, min(ends) if ends else None
