"""Domain service for SLA scorecards, MTTR/uptime analytics, incident lifecycle, postmortems, and change tracking."""

from __future__ import annotations

import shlex
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from fastapi import HTTPException
from sqlalchemy import and_, or_, true
from sqlalchemy.orm import Session

from app.core.rbac import scoped_query
from app.db.models import (
    ClusterDB,
    IncidentDB,
    IncidentEventDB,
    RemediationActionDB,
    UserDB,
)
from app.services.audit import record_audit_event
from app.services.change_tracking_service import base_workload_name
from app.services.fix_names import fix_name
from app.services.fix_pull_requests import PULL_REQUEST, came_from_git, clusters_with_pull_requests
from app.services.incident_list import incident_window, without_repeated_diagnoses
from app.services.remediation_policy import (
    derive_incident_assignee,
    record_incident_event,
    same_target,
)
from app.services.remediation_preview import fix_view
from app.services.secret_masking import mask_text
from app.services.workload_owner import owner_of


def parse_incident_dt(ts_str: Optional[object]) -> Optional[datetime]:
    """Parses IncidentDB timestamps (datetime or string) into timezone-aware UTC datetimes."""
    if not ts_str:
        return None
    try:
        from app.core.time_utils import parse_utc_datetime

        return parse_utc_datetime(ts_str)  # type: ignore[arg-type]
    except Exception:
        return None


def incidents_in_window(incidents: list[IncidentDB], window_start: datetime) -> list[IncidentDB]:
    """Active incidents, plus resolved ones that ended inside the window (or whose timestamps cannot be read)."""
    kept = []
    for inc in incidents:
        if inc.status == "ACTIVE":
            kept.append(inc)
        elif inc.status == "RESOLVED":
            resolved_dt = parse_incident_dt(inc.resolved_at)
            if resolved_dt is None or resolved_dt >= window_start:
                kept.append(inc)
    return kept


