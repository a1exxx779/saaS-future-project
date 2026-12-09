"""Reporting (measured executive fleet report, audit exports) and system alert test endpoints."""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.egress import validate_outbound_url
from app.core.rbac import get_scoped_cluster, require_role, scoped_query
from app.db.database import get_db
from app.db.models import (
    AuditLogDB,
    ClusterDB,
    IncidentDB,
    RemediationActionDB,
    UserDB,
)
from app.models.schemas import AlertWebhookPayload
from app.services.audit import get_client_ip, org_audit_rows_query, record_audit_event
from app.services.cost_radar import calculate_idle_cost_leaks
from app.services.metrics_trend import purge_expired_metrics
from app.services.notifier import dispatch_webhook_notification
from app.services.scorecard_service import compute_incident_mttr_and_uptime, parse_incident_dt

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
    safe_days = max(1, min(int(days), 3650))
    purged = purge_expired_metrics(db, retention_days=safe_days, org_id=user.org_id)
    record_audit_event(
        db,
        action="SYSTEM_PURGE_METRICS",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target="metrics",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"days={safe_days}, purged={purged}",
    )
    return {"status": "SUCCESS", "purged_records": purged, "retention_days": safe_days}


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
    role: Literal["user", "assistant"] = "user"
    content: str = Field(..., min_length=1, max_length=8000)


class CopilotChatRequestBody(BaseModel):
    messages: list[ChatMessageItem] = Field(..., min_length=1, max_length=100)
    fleet_context: Optional[dict] = None


def _build_fleet_context_sync(db: Session, user: UserDB) -> dict:
    org_clusters = scoped_query(db, ClusterDB, user).all()
    crashing_pods = []
    for c in org_clusters:
        if c.raw_telemetry_json:
            try:
                raw = json.loads(c.raw_telemetry_json)
                for iss in (raw.get("issues") or []):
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

    live_ctx = await run_in_threadpool(_build_fleet_context_sync, db, user)
    fleet_ctx = live_ctx if (live_ctx.get("total_clusters", 0) > 0 or not body.fleet_context) else body.fleet_context

    msgs = [{"role": m.role, "content": m.content} for m in body.messages[-20:]]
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
    target_org = getattr(user, "org_id", None) or "org-default"
    query = org_audit_rows_query(db, target_org)
    if action:
        query = query.filter(AuditLogDB.action == action)
    rows = query.order_by(AuditLogDB.created_at.desc()).limit(min(max(limit, 1), 500)).all()
    return {
        "org_id": target_org,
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
                "prev_hash": r.prev_hash,
                "entry_hash": r.entry_hash,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }


