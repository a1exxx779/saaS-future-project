"""Reporting (measured executive fleet report, audit exports) and system settings endpoints."""

import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.api.cluster_routes import stored_overview
from app.core.cluster_access import allowed_clusters
from app.core.rbac import get_scoped_cluster, require_role, scoped_query
from app.db.database import get_db
from app.db.models import (
    AuditLogDB,
    ClusterDB,
    IncidentDB,
    RemediationActionDB,
    UserDB,
)
from app.services.audit import get_client_ip, org_audit_rows_query, record_audit_event
from app.services.cluster_overview import SILENT_AGENT_POD, SUMMARY_LISTS
from app.services.copilot_context import cluster_context, context_from_browser, fleet_context
from app.services.cost_radar import calculate_idle_cost_leaks
from app.services.incident_story import BUILT_IN_ANSWERS, NO_DATA_NOW, built_in_answer, incident_story, question_about
from app.services.metrics_trend import INCIDENT_RETENTION_DAYS, METRICS_RETENTION_DAYS, purge_expired_metrics
from app.services.scorecard_service import compute_incident_mttr_and_uptime, incidents_in_window, parse_incident_dt

router = APIRouter()


class AIConfigUpdateBody(BaseModel):
    enabled: bool = True
    provider: str = "openai"
    # Without them the provider's own base URL and default model are used.
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model_name: Optional[str] = None
    auto_heal: Optional[bool] = True
    # Let the model look evidence up before it answers (several requests per diagnosis). Unset: unchanged.
    investigate: Optional[bool] = None


class AIVerifyBody(BaseModel):
    api_key: Optional[str] = ""
    base_url: str = "https://api.openai.com/v1"
    model_name: str = "gpt-4o"
    # Taken from the base URL when not given.
    provider: Optional[str] = None


