"""What the public API answers (app.api.public_routes), made from what the website shows. The names and values here are a promise to
customers' scripts (app.models.public_api), so they are written out instead of passing on what is stored."""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Callable, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session, selectinload

from app.core.cluster_access import allowed_clusters
from app.core.rbac import get_scoped_cluster, scoped_query
from app.core.time_utils import format_utc_iso, utc_now
from app.db.models import ApiKeyDB, ClusterDB, IncidentDB, RemediationActionDB, UserDB
from app.models.public_api import (
    ApiKeyInfo,
    Cluster,
    ClusterDetail,
    ClusterPage,
    Costs,
    Fix,
    FixPage,
    Incident,
    IncidentDetail,
    IncidentPage,
    NotMeasured,
    Problem,
    Waste,
)
from app.models.schemas import ClusterOverview
from app.services.cluster_overview import CRITICAL_STATUSES, SILENT_AGENT_POD, SUMMARY_LISTS
from app.services.fix_names import fix_name
from app.services.incident_list import IncidentFilters, count_org_incidents, last_diagnosis, list_org_incidents
from app.services.scorecard_service import fixes_of_incident

OverviewOf = Callable[..., ClusterOverview]  # app.api.cluster_routes.stored_overview

CLUSTER_STATUSES = {"Healthy": "healthy", "Warning": "warning", "Critical": "critical", "Offline": "offline", "Unreachable": "unreachable"}
FIX_STATUSES = {
    "PENDING_APPROVAL": "waiting_for_approval", "PENDING": "approved", "DISPATCHED": "sent_to_agent", "PULL_REQUEST": "pull_request",
    "COMPLETED": "worked", "FAILED": "failed", "REGRESSED": "came_back", "UNVERIFIED": "unknown", "REJECTED": "rejected",
    "EXPIRED": "expired", "SIMULATED": "simulated",
}
_UNITS = {"cpu": "cores", "memory": "MiB", "storage": "GiB"}
_CAUSE = re.compile(r"root_cause=(.*?)(?:, looked up: .*)?$", re.DOTALL)


def key_info(key: ApiKeyDB, user: UserDB) -> ApiKeyInfo:
    allowed = allowed_clusters(user)
    return ApiKeyInfo(name=key.name, ends_at=format_utc_iso(key.expires_at), all_clusters=allowed is None, cluster_ids=sorted(allowed or ()))


# ------------------------------------------------------------------------------------------------------------- clusters


def _cluster(c: ClusterDB, overview: ClusterOverview) -> dict[str, Any]:
    reported = format_utc_iso(c.last_telemetry_pushed_at)
    known = bool(c.is_mock or reported)
    silent = bool(overview.issues) and _is_silent(overview.issues[0])
    status = CLUSTER_STATUSES.get(overview.overall_status, "no_report")
    if not known and status != "unreachable":
        status = "no_report"  # a new cluster is stored as healthy
    return {
        "id": c.id,
        "name": c.name,
        "provider": c.provider,
        "demo": bool(c.is_mock),
        "status": status,
        "last_report_at": None if c.is_mock else reported,
        "nodes": overview.total_nodes if known else None,
        "nodes_ready": overview.ready_nodes if known else None,
        "pods": overview.total_pods if known else None,
        # A silent agent counts as a problem on the website. Here the status says it.
        "problem_count": (c.problematic_pods_count if silent else overview.problematic_pods_count) if known else None,
        "agent_version": overview.agent_version,
    }


def _is_silent(issue: Any) -> bool:
    return (issue.namespace, issue.pod_name) == SILENT_AGENT_POD


def clusters(db: Session, user: UserDB, overview_of: OverviewOf, *, limit: int, offset: int) -> ClusterPage:
    query = scoped_query(db, ClusterDB, user)
    rows = query.options(selectinload(ClusterDB.token)).order_by(ClusterDB.created_at, ClusterDB.id).offset(offset).limit(limit).all()
    return ClusterPage(total=query.count(), items=[Cluster(**_cluster(c, overview_of(c, SUMMARY_LISTS))) for c in rows])


