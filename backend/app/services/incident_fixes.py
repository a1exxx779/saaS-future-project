"""What ZELQORA does about each incident of a list (issue #243, item 3): the newest fix of its pod, and the one it would
suggest now. The same rules as for an open incident (app.services.incident_story), for a whole page with few queries."""

from __future__ import annotations

from typing import Any, Callable, Optional

from sqlalchemy.orm import Session, load_only, selectinload

from app.core.rbac import scoped_query
from app.core.time_utils import parse_utc_datetime
from app.db.models import ClusterDB, IncidentDB, RemediationActionDB, UserDB
from app.services.cluster_overview import SUMMARY_LISTS
from app.services.incident_list import Window, incident_windows
from app.services.incident_story import NO_DATA_NOW, ON_ITS_WAY, planned_issue
from app.services.incidents import namespace_of
from app.services.remediation_policy import same_target
from app.services.workload_owner import owner_of

_OF_A_FIX = tuple(
    getattr(RemediationActionDB, name)
    for name in ("cluster_id", "namespace", "pod_name", "owner_kind", "owner_name", "action_type", "runbook_name", "status", "queued_at", "completed_at")
)


def attach_fixes(db: Session, user: UserDB, rows: list[dict[str, Any]], overview_of: Callable[..., Any]) -> list[dict[str, Any]]:
    """Gives each row of `list_org_incidents` its `latest_fix` and, while it is open, its `planned_fix`; None without one.
    `overview_of` is `cluster_routes.stored_overview`."""
    incidents = scoped_query(db, IncidentDB, user).filter(IncidentDB.id.in_([row["id"] for row in rows])).all()
    latest = _latest_fixes(db, user, incidents)
    # A fix on its way is the answer; another isn't suggested next to it.
    asking = [i for i in incidents if i.status == "ACTIVE" and not (i.id in latest and latest[i.id].status in ON_ITS_WAY)]
    planned = _planned_fixes(db, user, asking, latest, overview_of)
    for row in rows:
        fix = latest.get(row["id"])
        row["latest_fix"] = {"action_type": fix.action_type, "runbook_name": fix.runbook_name, "status": fix.status} if fix else None
        row["planned_fix"] = planned.get(row["id"])
    return rows


def _latest_fixes(db: Session, user: UserDB, incidents: list[IncidentDB]) -> dict[str, RemediationActionDB]:
    windows = incident_windows(db, incidents)
    query = (
        scoped_query(db, RemediationActionDB, user)
        .options(load_only(*_OF_A_FIX))
        .filter(RemediationActionDB.cluster_id.in_({inc.cluster_id for inc in incidents}), RemediationActionDB.cost_facts.is_(None))
    )
    starts, ends = [start for start, _ in windows.values()], [end for _, end in windows.values()]
    if starts and None not in starts:
        query = query.filter(RemediationActionDB.queued_at >= min(starts))
    if ends and None not in ends:
        query = query.filter(RemediationActionDB.queued_at < max(ends))
    around: dict[tuple[str, str], list[RemediationActionDB]] = {}
    for act in query.order_by(RemediationActionDB.queued_at.desc()):
        around.setdefault((act.cluster_id, namespace_of(act.namespace)), []).append(act)

    def belongs(act: RemediationActionDB, inc: IncidentDB, window: Window) -> bool:
        queued, (start, end) = parse_utc_datetime(act.queued_at), window
        if queued is None or (start and queued < start) or (end and queued >= end):
            return False
        return same_target(act.action_type, act.pod_name, inc.pod_name, owner_of(act), owner_of(inc))

    found = {}
    for inc in incidents:
        acts = around.get((inc.cluster_id, namespace_of(inc.namespace)), [])
        if act := next((act for act in acts if belongs(act, inc, windows[inc.id])), None):
            found[inc.id] = act
    return found


def _planned_fixes(
    db: Session, user: UserDB, incidents: list[IncidentDB], latest: dict[str, RemediationActionDB], overview_of: Callable[..., Any]
) -> dict[str, dict[str, Any]]:
    """What the last reports of the incidents' clusters suggest. `action_type` is None when it is for a person to do, or
    while ZELQORA still measures (`measuring`). `out_of_date`: nothing arrives from the cluster now."""
    by_cluster: dict[str, list[IncidentDB]] = {}
    for inc in incidents:
        by_cluster.setdefault(inc.cluster_id, []).append(inc)
    planned = {}
    query = scoped_query(db, ClusterDB, user).options(selectinload(ClusterDB.token)).filter(ClusterDB.id.in_(by_cluster))
    for cluster in query.yield_per(50):
        overview, reported = overview_of(cluster, SUMMARY_LISTS), parse_utc_datetime(cluster.last_telemetry_pushed_at)
        for inc in by_cluster[cluster.id]:
            done = parse_utc_datetime(latest[inc.id].completed_at) if inc.id in latest else None
            if done and reported and done > reported:
                continue  # the report is from before that fix
            if plan := _plan_of(planned_issue(overview, inc.namespace, inc.pod_name)):
                planned[inc.id] = {**plan, "out_of_date": overview.overall_status in NO_DATA_NOW}
    return planned


def _plan_of(issue: Any) -> Optional[dict[str, Any]]:
    plan = issue.fix_plan if issue is not None else None
    return {"action_type": plan["action"] if plan["automatic"] else None, "measuring": bool(plan.get("measuring"))} if plan else None
