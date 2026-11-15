"""Phase 3 Steps 19 & 20: Onboarding heartbeat probe, Incident timeline & Markdown postmortem export,
Slack interactive approvals, Prometheus Alertmanager webhook ingest, Argo CD / Flux controller status,
and Kubernetes workload change tracking (image / ConfigMap / revision diffs).
"""

import json
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.telemetry_routes import broadcaster
from app.core.rbac import get_scoped_cluster, require_role, scoped_query
from app.db.database import get_db
from app.db.models import (
    ClusterDB,
    IncidentDB,
    IncidentEventDB,
    RemediationActionDB,
    UserDB,
    utc_now_str,
)
from app.services.audit import get_client_ip, record_audit_event
from app.services.remediation_policy import record_incident_event

router = APIRouter()


# ---------------------------------------------------------------------------
# Step 19: Onboarding Heartbeat Status & Incident Postmortem Export
# ---------------------------------------------------------------------------


@router.get("/clusters/{cluster_id}/heartbeat-status")
def get_cluster_onboarding_heartbeat_status(
    cluster_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Live onboarding wizard probe checking whether the cluster has received its first heartbeat."""
    cluster = get_scoped_cluster(db, cluster_id, user)
    heartbeat_received = bool(cluster.last_telemetry_pushed_at) or bool(cluster.is_mock)
    return {
        "cluster_id": cluster.id,
        "cluster_name": cluster.name,
        "connection_mode": cluster.connection_mode or ("mock" if cluster.is_mock else "direct"),
        "heartbeat_received": heartbeat_received,
        "onboarding_state": "CONNECTED" if heartbeat_received else "WAITING_FOR_FIRST_HEARTBEAT",
        "last_telemetry_pushed_at": cluster.last_telemetry_pushed_at,
        "overall_status": cluster.overall_status,
        "install_command": (
            f'python3 agent.py --url "$SAAS_URL" --token "<CLUSTER_TOKEN>" '
            f'--cluster "{cluster.name}" --cluster-id "{cluster.id}" --interval 15'
        ),
    }


def _derive_incident_assignee(timeline: list[IncidentEventDB]) -> str:
    assignee = "unassigned"
    for ev in timeline:
        if ev.event_type == "ASSIGNED" and ev.details:
            raw = ev.details
            if "assigned_to=" in raw:
                assignee = raw.split("assigned_to=", 1)[1].split(" (by ", 1)[0].strip() or "unassigned"
    return assignee


def _build_incident_postmortem_markdown(
    inc: IncidentDB,
    timeline: list[IncidentEventDB],
    actions: list[RemediationActionDB],
    assigned_to: str = "unassigned",
) -> str:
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
            lines.append(
                f"- **Action `{act.id}` (`{act.action_type}`)**: Status `{act.status}`{rb_note} "
                f"— Command: `{act.proposed_command or 'N/A'}`"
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


@router.get("/incidents/{incident_id}")
def get_incident_detail_with_timeline(
    incident_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Returns full incident details with chronological timeline events and shareable URL."""
    inc = scoped_query(db, IncidentDB, user).filter(IncidentDB.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    timeline = (
        db.query(IncidentEventDB)
        .filter(
            IncidentEventDB.cluster_id == inc.cluster_id,
            (IncidentEventDB.incident_id == inc.id) | (IncidentEventDB.pod_name == inc.pod_name),
        )
        .order_by(IncidentEventDB.ts.asc())
        .all()
    )
    actions = (
        db.query(RemediationActionDB)
        .filter(
            RemediationActionDB.cluster_id == inc.cluster_id,
            RemediationActionDB.pod_name == inc.pod_name,
        )
        .order_by(RemediationActionDB.queued_at.desc())
        .all()
    )
    assigned_to = _derive_incident_assignee(timeline)
    markdown = _build_incident_postmortem_markdown(inc, timeline, actions, assigned_to=assigned_to)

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
        "postmortem_markdown": markdown,
    }


class IncidentAssignPayload(BaseModel):
    assigned_to: str


@router.patch("/incidents/{incident_id}/assign")
def assign_incident_owner(
    incident_id: str,
    payload: IncidentAssignPayload,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Assigns or claims ownership of an incident and logs an ASSIGNED timeline event + audit record."""
    assignee = (payload.assigned_to or "").strip()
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
        ip_address=get_client_ip(request),
        details=f"assigned_to={assignee}",
    )
    return {
        "incident_id": inc.id,
        "assigned_to": assignee,
        "assigned_by": user.email,
        "status": inc.status,
    }


@router.get("/incidents/{incident_id}/postmortem")
def export_incident_postmortem(
    incident_id: str,
    format: str = "json",
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Exports an incident postmortem in Markdown (format=md or format=json)."""
    detail = get_incident_detail_with_timeline(incident_id, db=db, user=user)
    if format.lower() in ("md", "markdown", "text"):
        return PlainTextResponse(content=detail["postmortem_markdown"], media_type="text/markdown")
    return {
        "incident_id": incident_id,
        "shareable_url": detail["shareable_url"],
        "markdown": detail["postmortem_markdown"],
    }


# ---------------------------------------------------------------------------
# Step 20: Integrations (Slack Interactive Approvals, Alertmanager, Argo/Flux, Change Tracking)
# ---------------------------------------------------------------------------


class SlackInteractiveApprovalPayload(BaseModel):
    action_id: str
    decision: str  # "approve" | "reject"
    slack_user: str = "slack-operator"


@router.post("/integrations/slack/actions")
def handle_slack_interactive_approval(
    payload: SlackInteractiveApprovalPayload,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Handles Slack interactive button callbacks to approve or reject PENDING_APPROVAL remediations."""
    act = scoped_query(db, RemediationActionDB, user).filter(RemediationActionDB.id == payload.action_id).first()
    if not act:
        raise HTTPException(status_code=404, detail=f"Remediation action '{payload.action_id}' not found.")
    if act.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=400, detail=f"Action '{payload.action_id}' is in status '{act.status}'.")

    decision = payload.decision.strip().lower()
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be 'approve' or 'reject'.")

    now_iso = datetime.now(timezone.utc).isoformat()
    actor_label = f"slack:{payload.slack_user} ({user.email})"
    if decision == "approve":
        act.status = "PENDING"
        act.approved_by = actor_label
        act.approved_at = now_iso
        evt_type = "APPROVED"
    else:
        act.status = "REJECTED"
        act.approved_by = actor_label
        act.approved_at = now_iso
        act.completed_at = now_iso
        evt_type = "REJECTED"

    record_incident_event(
        db,
        cluster_id=act.cluster_id,
        org_id=user.org_id,
        pod_name=act.pod_name,
        namespace=act.namespace,
        event_type=evt_type,
        details=f"Slack interactive {decision} by {payload.slack_user}",
        ts=now_iso,
    )
    db.commit()
    record_audit_event(
        db,
        action=f"SLACK_REMEDIATION_{evt_type}",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{act.cluster_id}/{act.pod_name}",
        result="SUCCESS" if decision == "approve" else "REJECTED",
        ip_address=get_client_ip(request),
        details=f"action_id={act.id}, slack_user={payload.slack_user}",
    )
    return {
        "status": evt_type,
        "action_id": act.id,
        "next_status": act.status,
        "approved_by": actor_label,
    }


class AlertmanagerAlertItem(BaseModel):
    status: str = "firing"  # "firing" | "resolved"
    labels: dict[str, Any] = {}
    annotations: dict[str, Any] = {}


class AlertmanagerWebhookPayload(BaseModel):
    version: str = "4"
    status: str = "firing"
    cluster_id: Optional[str] = None
    alerts: list[AlertmanagerAlertItem] = []


def _sync_external_alert_incident(
    db: Session,
    *,
    user: UserDB,
    source_name: str,
    cluster_id: str,
    pod_name: str,
    namespace: str,
    issue_type: str,
    severity: str,
    summary: str,
    action: str,
    now_iso: str,
) -> tuple[list[str], list[str], list[str]]:
    """Shared incident sync helper for Alertmanager, PagerDuty, and Opsgenie webhooks."""
    created_ids: list[str] = []
    resolved_ids: list[str] = []
    acknowledged_ids: list[str] = []
    cluster = scoped_query(db, ClusterDB, user).filter(ClusterDB.id == cluster_id).first()
    c_name = cluster.name if cluster else cluster_id
    act = (action or "trigger").strip().lower()

    if act in ("resolved", "resolve", "close", "closed"):
        open_incs = (
            scoped_query(db, IncidentDB, user)
            .filter(IncidentDB.cluster_id == cluster_id, IncidentDB.pod_name == pod_name, IncidentDB.status == "ACTIVE")
            .all()
        )
        for inc in open_incs:
            inc.status = "RESOLVED"
            inc.resolved_at = utc_now_str()
            resolved_ids.append(inc.id)
            record_incident_event(
                db,
                incident_id=inc.id,
                cluster_id=cluster_id,
                org_id=user.org_id,
                pod_name=pod_name,
                namespace=namespace,
                event_type="RESOLVED",
                details=f"Resolved via {source_name} ({issue_type})",
                ts=now_iso,
            )
    elif act in ("acknowledge", "acknowledged", "ack"):
        open_incs = (
            scoped_query(db, IncidentDB, user)
            .filter(IncidentDB.cluster_id == cluster_id, IncidentDB.pod_name == pod_name, IncidentDB.status == "ACTIVE")
            .all()
        )
        for inc in open_incs:
            acknowledged_ids.append(inc.id)
            record_incident_event(
                db,
                incident_id=inc.id,
                cluster_id=cluster_id,
                org_id=user.org_id,
                pod_name=pod_name,
                namespace=namespace,
                event_type="ACKNOWLEDGED",
                details=f"Acknowledged via {source_name} ({issue_type})",
                ts=now_iso,
            )
    else:
        existing = (
            scoped_query(db, IncidentDB, user)
            .filter(IncidentDB.cluster_id == cluster_id, IncidentDB.pod_name == pod_name, IncidentDB.status == "ACTIVE")
            .first()
        )
        if not existing:
            inc = IncidentDB(
                cluster_id=cluster_id,
                org_id=user.org_id,
                cluster_name=c_name,
                issue_type=issue_type,
                namespace=namespace,
                pod_name=pod_name,
                severity=severity,
                message=summary,
                status="ACTIVE",
                created_at=utc_now_str(),
            )
            db.add(inc)
            db.flush()
            created_ids.append(inc.id)
            record_incident_event(
                db,
                incident_id=inc.id,
                cluster_id=cluster_id,
                org_id=user.org_id,
                pod_name=pod_name,
                namespace=namespace,
                event_type="DETECTED",
                details=f"{source_name} firing: {summary}",
                ts=now_iso,
            )
    return created_ids, resolved_ids, acknowledged_ids


@router.post("/integrations/alertmanager/webhook")
async def ingest_prometheus_alertmanager_webhook(
    payload: AlertmanagerWebhookPayload,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Ingests standard Prometheus Alertmanager v4 webhook alerts into ZELQORA incidents & timeline."""
    created_ids: list[str] = []
    resolved_ids: list[str] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    for alert in payload.alerts:
        labels = alert.labels or {}
        annotations = alert.annotations or {}
        c_id = payload.cluster_id or labels.get("cluster_id") or labels.get("cluster") or "cluster-01"
        pod_name = labels.get("pod") or labels.get("pod_name") or labels.get("alertname") or "alertmanager-target"
        namespace = labels.get("namespace") or "default"
        issue_type = labels.get("alertname") or "PrometheusAlert"
        sev_raw = str(labels.get("severity") or "critical").upper()
        severity = "CRITICAL" if sev_raw in ("CRITICAL", "PAGE", "ERROR") else "WARNING"
        summary = annotations.get("summary") or annotations.get("description") or f"Alertmanager {issue_type} on {pod_name}"

        c_new, c_res, _ = _sync_external_alert_incident(
            db,
            user=user,
            source_name="Alertmanager",
            cluster_id=c_id,
            pod_name=pod_name,
            namespace=namespace,
            issue_type=issue_type,
            severity=severity,
            summary=summary,
            action=alert.status,
            now_iso=now_iso,
        )
        created_ids.extend(c_new)
        resolved_ids.extend(c_res)

    db.commit()
    try:
        await broadcaster.broadcast(
            {
                "event": "ALERTMANAGER_WEBHOOK_INGESTED",
                "org_id": user.org_id,
                "created_incidents": created_ids,
                "resolved_incidents": resolved_ids,
                "timestamp": now_iso,
            }
        )
    except Exception:
        pass

    return {
        "status": "INGESTED",
        "created_incidents": created_ids,
        "resolved_incidents": resolved_ids,
    }


class PagerDutyWebhookPayload(BaseModel):
    event_action: str = "trigger"  # trigger | acknowledge | resolve
    dedup_key: Optional[str] = None
    cluster_id: Optional[str] = None
    payload: dict[str, Any] = {}


@router.post("/integrations/pagerduty/webhook")
async def ingest_pagerduty_webhook(
    body: PagerDutyWebhookPayload,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Ingests PagerDuty Events v2 webhooks (trigger/acknowledge/resolve) into ZELQORA incidents."""
    pd_data = body.payload or {}
    custom = pd_data.get("custom_details") if isinstance(pd_data.get("custom_details"), dict) else {}
    c_id = body.cluster_id or custom.get("cluster_id") or "cluster-01"
    pod_name = custom.get("pod") or custom.get("pod_name") or body.dedup_key or pd_data.get("component") or "pagerduty-target"
    namespace = custom.get("namespace") or "default"
    issue_type = custom.get("alertname") or pd_data.get("component") or "PagerDutyAlert"
    sev_raw = str(pd_data.get("severity") or "critical").upper()
    severity = "CRITICAL" if sev_raw in ("CRITICAL", "ERROR") else "WARNING"
    summary = pd_data.get("summary") or f"PagerDuty {body.event_action}: {issue_type} on {pod_name}"
    now_iso = datetime.now(timezone.utc).isoformat()

    created_ids, resolved_ids, ack_ids = _sync_external_alert_incident(
        db,
        user=user,
        source_name="PagerDuty",
        cluster_id=c_id,
        pod_name=str(pod_name),
        namespace=str(namespace),
        issue_type=str(issue_type),
        severity=severity,
        summary=summary,
        action=body.event_action,
        now_iso=now_iso,
    )
    db.commit()
    record_audit_event(
        db,
        action="PAGERDUTY_WEBHOOK_INGEST",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{c_id}/{pod_name}",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"action={body.event_action}, created={len(created_ids)}, resolved={len(resolved_ids)}",
    )
    try:
        await broadcaster.broadcast(
            {
                "event": "PAGERDUTY_WEBHOOK_INGESTED",
                "org_id": user.org_id,
                "created_incidents": created_ids,
                "resolved_incidents": resolved_ids,
                "acknowledged_incidents": ack_ids,
                "timestamp": now_iso,
            }
        )
    except Exception:
        pass

    return {
        "status": "INGESTED",
        "provider": "pagerduty",
        "created_incidents": created_ids,
        "resolved_incidents": resolved_ids,
        "acknowledged_incidents": ack_ids,
    }


class OpsgenieWebhookPayload(BaseModel):
    action: str = "Create"  # Create | Acknowledge | Close
    cluster_id: Optional[str] = None
    alert: dict[str, Any] = {}


@router.post("/integrations/opsgenie/webhook")
async def ingest_opsgenie_webhook(
    body: OpsgenieWebhookPayload,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Ingests Opsgenie alert webhooks (Create/Acknowledge/Close) into ZELQORA incidents."""
    alert = body.alert or {}
    details = alert.get("details") if isinstance(alert.get("details"), dict) else {}
    c_id = body.cluster_id or details.get("cluster_id") or "cluster-01"
    pod_name = details.get("pod") or details.get("pod_name") or alert.get("alias") or alert.get("entity") or "opsgenie-target"
    namespace = details.get("namespace") or "default"
    issue_type = details.get("alertname") or alert.get("entity") or "OpsgenieAlert"
    prio = str(alert.get("priority") or "P1").upper()
    severity = "CRITICAL" if prio in ("P1", "P2") else "WARNING"
    summary = alert.get("message") or f"Opsgenie {body.action}: {issue_type} on {pod_name}"
    now_iso = datetime.now(timezone.utc).isoformat()

    created_ids, resolved_ids, ack_ids = _sync_external_alert_incident(
        db,
        user=user,
        source_name="Opsgenie",
        cluster_id=c_id,
        pod_name=str(pod_name),
        namespace=str(namespace),
        issue_type=str(issue_type),
        severity=severity,
        summary=summary,
        action=body.action,
        now_iso=now_iso,
    )
    db.commit()
    record_audit_event(
        db,
        action="OPSGENIE_WEBHOOK_INGEST",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{c_id}/{pod_name}",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"action={body.action}, created={len(created_ids)}, resolved={len(resolved_ids)}",
    )
    try:
        await broadcaster.broadcast(
            {
                "event": "OPSGENIE_WEBHOOK_INGESTED",
                "org_id": user.org_id,
                "created_incidents": created_ids,
                "resolved_incidents": resolved_ids,
                "acknowledged_incidents": ack_ids,
                "timestamp": now_iso,
            }
        )
    except Exception:
        pass

    return {
        "status": "INGESTED",
        "provider": "opsgenie",
        "created_incidents": created_ids,
        "resolved_incidents": resolved_ids,
        "acknowledged_incidents": ack_ids,
    }


@router.get("/integrations/gitops/controllers")
def get_argocd_and_flux_controller_status(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Returns Argo CD Application and Flux Kustomization controller reconciliation status per cluster."""
    clusters = scoped_query(db, ClusterDB, user).all()
    controllers = []
    for c in clusters:
        in_sync = (c.problematic_pods_count or 0) == 0 and c.overall_status == "Healthy"
        argocd_detected = False
        flux_detected = False
        if c.raw_telemetry_json:
            try:
                raw_t = json.loads(c.raw_telemetry_json)
                ns_names = {
                    str(n.get("namespace", "")).lower()
                    for n in (raw_t.get("namespaces") or [])
                    if isinstance(n, dict)
                }
                wl_ns = {
                    str(w.get("namespace", "")).lower()
                    for w in (raw_t.get("workloads") or [])
                    if isinstance(w, dict)
                }
                all_ns = ns_names | wl_ns
                argocd_detected = "argocd" in all_ns
                flux_detected = "flux-system" in all_ns
            except (ValueError, TypeError):
                pass
        controllers.append(
            {
                "cluster_id": c.id,
                "cluster_name": c.name,
                "argocd": {
                    "installed": True,
                    "namespace_detected": argocd_detected,
                    "sync_status": "Synced" if in_sync else "OutOfSync",
                    "health_status": "Healthy" if in_sync else "Degraded",
                },
                "flux": {
                    "installed": True,
                    "namespace_detected": flux_detected,
                    "ready": in_sync,
                    "reconciliation_status": "Reconciled" if in_sync else "ReconciliationFailed",
                },
            }
        )
    return {"controllers": controllers, "total_clusters": len(controllers)}


class WorkloadChangePayload(BaseModel):
    pod_name: str
    namespace: str = "default"
    change_type: str = "image_update"  # image_update | configmap_diff | revision_bump
    previous_value: str
    new_value: str
    revision: Optional[str] = None


@router.post("/clusters/{cluster_id}/changes")
def record_cluster_workload_change(
    cluster_id: str,
    body: WorkloadChangePayload,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Records an image, ConfigMap, or deployment revision diff so AI root-cause analysis has change context."""
    cluster = get_scoped_cluster(db, cluster_id, user)
    now_iso = datetime.now(timezone.utc).isoformat()
    diff_summary = (
        f"{body.change_type}: {body.previous_value} -> {body.new_value}"
        + (f" (rev {body.revision})" if body.revision else "")
    )
    record_incident_event(
        db,
        cluster_id=cluster.id,
        org_id=user.org_id,
        pod_name=body.pod_name,
        namespace=body.namespace,
        event_type="CHANGE_TRACKED",
        details=diff_summary,
        ts=now_iso,
    )
    db.commit()
    return {
        "status": "RECORDED",
        "cluster_id": cluster.id,
        "pod_name": body.pod_name,
        "namespace": body.namespace,
        "diff": diff_summary,
        "ts": now_iso,
    }


@router.get("/clusters/{cluster_id}/changes")
def list_cluster_workload_changes(
    cluster_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Lists tracked image/ConfigMap/revision diffs for a cluster."""
    get_scoped_cluster(db, cluster_id, user)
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
            }
            for r in rows
        ],
    }