@router.post("/system/purge-metrics")
def purge_system_metrics(
    request: Request,
    days: int = METRICS_RETENTION_DAYS,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Deletes the organization's CPU and memory history older than `days`. Resolved incidents, timeline entries and
    finished fixes stay for at least the 30 days that the reports cover, whatever `days` says."""
    safe_days = max(1, min(int(days), 3650))
    incident_days = max(safe_days, INCIDENT_RETENTION_DAYS)
    purged = purge_expired_metrics(db, retention_days=safe_days, org_id=user.org_id, incident_days=incident_days)
    record_audit_event(
        db,
        action="SYSTEM_PURGE_METRICS",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target="metrics",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"days={safe_days}, incident_days={incident_days}, purged={purged}",
    )
    return {"status": "SUCCESS", "purged_records": purged, "retention_days": safe_days, "incident_retention_days": incident_days}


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
            investigate=body.investigate,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit_event(
        db,
        action="SETTINGS_AI_CONFIG_UPDATE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{res['provider']}:{res['model_name']}",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"enabled={body.enabled}, auto_heal={body.auto_heal}, investigate={res['investigate']}",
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
            provider=body.provider,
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
    if allowed_clusters(user) is not None:
        # One Prometheus and one Loki hold the logs and metrics of every cluster, and are asked by namespace and pod name
        # only: the answer could be another cluster's.
        raise HTTPException(
            status_code=403,
            detail="Logs and metrics from Prometheus and Loki aren't shown to somebody limited to chosen clusters: they could come from another cluster.",
        )
    ctx = await fetch_pod_observability_context(
        org_id=cluster.org_id,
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
    # The incident the questions are about: the copilot is told what is recorded about it.
    incident_id: Optional[str] = Field(None, max_length=200)


def _build_fleet_context_sync(db: Session, user: UserDB) -> dict:
    """What each of the organization's clusters last reported, and whether it still does."""
    clusters = []
    for c in scoped_query(db, ClusterDB, user).options(selectinload(ClusterDB.token)).order_by(ClusterDB.created_at, ClusterDB.id):
        overview = stored_overview(c, SUMMARY_LISTS)
        clusters.append(cluster_context(
            c.name,
            overview.overall_status,
            # That an agent is silent is said of its cluster, not as a failing pod.
            [i.model_dump(mode="json") for i in overview.issues if (i.namespace, i.pod_name) != SILENT_AGENT_POD],
            overview.deployments,
            total_pods=overview.total_pods,
            reported_at=c.last_telemetry_pushed_at,
            no_data_now=overview.overall_status in NO_DATA_NOW,
            is_demo=bool(c.is_mock),
        ))
    return fleet_context(clusters)


@router.post("/copilot/chat")
async def copilot_conversational_chat(
    body: CopilotChatRequestBody,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Processes multi-turn conversational SRE inquiries using the customer's connected LLM or the built-in fleet copilot."""
    from app.services.ai_gateway import call_copilot_chat

    story = await run_in_threadpool(incident_story, db, body.incident_id, user, stored_overview) if body.incident_id else None
    live_ctx = await run_in_threadpool(_build_fleet_context_sync, db, user)
    fleet_ctx = live_ctx if live_ctx["total_clusters"] or not body.fleet_context else context_from_browser(body.fleet_context)

    msgs = [{"role": m.role, "content": m.content} for m in body.messages[-20:]]
    if story is None:
        return await call_copilot_chat(messages=msgs, fleet_context=fleet_ctx, db=db, org_id=user.org_id)

    question = msgs[-1]["content"]
    msgs[-1] = {"role": "user", "content": question_about(story, question)}
    answer = await call_copilot_chat(messages=msgs, fleet_context=fleet_ctx, db=db, org_id=user.org_id)
    # Without a model the general built-in answer goes by keywords and the whole fleet: this one knows the incident.
    return built_in_answer(story, question) if answer.get("provider") == BUILT_IN_ANSWERS else answer


@router.get("/copilot/learning-stats")
def get_ai_learning_statistics(db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    """Returns episodic memory statistics and reinforcement accuracy scores."""
    from app.services.ai_learning import get_learning_memory_stats

    return get_learning_memory_stats(db, org_id=getattr(user, "org_id", None))


@router.get("/audit-logs")
def list_audit_logs(
    action: Optional[str] = None,
    limit: int = 100,
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """One page of the organization's audit log, the newest entry first. `total` is how many entries match, `actions` every
    action the log has, whatever the filter."""
    target_org = user.org_id
    query = org_audit_rows_query(db, target_org)
    if action:
        query = query.filter(AuditLogDB.action == action)
    rows = query.order_by(AuditLogDB.created_at.desc(), AuditLogDB.id.desc()).offset(offset).limit(min(max(limit, 1), 500)).all()
    actions = org_audit_rows_query(db, target_org).with_entities(AuditLogDB.action).distinct().order_by(AuditLogDB.action).all()
    return {
        "org_id": target_org,
        "count": len(rows),
        "total": query.count(),
        "actions": [name for (name,) in actions],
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
    full: bool = Query(False, description="Re-hash every record instead of checking from the signed checkpoint."),
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Verifies the SHA-256 hash chain of the organization's audit log: from its signed checkpoint (`mode`
    "incremental"), or every record (`mode` "full") with `full=true` or when there is no valid checkpoint."""
    from app.services.audit_anchor import verify_audit_chain

    return verify_audit_chain(db, user.org_id, full=full)


@router.get("/audit-logs/anchor")
def get_audit_chain_anchor(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Returns a signed snapshot of the org's audit chain head. Store it outside ZELQORA to detect later truncation."""
    from app.services.audit_anchor import build_audit_anchor

    return build_audit_anchor(db, user.org_id)


@router.post("/audit-logs/verify-anchor")
def verify_audit_chain_anchor(
    anchor: dict = Body(...),
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Checks a previously exported anchor: the chain must still contain every record up to the anchored head."""
    from app.services.audit_anchor import verify_audit_anchor

    return verify_audit_anchor(db, user.org_id, anchor)


REPORT_WINDOW_DAYS = 30
REPORT_METHODOLOGY = (
    "Incident-free time is the share of the last 30 days (or since a cluster was added) with no open pod incident; "
    "overlapping incidents count once. It measures pod-level incidents, not service availability, so it is not an SLA. "
    "MTTR is the mean measured time from detection to resolution. Incidents without usable timestamps are excluded "
    "and counted as unmeasured. Idle cost is an estimate of current over-provisioning, not realised savings; it counts "
    "only namespaces whose usage metrics-server measured, and the others are listed as unmeasured."
)


# The states of a cluster whose last report still holds.
_REPORTING = ("Healthy", "Warning", "Critical")


def _incidents_per_day(incidents: list[IncidentDB], first_cluster: Optional[datetime], now: datetime) -> list[dict[str, Any]]:
    """How many incidents were detected and how many ended on each of the last 30 days (UTC), the oldest day first.

    Null before the first cluster was added: nothing was watched then, which isn't the same as no incidents."""
    detected = Counter(dt.date() for i in incidents if (dt := parse_incident_dt(i.created_at)))
    resolved = Counter(dt.date() for i in incidents if i.status == "RESOLVED" and (dt := parse_incident_dt(i.resolved_at)))
    days = [now.date() - timedelta(days=n) for n in range(REPORT_WINDOW_DAYS - 1, -1, -1)]
    watched_from = first_cluster.date() if first_cluster else None
    return [
        {"date": day.isoformat(), "detected": detected[day] if watched else None, "resolved": resolved[day] if watched else None}
        for day in days
        for watched in [watched_from is not None and (day >= watched_from or detected[day] > 0)]
    ]


def _mean(values: list[float], ndigits: int) -> Optional[float]:
    return round(sum(values) / len(values), ndigits) if values else None


def _idle_cost(row: dict[str, Any]) -> str:
    return f"${row['idle_cost_detected_usd']:,.2f}/mo" if row["idle_cost_measured"] else "Not measured"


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
    covers_all = allowed_clusters(user) is None
    total_clusters = len(clusters)
    cluster_ids = [c.id for c in clusters]

    incidents_by_cluster: dict[str, list[IncidentDB]] = {}
    finished_actions: list[RemediationActionDB] = []
    if cluster_ids:
        for inc in db.query(IncidentDB).filter(IncidentDB.cluster_id.in_(cluster_ids)).all():
            incidents_by_cluster.setdefault(inc.cluster_id, []).append(inc)
        for act in (
            db.query(RemediationActionDB)
            .filter(RemediationActionDB.cluster_id.in_(cluster_ids), RemediationActionDB.status.in_(["COMPLETED", "FAILED", "REGRESSED"]))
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
    unmeasured_namespaces = 0
    for c in clusters:
        c_incs = incidents_in_window(incidents_by_cluster.get(c.id, []), window_start)
        all_window_incidents.extend(c_incs)
        c_stats = compute_incident_mttr_and_uptime(c_incs, window_days=REPORT_WINDOW_DAYS, observed_since=c.created_at, now=now)

        if c.overall_status not in _REPORTING or not (c.raw_telemetry_json or c.is_mock):
            # No current telemetry (it stopped reporting, can't be reached or never reported): neither figure can be measured, so report them as unknown rather than 0 or 100.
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
        c_unmeasured = len(radar.get("unmeasured_namespaces") or [])
        unmeasured_namespaces += c_unmeasured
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
            "incidents_unmeasured": c_stats["unmeasured_count"],
            "mean_time_to_remediation_mttr": c_stats["mttr_str"],
            "mean_time_to_recover_seconds": c_stats["avg_mttr_sec"],
            "remediations_completed": sum(1 for a in c_actions if a.status == "COMPLETED"),
            "remediations_failed": sum(1 for a in c_actions if a.status in ("FAILED", "REGRESSED")),
            "idle_cost_detected_usd": idle_cost,
            "idle_cost_unmeasured_namespaces": c_unmeasured,
            # Without a measured namespace, no idle cost found means that nothing was checked.
            "idle_cost_measured": idle_cost > 0 or radar.get("measured_namespaces", 0) > 0,
            "is_mock": c.is_mock,
        })

    fleet_stats = compute_incident_mttr_and_uptime(all_window_incidents, window_days=REPORT_WINDOW_DAYS, now=now)
    completed = sum(1 for a in finished_actions if a.status == "COMPLETED")
    failed = sum(1 for a in finished_actions if a.status in ("FAILED", "REGRESSED"))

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
            {"namespace": "fleet", "action": "Connect a cluster, or add a demo cluster to look around"},
        ]

    report_data = {
        "report_id": f"ZELQORA-EXEC-RPT-{now.strftime('%Y%m%d')}",
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S UTC"),
        "window_days": REPORT_WINDOW_DAYS,
        "window_start": window_start.isoformat(),
        "methodology": REPORT_METHODOLOGY,
        "covers_all_clusters": covers_all,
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
            "mean_time_to_recover_seconds": fleet_stats["avg_mttr_sec"],
            "idle_cost_detected_usd": round(total_idle_cost, 2),
            "idle_cost_unmeasured_namespaces": unmeasured_namespaces,
            "security_compliance_score_pct": sec_score,
        },
        "incidents_per_day": _incidents_per_day(
            [inc for incs in incidents_by_cluster.values() for inc in incs],
            min((created for c in clusters if (created := parse_incident_dt(c.created_at))), default=None),
            now,
        ),
        "clusters_breakdown": clusters_breakdown,
        "top_cost_saving_recommendations": recommendations,
    }

    if format.lower() == "markdown":
        summary = report_data["executive_summary"]
        if clusters_breakdown:
            table_rows = [
                f"| `{item['cluster_name']}` | {item['provider']} | {_fmt(item['incident_free_pct'], '%')} | "
                f"{_fmt(item['health_score'], '/100')} | {item['incidents_resolved']} | {item['remediations_completed']} | "
                f"{_idle_cost(item)} |"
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
            rec_text = "1. Connect a cluster, or add a demo cluster to look around."

        n_unmeasured = summary["idle_cost_unmeasured_namespaces"]
        unmeasured_note = (
            f" (not counted: {n_unmeasured} namespace{'s' if n_unmeasured != 1 else ''} without measured usage; install metrics-server)"
            if n_unmeasured
            else ""
        )
        measured_any = any(item["idle_cost_measured"] for item in clusters_breakdown)
        total_idle = f"${summary['idle_cost_detected_usd']:,.2f} USD/month" if measured_any else "Not measured"
        md_text = f"""# ZELQORA Fleet Report
**Report ID**: `{report_data["report_id"]}`
**Generated At**: `{report_data["generated_at"]}`
**Period**: last {REPORT_WINDOW_DAYS} days
**Fleet Scope**: {total_clusters} monitored Kubernetes clusters{"" if covers_all else " (only those an admin chose for the person who made this report, not the whole organization)"}

---

## Reliability Summary
* **Incident-free time**: **{_fmt(summary["incident_free_pct"], "%")}**
* **Fleet Health Score** (current ready nodes and failures): **{_fmt(summary["fleet_health_score_pct"], "%")}**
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
* **Idle cloud cost detected (estimate)**: **{total_idle}**{unmeasured_note}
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
    """Everything ZELQORA keeps about the organization, as one JSON file, without secrets and the metrics history. It is
    complete before the first byte is sent, so an error is an error and not half a file."""
    from app.services.backup_restore_service import write_organization_export

    file = tempfile.SpooledTemporaryFile(max_size=5 * 1024 * 1024, mode="w+", encoding="utf-8", newline="")
    try:
        write_organization_export(db, file, user=user, client_ip=get_client_ip(request))
        file.seek(0)
    except BaseException:
        file.close()
        raise
    return StreamingResponse(
        iter(lambda: file.read(256 * 1024), ""),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="zelqora-{user.org_id}.json"'},
        background=BackgroundTask(file.close),
    )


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