def cluster(db: Session, user: UserDB, overview_of: OverviewOf, cluster_id: str) -> ClusterDetail:
    c = get_scoped_cluster(db, cluster_id, user)
    overview = overview_of(c, SUMMARY_LISTS)
    return ClusterDetail(**_cluster(c, overview), problems=[
        Problem(
            type=i.status, critical=i.status in CRITICAL_STATUSES, namespace=i.namespace, name=i.pod_name, reason=i.last_reason,
            message=i.message, restarts=i.restart_count,
        )
        for i in overview.issues if not _is_silent(i)
    ])


# ------------------------------------------------------------------------------------------------------ incidents, fixes


def _incident(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "cluster_id": row["cluster_id"],
        "cluster_name": row["cluster_name"],
        "type": row["issue_type"],
        "severity": "critical" if row["severity"] == "CRITICAL" else "warning",
        "status": "open" if row["status"] == "ACTIVE" else "resolved",
        "namespace": row["namespace"],
        "name": row["pod_name"],
        "message": row["message"],
        "opened_at": format_utc_iso(row["created_at"]),
        "resolved_at": format_utc_iso(row["resolved_at"]),
    }


def incidents(db: Session, user: UserDB, filters: IncidentFilters, *, limit: int, offset: int) -> IncidentPage:
    rows = list_org_incidents(db, user, filters, limit=limit, offset=offset)
    return IncidentPage(total=count_org_incidents(db, user, filters), items=[Incident(**_incident(r)) for r in rows])


def incident(db: Session, user: UserDB, incident_id: str) -> IncidentDetail:
    inc = scoped_query(db, IncidentDB, user).filter(IncidentDB.id == incident_id).first()
    if inc is None:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
    row = {column.name: getattr(inc, column.name) for column in IncidentDB.__table__.columns}
    cause = _CAUSE.search(last_diagnosis(db, inc.id) or "")
    text = cause.group(1).strip() if cause else ""
    return IncidentDetail(**_incident(row), likely_cause=text if text not in ("", "None") else None, fixes=[_fix(a) for a in fixes_of_incident(db, inc)])


def _fix(a: RemediationActionDB) -> Fix:
    return Fix(
        id=a.id, cluster_id=a.cluster_id, action=f"Runbook: {a.runbook_name}" if a.runbook_name else fix_name(a.action_type),
        namespace=a.namespace or "default", name=a.pod_name, status=FIX_STATUSES.get(a.status, "unknown"), undone=bool(a.rolled_back),
        reason=a.reason, result=a.verification_details, proposed_at=format_utc_iso(a.queued_at), approved_at=format_utc_iso(a.approved_at),
        ended_at=format_utc_iso(a.completed_at),
    )


def fixes(
    db: Session, user: UserDB, *, cluster_id: Optional[str], status: Optional[str], since_hours: Optional[int], limit: int, offset: int
) -> FixPage:
    query = scoped_query(db, RemediationActionDB, user)
    if cluster_id:
        query = query.filter(RemediationActionDB.cluster_id == cluster_id)
    if status:
        query = query.filter(RemediationActionDB.status.in_([stored for stored, said in FIX_STATUSES.items() if said == status]))
    if since_hours:
        query = query.filter(RemediationActionDB.queued_at >= utc_now() - timedelta(hours=since_hours))
    rows = query.order_by(RemediationActionDB.queued_at.desc(), RemediationActionDB.id.desc()).offset(offset).limit(limit).all()
    return FixPage(total=query.count(), items=[_fix(a) for a in rows])


# ---------------------------------------------------------------------------------------------------------------- costs


def costs(report: dict[str, Any]) -> Costs:
    """`report` is the Costs page's (app.services.cloud_pricing_service)."""
    return Costs(
        estimate=True,
        monthly_waste_usd=report["total_monthly_waste_usd"],
        namespaces_measured=report["measured_namespaces"],
        items=[
            Waste(
                cluster_id=leak["cluster_id"], cluster_name=leak["cluster_name"], namespace=leak["namespace"], type=leak["kind"],
                name=leak["resource_name"] if leak["kind"] == "storage" else None, unit=_UNITS[leak["kind"]], requested=leak["requested"],
                used=leak["used"], monthly_usd=leak["monthly_waste_usd"],
            )
            for leak in sorted(report["leaks"], key=lambda leak: (-leak["monthly_waste_usd"], leak["cluster_id"], leak["id"]))
        ],
        not_measured=[NotMeasured(**n) for n in report["unmeasured_namespaces"]],
    )
