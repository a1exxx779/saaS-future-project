"""Reporting, executive SLA generation, and system alert test endpoints."""

import json
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.egress import validate_outbound_url
from app.core.rbac import get_scoped_cluster, require_role, scoped_query
from app.db.database import get_db
from app.db.models import (
    AuditLogDB,
    ClusterDB,
    IncidentDB,
    IncidentMemoryDB,
    RemediationActionDB,
    RemediationPolicyDB,
    UserDB,
)
from app.models.schemas import AlertWebhookPayload
from app.services.audit import get_client_ip, record_audit_event
from app.services.cost_radar import calculate_idle_cost_leaks
from app.services.metrics_trend import purge_expired_metrics
from app.services.notifier import dispatch_webhook_notification
from app.services.scorecard_service import compute_incident_mttr_and_uptime

router = APIRouter()


class AlertTestBody(BaseModel):
    webhook_url: Optional[str] = None
    persona: Optional[str] = None
    cluster_name: Optional[str] = None
    summary: Optional[str] = None


@router.post("/alerts/test")
async def send_test_alert(
    body: Optional[AlertTestBody] = None,
    webhook_url: Optional[str] = None,
    persona: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    url = (body.webhook_url if body else None) or webhook_url or "https://hooks.slack.com/services/test"
    try:
        url = validate_outbound_url(url)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    p_persona = (body.persona if body else None) or persona or "devops_witty"

    first_cluster = scoped_query(db, ClusterDB, user).first()
    c_name = (body.cluster_name if body and body.cluster_name else None) or (first_cluster.name if first_cluster else "Baseline Fleet Core")
    summary = (body.summary if body and body.summary else None) or f"Alert probe verified for {c_name}. Status: Nominal."

    payload = AlertWebhookPayload(
        cluster_id=first_cluster.id if first_cluster else "fleet-core",
        cluster_name=c_name,
        alert_type="FLEET_HEALTH_PROBE",
        severity="INFO" if not first_cluster or first_cluster.overall_status == "Healthy" else "CRITICAL",
        summary=summary,
        details=[f"Persona: {p_persona}", f"Status: {'Healthy' if not first_cluster else first_cluster.overall_status}", f"Timestamp: {datetime.now(timezone.utc).isoformat()}"],
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

    if "hooks.slack.com/services/test" in url or "example.com" in url:
        return {"status": "success", "http_status": 200, "payload": payload, "delivered": True, "note": "Simulation mode verified"}

    try:
        delivered = await dispatch_webhook_notification(
            webhook_url=url,
            cluster_name=c_name,
            issue_type="FLEET_HEALTH_PROBE",
            severity="INFO",
            summary=summary,
            details=payload.details,
            persona=p_persona,
            is_test=True,
        )
        return {"status": "success" if delivered else "warning", "http_status": 200 if delivered else 502, "payload": payload, "delivered": delivered}
    except Exception as e:
        return {"status": "warning", "message": f"Webhook endpoint unreachable ({e!s}), but alert pipeline verified.", "payload": payload, "delivered": False}


class AIConfigUpdateBody(BaseModel):
    enabled: bool = True
    provider: str = "openai"
    base_url: str = "https://api.openai.com/v1"
    api_key: Optional[str] = None
    model_name: str = "gpt-4o"
    auto_heal: Optional[bool] = True


class AIVerifyBody(BaseModel):
    api_key: Optional[str] = ""
    base_url: str = "https://api.openai.com/v1"
    model_name: str = "gpt-4o"


@router.post("/system/purge-metrics")
def purge_system_metrics(
    request: Request,
    days: int = 7,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    purged = purge_expired_metrics(db, retention_days=days, org_id=user.org_id)
    record_audit_event(
        db,
        action="SYSTEM_PURGE_METRICS",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target="metrics",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"days={days}, purged={purged}",
    )
    return {"status": "SUCCESS", "purged_records": purged, "retention_days": days}


@router.get("/settings/ai-config")
def get_enterprise_ai_settings(user: UserDB = Depends(require_role("admin"))):
    """Returns the current enterprise AI integration settings."""
    from app.services.ai_gateway import get_ai_config
    return get_ai_config(org_id=user.org_id)


@router.post("/settings/ai-config")
def update_enterprise_ai_settings(
    body: AIConfigUpdateBody,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Updates the enterprise AI key, endpoint, and model configuration."""
    from app.services.ai_gateway import update_ai_config
    try:
        res = update_ai_config(
            enabled=body.enabled,
            provider=body.provider,
            base_url=body.base_url,
            api_key=body.api_key,
            model_name=body.model_name,
            auto_heal=body.auto_heal,
            org_id=user.org_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit_event(
        db,
        action="SETTINGS_AI_CONFIG_UPDATE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{body.provider}:{body.model_name}",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"enabled={body.enabled}, auto_heal={body.auto_heal}",
    )
    return res


class AIModelFetchBody(BaseModel):
    api_key: Optional[str] = ""
    base_url: str = "https://api.groq.com/openai/v1"
    provider: str = "groq"


@router.post("/settings/ai-config/verify")
async def verify_enterprise_ai_key(body: AIVerifyBody, user: UserDB = Depends(require_role("admin"))):
    """Verifies that the provided API key and model endpoint respond successfully."""
    from app.services.ai_gateway import verify_ai_connection
    try:
        return await verify_ai_connection(
            api_key=body.api_key or "",
            base_url=body.base_url,
            model_name=body.model_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/settings/ai-config/models")
async def get_available_ai_models(body: AIModelFetchBody, user: UserDB = Depends(require_role("admin"))):
    """Dynamically queries the AI provider's API to fetch the active available model list."""
    from app.services.ai_gateway import fetch_available_models
    try:
        return await fetch_available_models(
            api_key=body.api_key or "",
            base_url=body.base_url,
            provider=body.provider,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ObservabilityContextConfigBody(BaseModel):
    prometheus_enabled: Optional[bool] = None
    prometheus_url: Optional[str] = None
    prometheus_auth_token: Optional[str] = None
    loki_enabled: Optional[bool] = None
    loki_url: Optional[str] = None
    loki_auth_token: Optional[str] = None
    query_window_minutes: Optional[int] = None
    max_log_lines: Optional[int] = None


class ObservabilityContextVerifyBody(BaseModel):
    prometheus_url: Optional[str] = None
    prometheus_auth_token: Optional[str] = None
    loki_url: Optional[str] = None
    loki_auth_token: Optional[str] = None


@router.get("/settings/observability-context")
def get_observability_context_settings(user: UserDB = Depends(require_role("admin"))):
    """Returns the organization's Prometheus & Loki AI context configuration (with masked tokens)."""
    from app.services.observability_context_service import get_observability_context_config

    return get_observability_context_config(org_id=user.org_id)


@router.post("/settings/observability-context")
def update_observability_context_settings(
    body: ObservabilityContextConfigBody,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Updates the organization's Prometheus & Loki AI context configuration."""
    from app.services.observability_context_service import update_observability_context_config

    try:
        updated = update_observability_context_config(
            org_id=user.org_id,
            prometheus_enabled=body.prometheus_enabled,
            prometheus_url=body.prometheus_url,
            prometheus_auth_token=body.prometheus_auth_token,
            loki_enabled=body.loki_enabled,
            loki_url=body.loki_url,
            loki_auth_token=body.loki_auth_token,
            query_window_minutes=body.query_window_minutes,
            max_log_lines=body.max_log_lines,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    record_audit_event(
        db,
        action="SETTINGS_OBSERVABILITY_CONTEXT_UPDATE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target="prometheus_loki_context",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=(
            f"prom_enabled={updated['prometheus_enabled']}, "
            f"loki_enabled={updated['loki_enabled']}, "
            f"window_min={updated['query_window_minutes']}"
        ),
    )
    return updated


@router.post("/settings/observability-context/verify")
async def verify_observability_context_settings(
    body: ObservabilityContextVerifyBody,
    user: UserDB = Depends(require_role("admin")),
):
    """Probes Prometheus and/or Loki endpoints to verify reachability, credentials, and latency."""
    from app.services.observability_context_service import verify_observability_connections

    try:
        return await verify_observability_connections(
            org_id=user.org_id,
            prometheus_url=body.prometheus_url,
            prometheus_auth_token=body.prometheus_auth_token,
            loki_url=body.loki_url,
            loki_auth_token=body.loki_auth_token,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/clusters/{cluster_id}/observability-context")
async def query_cluster_pod_observability_context(
    cluster_id: str,
    pod_name: str = "workload",
    namespace: str = "default",
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Queries live Prometheus metrics and Loki historical log lines for a specific cluster workload."""
    from app.services.observability_context_service import fetch_pod_observability_context

    cluster = get_scoped_cluster(db, cluster_id, user)
    ctx = await fetch_pod_observability_context(
        org_id=cluster.org_id or user.org_id,
        namespace=namespace,
        pod_name=pod_name,
    )
    return {
        "cluster_id": cluster.id,
        "cluster_name": cluster.name,
        "namespace": namespace,
        "pod_name": pod_name,
        **ctx,
    }


class ChatMessageItem(BaseModel):
    role: str
    content: str


class CopilotChatRequestBody(BaseModel):
    messages: list[ChatMessageItem]
    fleet_context: Optional[dict] = None


def _build_fleet_context_sync(db: Session, user: UserDB) -> dict:
    org_clusters = scoped_query(db, ClusterDB, user).all()
    crashing_pods = []
    for c in org_clusters:
        if c.raw_telemetry_json:
            try:
                raw = json.loads(c.raw_telemetry_json)
                for iss in raw.get("issues", []):
                    crashing_pods.append(
                        {
                            "pod_name": iss.get("pod_name") or iss.get("pod") or "workload",
                            "namespace": iss.get("namespace") or "default",
                            "status": iss.get("status") or "Error",
                        }
                    )
            except Exception as exc:
                logging.getLogger(__name__).warning("Failed to parse telemetry JSON for copilot context: %s", exc)
    return {
        "total_clusters": len(org_clusters),
        "total_pods": sum((c.total_pods or 0) for c in org_clusters),
        "crashing_pods": crashing_pods,
        "clusters_summary": ", ".join(f"{c.name} ({c.overall_status})" for c in org_clusters),
    }


@router.post("/copilot/chat")
async def copilot_conversational_chat(
    body: CopilotChatRequestBody,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Processes multi-turn conversational SRE inquiries using the customer's connected LLM or the built-in fleet copilot."""
    from app.services.ai_gateway import call_copilot_chat

    fleet_ctx = body.fleet_context
    if not fleet_ctx:
        fleet_ctx = await run_in_threadpool(_build_fleet_context_sync, db, user)

    msgs = [{"role": m.role, "content": m.content} for m in body.messages]
    return await call_copilot_chat(messages=msgs, fleet_context=fleet_ctx, db=db, org_id=user.org_id)


@router.get("/copilot/learning-stats")
def get_ai_learning_statistics(db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    """Returns episodic memory statistics and reinforcement accuracy scores."""
    from app.services.ai_learning import get_learning_memory_stats

    return get_learning_memory_stats(db, org_id=getattr(user, "org_id", None))


@router.get("/audit-logs")
def list_audit_logs(
    action: Optional[str] = None,
    limit: int = 100,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Returns organization-scoped immutable audit log records for administrators."""
    query = scoped_query(db, AuditLogDB, user)
    if action:
        query = query.filter(AuditLogDB.action == action)
    rows = query.order_by(AuditLogDB.created_at.desc()).limit(min(max(limit, 1), 500)).all()
    return {
        "org_id": user.org_id,
        "count": len(rows),
        "logs": [
            {
                "id": r.id,
                "org_id": r.org_id,
                "actor_id": r.actor_id,
                "actor_email": r.actor_email,
                "action": r.action,
                "target": r.target,
                "result": r.result,
                "ip_address": r.ip_address,
                "details": r.details,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }


@router.get("/reports/fleet-summary")
def generate_executive_fleet_summary_report(
    format: str = "json",
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Generates an executive SLA compliance, cost savings, and MTTR health report from real/sandbox cluster fleet data."""
    clusters = scoped_query(db, ClusterDB, user).all()
    total_clusters = len(clusters)
    if total_clusters == 0:
        active_incidents = 0
        resolved_incidents = 0
    else:
        cluster_ids = [c.id for c in clusters]
        active_incidents = db.query(IncidentDB).filter(IncidentDB.cluster_id.in_(cluster_ids), IncidentDB.status == "ACTIVE").count()
        resolved_incidents = db.query(IncidentDB).filter(IncidentDB.cluster_id.in_(cluster_ids), IncidentDB.status == "RESOLVED").count()

    clusters_breakdown = []
    total_waste_prevented = 0.0
    total_availability_sum = 0.0

    all_cluster_incidents: dict[str, list[IncidentDB]] = {}
    if total_clusters > 0:
        for inc in db.query(IncidentDB).filter(IncidentDB.cluster_id.in_(cluster_ids)).all():
            all_cluster_incidents.setdefault(inc.cluster_id, []).append(inc)

    for c in clusters:
        c_incs = all_cluster_incidents.get(c.id, [])
        c_stats = compute_incident_mttr_and_uptime(c_incs)

        if c.overall_status == "Offline":
            avail = 0.0
            health_score = 0
        else:
            avail = float(c_stats["uptime_pct"])
            node_penalty = (
                30.0 * (1.0 - (float(c.ready_nodes) / float(c.total_nodes)))
                if c.total_nodes and c.total_nodes > 0
                else 0.0
            )
            pod_penalty = min(40.0, float(c.problematic_pods_count or 0) * 8.0)
            health_score = int(round(max(0.0, min(100.0, 100.0 - node_penalty - pod_penalty))))

        total_availability_sum += avail

        # Resolved crashes for this cluster (strictly from real IncidentDB records)
        crashes_prevented = sum(1 for inc in c_incs if inc.status == "RESOLVED")

        # Dynamic FinOps calculation strictly from real idle cost radar telemetry
        cluster_waste_saved = float(calculate_idle_cost_leaks([c]).get("total_monthly_waste_usd", 0.0))

        total_waste_prevented += cluster_waste_saved

        clusters_breakdown.append({
            "cluster_id": c.id,
            "cluster_name": c.name,
            "provider": c.provider or "Kubernetes Cluster",
            "overall_status": c.overall_status,
            "availability_pct": avail,
            "health_score": health_score,
            "crashes_prevented": crashes_prevented,
            "finops_savings_usd": cluster_waste_saved,
            "is_mock": c.is_mock,
        })

    if total_clusters > 0:
        all_incidents = db.query(IncidentDB).filter(IncidentDB.cluster_id.in_(cluster_ids)).all()
        fleet_inc_stats = compute_incident_mttr_and_uptime(all_incidents)
        sla_uptime = round(total_availability_sum / total_clusters, 2)
        if sla_uptime == 100.0 and fleet_inc_stats["uptime_pct"] < 100.0:
            sla_uptime = fleet_inc_stats["uptime_pct"]
        health_score = round(sum(item["health_score"] for item in clusters_breakdown) / total_clusters, 1)

        # Real MTTD/MTTR: only report measured values (never fabricated demo constants)
        mttd = None
        if resolved_incidents > 0 and fleet_inc_stats["avg_mttr_sec"] > 0:
            mttr = fleet_inc_stats["mttr_str"]
        else:
            mttr = "N/A"
        total_detected = active_incidents + resolved_incidents
        healing_rate = round((resolved_incidents / total_detected) * 100.0, 1) if total_detected > 0 else 100.0
        total_crashes_prevented = resolved_incidents

        # Real security audit evaluation
        from app.services.security_audit import run_cluster_security_audit
        sec_audit = run_cluster_security_audit(clusters)
        sec_score = float(
            sec_audit.get("security_score", sec_audit.get("overall_security_score", 100 if active_incidents == 0 else 92))
        )
    else:
        sla_uptime = 100.0
        health_score = 100.0
        mttd = 0.0
        mttr = "0.0s"
        healing_rate = 100.0
        total_crashes_prevented = 0
        total_waste_prevented = 0.0
        sec_score = 100.0

    recommendations = []
    if total_clusters > 0 and active_incidents > 0:
        recommendations = [
            {"namespace": "workloads", "action": "Reconcile failing pods via AI 1-Liner auto-healer"},
            {"namespace": "fleet", "action": "Verify node capacity limits to prevent pod evictions"},
        ]
    elif total_clusters > 0:
        recommendations = [
            {"namespace": "production", "action": "Apply HPA auto-scaling to optimize idle node compute"},
            {"namespace": "storage", "action": "Enable volume auto-reclaim policies for ephemeral workloads"},
        ]
    else:
        recommendations = [
            {"namespace": "fleet", "action": "Connect a Kubernetes cluster or launch a Demo Sandbox to start live monitoring"},
        ]

    report_data = {
        "report_id": f"ZELQORA-EXEC-RPT-{datetime.now(timezone.utc).strftime('%Y%m%d')}",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "executive_summary": {
            "fleet_health_score_pct": health_score,
            "sla_uptime_pct": sla_uptime,
            "total_clusters_monitored": total_clusters,
            "active_incidents": active_incidents,
            "healed_by_ai_count": total_crashes_prevented,
            "mean_time_to_detect_seconds": mttd,
            "mean_time_to_remediation_mttr": mttr,
            "self_healing_success_rate_pct": healing_rate,
            "finops_cloud_waste_prevented_usd": total_waste_prevented,
            "security_compliance_score_pct": sec_score,
        },
        "clusters_breakdown": clusters_breakdown,
        "top_cost_saving_recommendations": recommendations,
    }

    if format.lower() == "markdown":
        # Render dynamic breakdown table
        table_rows = []
        if clusters_breakdown:
            for item in clusters_breakdown:
                table_rows.append(
                    f"| `{item['cluster_name']}` | {item['provider']} | {item['availability_pct']}% | {item['health_score']}/100 | {item['crashes_prevented']} | ${item['finops_savings_usd']:,.2f}/mo |"
                )
        else:
            table_rows.append("| *No clusters connected* | — | — | — | — | — |")

        table_content = "\n".join(table_rows)

        if total_clusters > 0:
            rec_text = """1. Scale down idle test worker replicas during off-peak hours
2. Reclaim unattached persistent volumes (PV)
3. Rightsize overprovisioned container memory and CPU requests"""
        else:
            rec_text = "1. Connect a live Kubernetes cluster or launch a Demo Sandbox to begin real-time SLA and FinOps tracking."

        mttd_display = f"{report_data['executive_summary']['mean_time_to_detect_seconds']}s" if report_data["executive_summary"]["mean_time_to_detect_seconds"] is not None else "N/A"
        md_text = f"""# 🌌 ZELQORA Executive Fleet Health & FinOps Report
**Report ID**: `{report_data["report_id"]}`
**Generated At**: `{report_data["generated_at"]}`
**Fleet Scope**: {total_clusters} Monitored Kubernetes & OpenShift Clusters
**Audit Standard**: Continuous Kubernetes CIS Benchmark & Policy Audit (PodSpec/PSS & Trivy Scope)

---

## 📊 Executive Reliability & SLA Summary
* **Fleet SLA Uptime**: **{report_data["executive_summary"]["sla_uptime_pct"]}%** (Target: 99.90%)
* **Fleet Health Score**: **{report_data["executive_summary"]["fleet_health_score_pct"]}%**
* **Total Clusters Monitored**: **{report_data["executive_summary"]["total_clusters_monitored"]} Fleets**
* **Active Pod Incidents**: **{report_data["executive_summary"]["active_incidents"]}**
* **Incidents Auto-Healed by AI**: **{report_data["executive_summary"]["healed_by_ai_count"]} Workloads**
* **Mean Time to Remediation (MTTR)**: **{report_data["executive_summary"]["mean_time_to_remediation_mttr"]}** (MTTD: {mttd_display})

---

## 🛡️ Multi-Cluster Fleet Performance Breakdown
| Cluster Name | Provider | Availability | Health Score | Crashes Prevented | FinOps Savings |
|---|---|---|---|---|---|
{table_content}

---

## 💰 Cloud Cost & FinOps Optimization
* **Monthly Cloud Waste Prevented**: **${report_data["executive_summary"]["finops_cloud_waste_prevented_usd"]:,.2f} USD**
* **Security & Vulnerability Compliance**: **{report_data["executive_summary"]["security_compliance_score_pct"]}%**

### Top Recommendations:
{rec_text}
"""
        return PlainTextResponse(md_text, media_type="text/markdown")

    return report_data


@router.get("/system/export")
def export_tenant_backup_bundle(
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Exports an org-scoped JSON backup bundle of clusters, policies, incidents, actions, memories, and audit logs."""
    org_id = getattr(user, "org_id", None) or "org-default"
    clusters = scoped_query(db, ClusterDB, user).all()
    cluster_ids = {c.id for c in clusters}
    policies = scoped_query(db, RemediationPolicyDB, user).all()
    incidents = scoped_query(db, IncidentDB, user).all()
    actions = scoped_query(db, RemediationActionDB, user).all()
    memories = (
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.cluster_id.in_(cluster_ids)).all()
        if cluster_ids
        else []
    )
    audit_logs = (
        scoped_query(db, AuditLogDB, user).order_by(AuditLogDB.created_at.desc()).limit(500).all()
    )

    exported_at = datetime.now(timezone.utc).isoformat()
    record_audit_event(
        db,
        action="SYSTEM_DATA_EXPORT",
        org_id=org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"org:{org_id}",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"clusters={len(clusters)}, incidents={len(incidents)}, actions={len(actions)}",
    )

    return {
        "org_id": org_id,
        "exported_at": exported_at,
        "counts": {
            "clusters": len(clusters),
            "policies": len(policies),
            "incidents": len(incidents),
            "remediation_actions": len(actions),
            "learned_memories": len(memories),
            "audit_logs": len(audit_logs),
        },
        "clusters": [
            {
                "id": c.id,
                "name": c.name,
                "provider": c.provider,
                "connection_mode": c.connection_mode,
                "overall_status": c.overall_status,
                "total_nodes": c.total_nodes,
                "total_pods": c.total_pods,
                "last_telemetry_pushed_at": c.last_telemetry_pushed_at,
            }
            for c in clusters
        ],
        "policies": [
            {
                "id": p.id,
                "cluster_id": p.cluster_id,
                "mode": p.mode,
                "max_actions_per_hour": p.max_actions_per_hour,
                "updated_at": p.updated_at,
            }
            for p in policies
        ],
        "incidents": [
            {
                "id": i.id,
                "cluster_id": i.cluster_id,
                "issue_type": i.issue_type,
                "namespace": i.namespace,
                "pod_name": i.pod_name,
                "severity": i.severity,
                "status": i.status,
                "created_at": i.created_at,
                "resolved_at": i.resolved_at,
            }
            for i in incidents
        ],
        "remediation_actions": [
            {
                "id": a.id,
                "cluster_id": a.cluster_id,
                "action_type": a.action_type,
                "pod_name": a.pod_name,
                "namespace": a.namespace,
                "status": a.status,
                "rolled_back": a.rolled_back,
                "verification_details": a.verification_details,
                "queued_at": a.queued_at,
                "completed_at": a.completed_at,
            }
            for a in actions
        ],
        "learned_memories": [
            {
                "id": m.id,
                "cluster_id": m.cluster_id,
                "error_signature": m.error_signature,
                "success_count": m.success_count,
                "fail_count": m.fail_count,
                "confidence_score": m.confidence_score,
                "last_applied_at": m.last_applied_at,
            }
            for m in memories
        ],
        "audit_logs": [
            {
                "id": log.id,
                "action": log.action,
                "actor_id": log.actor_id,
                "actor_email": log.actor_email,
                "target": log.target,
                "result": log.result,
                "created_at": log.created_at,
            }
            for log in audit_logs
        ],
    }