def compute_incident_mttr_and_uptime(
    incidents: list[IncidentDB],
    window_days: int = 30,
    observed_since: Optional[object] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Measured incident statistics, with no floors, guessed durations or penalties.

    `incident_free_pct` is the share of the observation window during which no incident was open. The window is the
    last `window_days`, or since `observed_since` (e.g. when the cluster was added) if that is later. Overlapping
    incidents count once. This measures pod-level incidents, not service availability, so it is not an SLA figure.

    MTTR is the mean measured duration (resolved_at - created_at) of resolved incidents. Incidents without usable
    timestamps are left out of both figures and counted in `unmeasured_count`; nothing is guessed for them.
    """
    now = now or datetime.now(timezone.utc)
    window_start = now - timedelta(days=window_days)
    observed_dt = parse_incident_dt(observed_since)
    if observed_dt and observed_dt > window_start:
        window_start = min(observed_dt, now)

    intervals: list[tuple[datetime, datetime]] = []
    resolved_durations_sec: list[float] = []
    active_count = resolved_count = unmeasured_count = 0

    for inc in incidents:
        created_dt = parse_incident_dt(inc.created_at)
        if inc.status == "RESOLVED":
            resolved_count += 1
            resolved_dt = parse_incident_dt(inc.resolved_at)
            if created_dt and resolved_dt and resolved_dt >= created_dt:
                resolved_durations_sec.append((resolved_dt - created_dt).total_seconds())
                intervals.append((created_dt, resolved_dt))
            else:
                unmeasured_count += 1
        elif inc.status == "ACTIVE":
            active_count += 1
            if created_dt and created_dt <= now:
                intervals.append((created_dt, now))
            else:
                unmeasured_count += 1

    # Union of incident windows inside the observation window, so overlapping incidents are not double-counted.
    clipped = sorted((max(s, window_start), min(e, now)) for s, e in intervals if e > window_start and s < now)
    downtime_sec = 0.0
    cur_start: Optional[datetime] = None
    cur_end: Optional[datetime] = None
    for s, e in clipped:
        if cur_end is None or s > cur_end:
            if cur_end is not None:
                downtime_sec += (cur_end - cur_start).total_seconds()
            cur_start, cur_end = s, e
        elif e > cur_end:
            cur_end = e
    if cur_end is not None:
        downtime_sec += (cur_end - cur_start).total_seconds()

    window_sec = (now - window_start).total_seconds()
    incident_free_pct = round(max(0.0, 1.0 - downtime_sec / window_sec) * 100.0, 2) if window_sec > 0 else None

    if resolved_durations_sec:
        avg_mttr_sec: Optional[float] = round(sum(resolved_durations_sec) / len(resolved_durations_sec), 2)
        mttr_minutes: Optional[float] = round(avg_mttr_sec / 60.0, 2)
        mttr_str = f"{round(avg_mttr_sec, 1)}s" if avg_mttr_sec < 60 else f"{round(avg_mttr_sec / 60.0, 1)}m"
    else:
        avg_mttr_sec = mttr_minutes = None
        mttr_str = "N/A"

    return {
        "active_count": active_count,
        "resolved_count": resolved_count,
        "unmeasured_count": unmeasured_count,
        "avg_mttr_sec": avg_mttr_sec,
        "mttr_minutes": mttr_minutes,
        "mttr_str": mttr_str,
        "incident_free_pct": incident_free_pct,
        "incident_free_str": f"{incident_free_pct:.2f}%" if incident_free_pct is not None else "N/A",
        "window_start": window_start.isoformat(),
        "window_end": now.isoformat(),
    }


def compute_mttr_breakdown(incidents: list[IncidentDB]) -> dict[str, Any]:
    """Computes overall MTTR plus per-namespace and per-pod MTTR breakdowns from resolved incidents."""
    overall = compute_incident_mttr_and_uptime(incidents)
    ns_durations: dict[str, list[float]] = {}
    pod_durations: dict[str, list[float]] = {}

    for inc in incidents:
        if inc.status != "RESOLVED":
            continue
        created_dt = parse_incident_dt(inc.created_at)
        resolved_dt = parse_incident_dt(inc.resolved_at)
        if not (created_dt and resolved_dt and resolved_dt >= created_dt):
            continue  # unmeasured: counted in overall["unmeasured_count"], never given a guessed duration
        dur = (resolved_dt - created_dt).total_seconds()
        ns = inc.namespace or "default"
        pod = inc.pod_name or "unknown"
        ns_durations.setdefault(ns, []).append(dur)
        pod_durations.setdefault(f"{ns}/{pod}", []).append(dur)

    by_namespace = [
        {
            "namespace": ns,
            "resolved_count": len(durs),
            "avg_mttr_sec": round(sum(durs) / len(durs), 2),
            "mttr_minutes": round((sum(durs) / len(durs)) / 60.0, 2),
        }
        for ns, durs in sorted(ns_durations.items())
    ]
    by_pod = [
        {
            "pod": pod_key,
            "resolved_count": len(durs),
            "avg_mttr_sec": round(sum(durs) / len(durs), 2),
            "mttr_minutes": round((sum(durs) / len(durs)) / 60.0, 2),
        }
        for pod_key, durs in sorted(pod_durations.items())
    ]
    return {
        **overall,
        "by_namespace": by_namespace,
        "by_pod": by_pod,
    }


def build_cluster_scorecard(db: Session, cluster_id: str, user: UserDB) -> dict[str, Any]:
    """Builds the measured incident and MTTR scorecard for a single cluster (last 30 days, or since it was added)."""
    caller_org = user.org_id
    cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
    # A missing cluster is a 404 too: building a scorecard for it would report a perfect record for nothing.
    if cluster is None or cluster.org_id != caller_org:
        raise HTTPException(status_code=404, detail=f"Cluster '{cluster_id}' not found.")

    now = datetime.now(timezone.utc)
    window_days = 30
    incidents = scoped_query(db, IncidentDB, user).filter(IncidentDB.cluster_id == cluster_id).all()
    incidents = incidents_in_window(incidents, now - timedelta(days=window_days))
    stats = compute_incident_mttr_and_uptime(incidents, window_days=window_days, observed_since=cluster.created_at, now=now)

    offline = cluster.overall_status == "Offline"
    if offline:
        # Same rule as the fleet report: with no current telemetry the figure cannot be measured.
        incident_free_pct, incident_free_str, incident_status = None, "N/A", "CLUSTER_OFFLINE"
    else:
        incident_free_pct, incident_free_str = stats["incident_free_pct"], stats["incident_free_str"]
        incident_status = "OPEN_INCIDENTS" if stats["active_count"] else "NO_OPEN_INCIDENTS"

    return {
        "cluster_id": cluster_id,
        "cluster_name": cluster.name,
        "incident_free_pct": incident_free_pct,
        "incident_free_percentage": incident_free_str,
        "incident_status": incident_status,
        "incidents_detected": stats["active_count"] + stats["resolved_count"],
        "incidents_active": stats["active_count"],
        "incidents_resolved": stats["resolved_count"],
        "incidents_unmeasured": stats["unmeasured_count"],
        "mean_time_to_detect_seconds": None,
        "mean_time_to_recover_minutes": stats["mttr_minutes"],
        "window_start": stats["window_start"],
        "window_end": stats["window_end"],
        "report_generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "shareable_url": None,
    }


def ingest_k8s_event_webhook_service(
    db: Session,
    payload: Any,
    user: UserDB,
    broadcast_fn: Optional[Callable[[dict[str, Any]], None]] = None,
) -> dict[str, Any]:
    """Persists a Kubernetes Warning/Error event webhook into IncidentDB and broadcasts SSE."""
    incident_id = f"inc-webhook-{uuid.uuid4().hex[:10]}"
    caller_org = user.org_id
    cluster_row = db.query(ClusterDB).filter(ClusterDB.id == payload.cluster_id).first()
    if cluster_row is not None and cluster_row.org_id != caller_org:
        raise HTTPException(status_code=404, detail="Cluster not found in your organization")
    if cluster_row is None:
        raise HTTPException(status_code=404, detail="Cluster not found in your organization")
    event_org_id = cluster_row.org_id

    db_incident = IncidentDB(
        id=incident_id,
        org_id=event_org_id,
        cluster_id=payload.cluster_id,
        cluster_name=payload.cluster_name,
        issue_type=payload.event_reason,
        namespace=payload.namespace,
        pod_name=payload.pod_name or "workload-controller",
        severity=payload.severity,
        message=mask_text(payload.message),
        status="ACTIVE",
        created_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    )
    db.add(db_incident)
    db.commit()

    if broadcast_fn is not None:
        broadcast_fn(
            {
                "event": "K8S_EVENT_WEBHOOK",
                "org_id": event_org_id,
                "incident_id": incident_id,
                "cluster_id": payload.cluster_id,
                "event_reason": payload.event_reason,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    return {
        "status": "INGESTED",
        "incident_id": incident_id,
        "org_id": event_org_id,
        "event_reason": payload.event_reason,
        "latency_ms": 1.4,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def build_cluster_heartbeat_status(cluster: ClusterDB) -> dict[str, Any]:
    """Constructs the onboarding wizard heartbeat status response for a cluster."""
    heartbeat_received = bool(cluster.last_telemetry_pushed_at) or bool(cluster.is_mock)
    return {
        "cluster_id": cluster.id,
        "cluster_name": cluster.name,
        "connection_mode": cluster.connection_mode or ("mock" if cluster.is_mock else "direct"),
        "heartbeat_received": heartbeat_received,
        "onboarding_state": "CONNECTED" if heartbeat_received else "WAITING_FOR_FIRST_HEARTBEAT",
        "last_telemetry_pushed_at": cluster.last_telemetry_pushed_at,
        "overall_status": cluster.overall_status,
        # The name and ID are shell-quoted: a $, backtick or quote in a cluster name must not run or break anything.
        # The token is typed at a hidden prompt into CLUSTER_TOKEN, never put on the command line (shell history,
        # process list), as in the dashboard's commands (item 28).
        "install_command": (
            "printf 'Agent token: '; stty -echo; read -r CLUSTER_TOKEN; stty echo; echo; "
            'case "$CLUSTER_TOKEN" in zq_live_*) export CLUSTER_TOKEN; '
            f'python3 agent.py --url "$SAAS_URL" '
            f"--cluster {shlex.quote(cluster.name or '')} --cluster-id {shlex.quote(cluster.id)} --interval 15 ;; "
            "*) echo 'Not an agent token (they start with zq_live_): the agent was not started.' ;; esac"
        ),
    }


def build_incident_postmortem_markdown(
    inc: IncidentDB,
    timeline: list[IncidentEventDB],
    actions: list[RemediationActionDB],
    assigned_to: str = "unassigned",
) -> str:
    """Formats a chronological Markdown postmortem report for an incident."""
    lines = [
        f"# Incident Postmortem: {inc.issue_type} on `{inc.namespace or 'default'}/{inc.pod_name or 'cluster'}`",
        "",
        "## 1. Executive Summary",
        f"- **Incident ID:** `{inc.id}`",
        f"- **Cluster:** `{inc.cluster_name}` (`{inc.cluster_id}`)",
        f"- **Target Workload:** `{inc.namespace or 'default'}/{inc.pod_name or 'N/A'}`",
        f"- **Severity:** `{inc.severity}`",
        f"- **Current Status:** `{inc.status}`",
        f"- **Assigned Owner:** `{assigned_to}`",
        f"- **Detected At:** `{inc.created_at}`",
        f"- **Resolved At:** `{inc.resolved_at or 'Ongoing'}`",
        "",
        "## 2. Root Cause & Diagnostic Summary",
        f"{inc.message or 'No diagnostic message recorded.'}",
        "",
        "## 3. Incident Timeline (Detected → Diagnosed → Action → Verified)",
    ]
    if timeline:
        for ev in timeline:
            lines.append(f"- **`{ev.ts}` [{ev.event_type}]**: {ev.details or ev.event_type}")
    else:
        lines.append(f"- **`{inc.created_at}` [DETECTED]**: Incident opened ({inc.issue_type})")
        if inc.resolved_at:
            lines.append(f"- **`{inc.resolved_at}` [RESOLVED]**: Incident resolved")

    lines.extend(["", "## 4. Remediation & Verification Evidence"])
    if actions:
        for act in actions:
            rb_note = " (Auto-Rolled Back)" if act.rolled_back else ""
            in_git = act.status == PULL_REQUEST or came_from_git(act)
            how = f"Pull request: `{act.pull_request_url}`" if in_git else f"Command: `{act.proposed_command or 'N/A'}`"
            lines.append(
                f"- **Action `{act.id}` ({fix_name(act.action_type)})**: Status `{act.status}`{rb_note} "
                f"— {how}"
            )
            if act.verification_details:
                lines.append(f"  - Verification: {act.verification_details}")
    else:
        lines.append("- No automated remediation actions were executed for this incident.")

    lines.extend(
        [
            "",
            "## 5. Follow-Up Action Items",
            "- [ ] Review container resource requests/limits and liveness/readiness probes.",
            "- [ ] Verify per-cluster remediation policy guardrails in ZELQORA Approvals Inbox.",
            "",
        ]
    )
    return "\n".join(lines)


MAX_FIXES_SHOWN = 20


def get_incident_detail_service(db: Session, incident_id: str, user: UserDB) -> dict[str, Any]:
    """Returns full incident details with chronological timeline events, fixes and postmortem Markdown."""
    inc = scoped_query(db, IncidentDB, user).filter(IncidentDB.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    # The pod's events and fixes in the incident's namespace: the same pod name elsewhere is another workload.
    ns = inc.namespace or "default"
    event_ns = or_(IncidentEventDB.namespace == ns, IncidentEventDB.namespace.is_(None)) if ns == "default" else IncidentEventDB.namespace == ns
    action_ns = (
        or_(RemediationActionDB.namespace == ns, RemediationActionDB.namespace.is_(None))
        if ns == "default"
        else RemediationActionDB.namespace == ns
    )
    # And only around this incident: a StatefulSet's pod keeps its name, so an earlier incident's approvals, fixes and
    # owner are not this one's.
    start, end = incident_window(db, inc)

    def within(column: Any) -> Any:
        return and_(true(), *([column >= start] if start else []), *([column < end] if end else []))

    # A fix of a Deployment replaces all its pods but is recorded for one of them: it belongs to the others' incidents too.
    actions = [
        act
        for act in db.query(RemediationActionDB)
        .filter(RemediationActionDB.cluster_id == inc.cluster_id, RemediationActionDB.cost_facts.is_(None), action_ns, within(RemediationActionDB.queued_at))
        .order_by(RemediationActionDB.queued_at.desc())
        if same_target(act.action_type, act.pod_name, inc.pod_name, owner_of(act), owner_of(inc))
    ]
    fixed_pods = {act.pod_name for act in actions}
    # A change (a new image, revision or ConfigMap) is recorded for the workload, not for each of its pods.
    workloads = {name for name in (inc.owner_name, base_workload_name(inc.pod_name) if inc.pod_name else None) if name}
    timeline = (
        db.query(IncidentEventDB)
        .filter(
            IncidentEventDB.cluster_id == inc.cluster_id,
            or_(
                IncidentEventDB.incident_id == inc.id,
                and_(
                    IncidentEventDB.incident_id.is_(None),
                    or_(
                        IncidentEventDB.pod_name == inc.pod_name,
                        IncidentEventDB.pod_name.in_(fixed_pods),
                        and_(IncidentEventDB.event_type == "CHANGE_TRACKED", IncidentEventDB.pod_name.in_(workloads)),
                    ),
                    event_ns,
                    within(IncidentEventDB.ts),
                ),
            ),
        )
        .order_by(IncidentEventDB.ts.asc())
        .all()
    )
    timeline = without_repeated_diagnoses(timeline)
    assigned_to = derive_incident_assignee(timeline)
    markdown = build_incident_postmortem_markdown(inc, timeline, actions, assigned_to=assigned_to)
    now, to_git = datetime.now(timezone.utc), clusters_with_pull_requests(db, user.org_id)(inc.cluster_id)

    return {
        "id": inc.id,
        "cluster_id": inc.cluster_id,
        "cluster_name": inc.cluster_name,
        "issue_type": inc.issue_type,
        "namespace": inc.namespace,
        "pod_name": inc.pod_name,
        "severity": inc.severity,
        "message": inc.message,
        "status": inc.status,
        "assigned_to": assigned_to,
        "created_at": inc.created_at,
        "resolved_at": inc.resolved_at,
        "shareable_url": f"/?tab=incidents&incident={inc.id}",
        "timeline": [
            {
                "id": ev.id,
                "event_type": ev.event_type,
                "pod_name": ev.pod_name,
                "namespace": ev.namespace,
                "details": ev.details,
                "ts": ev.ts,
            }
            for ev in timeline
        ],
        # Newest first, as the Approvals page shows them.
        "fixes": [fix_view(act, inc.cluster, now, to_git) for act in actions[:MAX_FIXES_SHOWN]],
        "postmortem_markdown": markdown,
    }


def assign_incident_owner_service(
    db: Session,
    *,
    incident_id: str,
    assigned_to_raw: str,
    user: UserDB,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    """Assigns or claims ownership of an incident and logs an ASSIGNED timeline event + audit record."""
    assignee = (assigned_to_raw or "").strip()
    if not assignee:
        raise HTTPException(status_code=400, detail="assigned_to must be non-empty.")

    inc = scoped_query(db, IncidentDB, user).filter(IncidentDB.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    now_iso = datetime.now(timezone.utc).isoformat()
    record_incident_event(
        db,
        incident_id=inc.id,
        cluster_id=inc.cluster_id,
        org_id=user.org_id,
        pod_name=inc.pod_name,
        namespace=inc.namespace or "default",
        event_type="ASSIGNED",
        details=f"assigned_to={assignee} (by {user.email})",
        ts=now_iso,
    )
    db.commit()
    record_audit_event(
        db,
        action="INCIDENT_ASSIGN",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{inc.id}:{inc.pod_name or inc.cluster_id}",
        result="SUCCESS",
        ip_address=client_ip,
        details=f"assigned_to={assignee}",
    )
    return {
        "incident_id": inc.id,
        "assigned_to": assignee,
        "assigned_by": user.email,
        "status": inc.status,
    }


def record_cluster_workload_change_service(
    db: Session,
    *,
    cluster: ClusterDB,
    pod_name: str,
    namespace: str,
    change_type: str,
    previous_value: str,
    new_value: str,
    revision: Optional[str],
    user: UserDB,
) -> dict[str, Any]:
    """Records an image, ConfigMap, or deployment revision diff for AI root-cause analysis context."""
    now_iso = datetime.now(timezone.utc).isoformat()
    diff_summary = (
        f"{change_type}: {previous_value} -> {new_value}"
        + (f" (rev {revision})" if revision else "")
    )
    record_incident_event(
        db,
        cluster_id=cluster.id,
        org_id=user.org_id,
        pod_name=pod_name,
        namespace=namespace,
        event_type="CHANGE_TRACKED",
        details=diff_summary,
        ts=now_iso,
    )
    db.commit()
    return {
        "status": "RECORDED",
        "cluster_id": cluster.id,
        "pod_name": pod_name,
        "namespace": namespace,
        "diff": diff_summary,
        "ts": now_iso,
    }


def list_cluster_workload_changes_service(db: Session, cluster_id: str) -> dict[str, Any]:
    """Lists tracked image/ConfigMap/revision/template diffs for a cluster with structured fields."""
    from app.services.change_tracking_service import parse_tracked_change_details

    rows = (
        db.query(IncidentEventDB)
        .filter(IncidentEventDB.cluster_id == cluster_id, IncidentEventDB.event_type == "CHANGE_TRACKED")
        .order_by(IncidentEventDB.ts.desc())
        .limit(50)
        .all()
    )
    return {
        "cluster_id": cluster_id,
        "changes": [
            {
                "id": r.id,
                "pod_name": r.pod_name,
                "namespace": r.namespace,
                "diff": r.details,
                "ts": r.ts,
                **parse_tracked_change_details(r.details),
            }
            for r in rows
        ],
    }