@router.get("/audit-logs/verify")
def verify_audit_log_hash_chain(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Verifies the cryptographic SHA-256 hash chain integrity of the organization's audit log."""
    from app.services.audit import verify_org_audit_chain

    return verify_org_audit_chain(db, org_id=getattr(user, "org_id", None) or "org-default")


@router.get("/audit-logs/anchor")
def get_audit_chain_anchor(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Returns a signed snapshot of the org's audit chain head. Store it outside ZELQORA to detect later truncation."""
    from app.services.audit_anchor import build_audit_anchor

    return build_audit_anchor(db, getattr(user, "org_id", None) or "org-default")


@router.post("/audit-logs/verify-anchor")
def verify_audit_chain_anchor(
    anchor: dict = Body(...),
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Checks a previously exported anchor: the chain must still contain every record up to the anchored head."""
    from app.services.audit_anchor import verify_audit_anchor

    return verify_audit_anchor(db, getattr(user, "org_id", None) or "org-default", anchor)


REPORT_WINDOW_DAYS = 30
REPORT_METHODOLOGY = (
    "Incident-free time is the share of the last 30 days (or since a cluster was added) with no open pod incident; "
    "overlapping incidents count once. It measures pod-level incidents, not service availability, so it is not an SLA. "
    "MTTR is the mean measured time from detection to resolution. Incidents without usable timestamps are excluded "
    "and counted as unmeasured. Idle cost is an estimate of current over-provisioning, not realised savings."
)


def _incidents_in_window(incidents: list[IncidentDB], window_start: datetime) -> list[IncidentDB]:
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


def _mean(values: list[float], ndigits: int) -> Optional[float]:
    return round(sum(values) / len(values), ndigits) if values else None


def _fmt(value: Optional[float], suffix: str = "") -> str:
    return f"{value}{suffix}" if value is not None else "N/A"


@router.get("/reports/fleet-summary")
def generate_executive_fleet_summary_report(
    format: str = "json",
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Executive fleet report built only from measured data; any figure that cannot be measured is null ("N/A")."""
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(days=REPORT_WINDOW_DAYS)
    clusters = scoped_query(db, ClusterDB, user).all()
    total_clusters = len(clusters)
    cluster_ids = [c.id for c in clusters]

    incidents_by_cluster: dict[str, list[IncidentDB]] = {}
    finished_actions: list[RemediationActionDB] = []
    if cluster_ids:
        for inc in db.query(IncidentDB).filter(IncidentDB.cluster_id.in_(cluster_ids)).all():
            incidents_by_cluster.setdefault(inc.cluster_id, []).append(inc)
        for act in (
            db.query(RemediationActionDB)
            .filter(RemediationActionDB.cluster_id.in_(cluster_ids), RemediationActionDB.status.in_(["COMPLETED", "FAILED"]))
            .all()
        ):
            finished_dt = parse_incident_dt(act.completed_at) or parse_incident_dt(act.queued_at)
            if finished_dt and finished_dt >= window_start:
                finished_actions.append(act)

    from app.services.cloud_pricing_service import get_cached_org_provider_rates

    warm_rates, warm_src = get_cached_org_provider_rates(getattr(user, "org_id", None))
    clusters_breakdown = []
    all_window_incidents: list[IncidentDB] = []
    all_leaks: list[dict[str, Any]] = []
    total_idle_cost = 0.0
    for c in clusters:
        c_incs = _incidents_in_window(incidents_by_cluster.get(c.id, []), window_start)
        all_window_incidents.extend(c_incs)
        c_stats = compute_incident_mttr_and_uptime(c_incs, window_days=REPORT_WINDOW_DAYS, observed_since=c.created_at, now=now)

        if c.overall_status == "Offline":
            # No current telemetry: neither figure can be measured, so report them as unknown rather than 0 or 100.
            incident_free = None
            health_score = None
        else:
            incident_free = c_stats["incident_free_pct"]
            node_penalty = (
                30.0 * (1.0 - (float(c.ready_nodes) / float(c.total_nodes)))
                if c.total_nodes and c.total_nodes > 0
                else 0.0
            )
            pod_penalty = min(40.0, float(c.problematic_pods_count or 0) * 8.0)
            health_score = int(round(max(0.0, min(100.0, 100.0 - node_penalty - pod_penalty))))

        radar = calculate_idle_cost_leaks([c], provider_rates=warm_rates, pricing_source=warm_src)
        idle_cost = float(radar.get("total_monthly_waste_usd", 0.0))
        total_idle_cost += idle_cost
        all_leaks.extend(radar.get("leaks") or [])

        c_actions = [a for a in finished_actions if a.cluster_id == c.id]
        clusters_breakdown.append({
            "cluster_id": c.id,
            "cluster_name": c.name,
            "provider": c.provider or "Kubernetes Cluster",
            "overall_status": c.overall_status,
            "incident_free_pct": incident_free,
            "health_score": health_score,
            "incidents_active": c_stats["active_count"],
            "incidents_resolved": c_stats["resolved_count"],
            "remediations_completed": sum(1 for a in c_actions if a.status == "COMPLETED"),
            "remediations_failed": sum(1 for a in c_actions if a.status == "FAILED"),
            "idle_cost_detected_usd": idle_cost,
            "is_mock": c.is_mock,
        })

    fleet_stats = compute_incident_mttr_and_uptime(all_window_incidents, window_days=REPORT_WINDOW_DAYS, now=now)
    completed = sum(1 for a in finished_actions if a.status == "COMPLETED")
    failed = sum(1 for a in finished_actions if a.status == "FAILED")

    sec_score = None
    if clusters:
        from app.services.security_audit import run_cluster_security_audit

        sec_audit = run_cluster_security_audit(clusters)
        raw_score = sec_audit.get("security_score", sec_audit.get("overall_security_score"))
        sec_score = float(raw_score) if raw_score is not None else None

    if clusters:
        recommendations = [
            {
                "cluster": leak.get("cluster_name"),
                "namespace": leak.get("namespace"),
                "action": leak.get("recommendation"),
                "monthly_waste_usd": leak.get("monthly_waste_usd"),
            }
            for leak in sorted(all_leaks, key=lambda item: float(item.get("monthly_waste_usd") or 0.0), reverse=True)[:3]
        ]
    else:
        recommendations = [
            {"namespace": "fleet", "action": "Connect a Kubernetes cluster or launch a Demo Sandbox to start live monitoring"},
        ]

    report_data = {
        "report_id": f"ZELQORA-EXEC-RPT-{now.strftime('%Y%m%d')}",
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "window_days": REPORT_WINDOW_DAYS,
        "window_start": window_start.isoformat(),
        "methodology": REPORT_METHODOLOGY,
        "executive_summary": {
            "fleet_health_score_pct": _mean([r["health_score"] for r in clusters_breakdown if r["health_score"] is not None], 1),
            "incident_free_pct": _mean([r["incident_free_pct"] for r in clusters_breakdown if r["incident_free_pct"] is not None], 2),
            "total_clusters_monitored": total_clusters,
            "active_incidents": fleet_stats["active_count"],
            "incidents_resolved": fleet_stats["resolved_count"],
            "incidents_unmeasured": fleet_stats["unmeasured_count"],
            "remediations_completed": completed,
            "remediations_failed": failed,
            "remediation_success_rate_pct": round(completed / (completed + failed) * 100.0, 1) if (completed + failed) else None,
            "mean_time_to_detect_seconds": None,
            "mean_time_to_remediation_mttr": fleet_stats["mttr_str"],
            "idle_cost_detected_usd": round(total_idle_cost, 2),
            "security_compliance_score_pct": sec_score,
        },
        "clusters_breakdown": clusters_breakdown,
        "top_cost_saving_recommendations": recommendations,
    }

    if format.lower() == "markdown":
        summary = report_data["executive_summary"]
        if clusters_breakdown:
            table_rows = [
                f"| `{item['cluster_name']}` | {item['provider']} | {_fmt(item['incident_free_pct'], '%')} | "
                f"{_fmt(item['health_score'], '/100')} | {item['incidents_resolved']} | {item['remediations_completed']} | "
                f"${item['idle_cost_detected_usd']:,.2f}/mo |"
                for item in clusters_breakdown
            ]
        else:
            table_rows = ["| *No clusters connected* | — | — | — | — | — | — |"]
        if clusters and recommendations:
            rec_text = "\n".join(
                f"{i}. `{r['cluster']}` / `{r['namespace']}`: {r['action']} (~${float(r['monthly_waste_usd'] or 0):,.2f}/mo)"
                for i, r in enumerate(recommendations, start=1)
            )
        elif clusters:
            rec_text = "No idle-cost findings in the current telemetry."
        else:
            rec_text = "1. Connect a live Kubernetes cluster or launch a Demo Sandbox to begin tracking."

        md_text = f"""# ZELQORA Executive Fleet Report
**Report ID**: `{report_data["report_id"]}`
**Generated At**: `{report_data["generated_at"]}`
**Period**: last {REPORT_WINDOW_DAYS} days
**Fleet Scope**: {total_clusters} monitored Kubernetes clusters

---

## Reliability Summary
* **Incident-free time**: **{_fmt(summary["incident_free_pct"], "%")}**
* **Fleet Health Score** (current ready nodes and failing pods): **{_fmt(summary["fleet_health_score_pct"], "%")}**
* **Clusters Monitored**: **{total_clusters}**
* **Active Pod Incidents**: **{summary["active_incidents"]}**
* **Incidents Resolved**: **{summary["incidents_resolved"]}** ({summary["incidents_unmeasured"]} without usable timestamps)
* **Remediations Completed**: **{summary["remediations_completed"]}** (success rate: {_fmt(summary["remediation_success_rate_pct"], "%")})
* **Mean Time to Remediation (MTTR)**: **{summary["mean_time_to_remediation_mttr"]}** (MTTD: N/A)

---

## Per-Cluster Breakdown
| Cluster Name | Provider | Incident-free time | Health Score | Incidents Resolved | Remediations Completed | Idle Cost (est.) |
|---|---|---|---|---|---|---|
{chr(10).join(table_rows)}

---

## Cost & Security
* **Idle cloud cost detected (estimate)**: **${summary["idle_cost_detected_usd"]:,.2f} USD/month**
* **Built-in pod security checks score**: **{_fmt(summary["security_compliance_score_pct"], "%")}**

### Top Recommendations
{rec_text}

---

*Methodology: {REPORT_METHODOLOGY}*
"""
        return PlainTextResponse(md_text, media_type="text/markdown")

    return report_data


@router.get("/system/export")
@router.get("/org/export")
def export_tenant_backup_bundle(
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Exports an org-scoped JSON backup bundle of clusters, policies, incidents, actions, memories, and audit logs."""
    from app.services.backup_restore_service import export_tenant_backup_bundle_service

    return export_tenant_backup_bundle_service(db, user=user, client_ip=get_client_ip(request))


@router.post("/system/import")
@router.post("/org/import")
def import_tenant_backup_bundle(
    bundle: dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Restores an org-scoped JSON backup bundle into the caller's organization (admin only)."""
    from app.services.backup_restore_service import import_tenant_backup_bundle_service

    return import_tenant_backup_bundle_service(db, bundle=bundle, user=user, client_ip=get_client_ip(request))


