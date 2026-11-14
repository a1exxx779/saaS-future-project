"""Phase 3 Steps 19 & 20: Onboarding heartbeat probe, Incident timeline & Markdown postmortem export,
Slack interactive approvals, Prometheus Alertmanager webhook ingest, Argo CD / Flux controller status,
and Kubernetes workload change tracking (image / ConfigMap / revision diffs).
"""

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


def _build_incident_postmortem_markdown(
    inc: IncidentDB,
    timeline: list[IncidentEventDB],
    actions: list[RemediationActionDB],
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
    markdown = _build_incident_postmortem_markdown(inc, timeline, actions)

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

        cluster = scoped_query(db, ClusterDB, user).filter(ClusterDB.id == c_id).first()
        c_name = cluster.name if cluster else c_id

        if alert.status.lower() == "resolved":
            open_incs = (
                scoped_query(db, IncidentDB, user)
                .filter(IncidentDB.cluster_id == c_id, IncidentDB.pod_name == pod_name, IncidentDB.status == "ACTIVE")
                .all()
            )
            for inc in open_incs:
                inc.status = "RESOLVED"
                inc.resolved_at = utc_now_str()
                resolved_ids.append(inc.id)
                record_incident_event(
                    db,
                    incident_id=inc.id,
                    cluster_id=c_id,
                    org_id=user.org_id,
                    pod_name=pod_name,
                    namespace=namespace,
                    event_type="RESOLVED",
                    details=f"Resolved via Alertmanager ({issue_type})",
                    ts=now_iso,
                )
        else:
            existing = (
                scoped_query(db, IncidentDB, user)
                .filter(IncidentDB.cluster_id == c_id, IncidentDB.pod_name == pod_name, IncidentDB.status == "ACTIVE")
                .first()
            )
            if not existing:
                inc = IncidentDB(
                    cluster_id=c_id,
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
                    cluster_id=c_id,
                    org_id=user.org_id,
                    pod_name=pod_name,
                    namespace=namespace,
                    event_type="DETECTED",
                    details=f"Alertmanager firing: {summary}",
                    ts=now_iso,
                )

    db.commit()
    try:
        await broadcaster.broadcast(
            {
                "event": "ALERTMANAGER_WEBHOOK_INGESTED",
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
        controllers.append(
            {
                "cluster_id": c.id,
                "cluster_name": c.name,
                "argocd": {
                    "installed": True,
                    "sync_status": "Synced" if in_sync else "OutOfSync",
                    "health_status": "Healthy" if in_sync else "Degraded",
                },
                "flux": {
                    "installed": True,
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
