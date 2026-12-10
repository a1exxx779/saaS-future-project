"""Async AI analysis worker moving LLM calls off the HTTP request path.

Supports Redis queue (`zelqora:analysis:queue`) when REDIS_URL is configured, with an
in-process asyncio.Queue worker fallback so single-container deployments work seamlessly.
"""

import asyncio
import json
import logging
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.core.cache import response_cache
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, utc_now_str
from app.services.ai_copilot import diagnose_pod_issue
from app.services.ai_gateway import call_custom_ai_copilot, is_custom_ai_ready
from app.services.ai_learning import enrich_deterministic_diagnosis_with_memory
from app.services.alerting import alert_for_incident, schedule_alerts
from app.services.fix_planner import plan_fix
from app.services.observability_context_service import (
    fetch_pod_observability_context,
    is_observability_context_enabled,
)
from app.services.organizations import require_org_id
from app.services.remediation_policy import evaluate_and_queue_remediation, record_incident_event
from app.services.stale_fixes import target_revision_for

logger = logging.getLogger("analysis_worker")

_DIAGNOSIS_CACHE: dict[str, dict[str, Any]] = {}
ANALYSIS_QUEUE_KEY = "zelqora:analysis:queue"
DIAG_CACHE_PREFIX = "zelqora:diag:"


def compute_restart_bucket(restart_count: int) -> int:
    """Groups restart counts into buckets to avoid redundant LLM calls on every push."""
    count = max(0, int(restart_count or 0))
    if count == 0:
        return 0
    if count <= 3:
        return 1
    if count <= 10:
        return 4
    return 11


def build_diag_cache_key(cluster_id: str, pod_name: str, status: str, restart_count: int) -> str:
    bucket = compute_restart_bucket(restart_count)
    return f"{cluster_id}:{pod_name}:{status}:{bucket}"


def get_cached_diagnosis(cluster_id: str, pod_name: str, status: str, restart_count: int) -> Optional[dict[str, Any]]:
    key = build_diag_cache_key(cluster_id, pod_name, status, restart_count)
    cached = _DIAGNOSIS_CACHE.get(key)
    if cached:
        return cached
    if settings.REDIS_URL:
        try:
            import redis

            client = redis.from_url(settings.REDIS_URL, socket_connect_timeout=1.0, socket_timeout=1.0)
            raw = client.get(f"{DIAG_CACHE_PREFIX}{key}")
            client.close()
            if raw:
                parsed = json.loads(raw)
                _DIAGNOSIS_CACHE[key] = parsed
                return parsed
        except Exception as exc:
            logger.warning("Redis diagnosis cache get failed (%s); falling back to memory", exc)
    return None


def set_cached_diagnosis(cluster_id: str, pod_name: str, status: str, restart_count: int, diag: dict[str, Any]):
    key = build_diag_cache_key(cluster_id, pod_name, status, restart_count)
    _DIAGNOSIS_CACHE[key] = diag
    if settings.REDIS_URL:
        try:
            import redis

            client = redis.from_url(settings.REDIS_URL, socket_connect_timeout=1.0, socket_timeout=1.0)
            client.setex(f"{DIAG_CACHE_PREFIX}{key}", 600, json.dumps(diag))
            client.close()
        except Exception as exc:
            logger.warning("Redis diagnosis cache get failed (%s); falling back to memory", exc)


def apply_diagnosis_to_issue(
    iss_dict: dict[str, Any], diag: dict[str, Any], deployments: Optional[list[Any]] = None
) -> dict[str, Any]:
    """Stores a diagnosis on an issue. The fix comes from the fix planner, never from the diagnosis.

    An LLM diagnosis explains the cause in more depth, but its output is untrusted (its prompt includes workload logs)
    and it can name a fix that doesn't match the error, so the action, fix text and command are the planner's.
    """
    plan = plan_fix(iss_dict, deployments or [])
    iss_dict["fix_plan"] = plan
    iss_dict["root_cause"] = diag.get("root_cause") or plan["problem"]
    iss_dict["action_type"] = plan["action"]
    iss_dict["suggested_action"] = plan["fix"]
    iss_dict["kubectl_fix_cmd"] = plan["command"]
    iss_dict["blast_radius"] = []
    iss_dict["confidence_score"] = diag.get("confidence_score", 0.92)
    iss_dict["ai_provider"] = diag.get("ai_provider")
    return iss_dict


async def process_analysis_job(job: dict[str, Any], db: Optional[Session] = None) -> dict[str, Any]:
    """Runs LLM/SRE diagnosis for queued telemetry issues, caches results, and applies remediation policy."""
    org_id = require_org_id(job.get("org_id"))  # before opening a session, so a bad job can't leak one
    own_db = db is None
    if own_db:
        db = SessionLocal()

    cluster_id = job["cluster_id"]
    cluster_name = job.get("cluster_name", cluster_id)
    issues = job.get("issues", [])
    deployments = job.get("deployments") or []
    diagnosed_count = 0
    queued_actions: list[dict[str, Any]] = []
    new_alerts: list = []  # incidents this job opened; alerted after the commit

    try:
        enriched_by_pod: dict[str, dict[str, Any]] = {}
        for raw_iss in issues:
            iss_dict = dict(raw_iss)
            p_name = iss_dict.get("pod_name")
            if not p_name:
                continue
            p_ns = iss_dict.get("namespace", "default")
            p_status = iss_dict.get("status", "CrashLoopBackOff")
            p_msg = iss_dict.get("message") or f"Pod {p_name} entered status {p_status}"
            p_reason = iss_dict.get("last_reason")
            p_container = iss_dict.get("container_name")
            p_restarts = int(iss_dict.get("restart_count") or 0)
            p_logs = iss_dict.get("log_tail")
            p_events = list(iss_dict.get("recent_events") or [])
            current_mem_mb = iss_dict.get("memory_limit_mb")

            # Step 20.5: Feed recent tracked image/ConfigMap/revision diffs (scoped to namespace + exact workload) into AI context
            from app.services.change_tracking_service import base_workload_name

            p_base = base_workload_name(p_name)
            recent_changes = (
                db.query(IncidentEventDB)
                .filter(
                    IncidentEventDB.cluster_id == cluster_id,
                    IncidentEventDB.event_type == "CHANGE_TRACKED",
                    (IncidentEventDB.namespace == p_ns) | (IncidentEventDB.namespace.is_(None)),
                )
                .order_by(IncidentEventDB.ts.desc())
                .limit(10)
                .all()
            )
            matched_changes = 0
            for chg in recent_changes:
                if not chg.pod_name or chg.pod_name == p_name or chg.pod_name == p_base:
                    p_events.append(f"[Recent Change] {chg.details}")
                    matched_changes += 1
                    if matched_changes >= 3:
                        break

            diag = get_cached_diagnosis(cluster_id, p_name, p_status, p_restarts)
            obs_ctx: Optional[dict[str, Any]] = None
            if not diag and is_observability_context_enabled(org_id=org_id):
                obs_ctx = await fetch_pod_observability_context(
                    org_id=org_id,
                    namespace=p_ns,
                    pod_name=p_name,
                )
                for ann in obs_ctx.get("event_annotations") or []:
                    p_events.append(ann)
                loki_tail = obs_ctx.get("loki_log_tail") or ""
                if loki_tail:
                    p_logs = f"{p_logs}\n{loki_tail}".strip()[-2000:] if p_logs else loki_tail

            if not diag and is_custom_ai_ready(org_id=org_id):
                try:
                    diag = await call_custom_ai_copilot(
                        pod_name=p_name,
                        namespace=p_ns,
                        status=p_status,
                        last_reason=p_reason,
                        message=p_msg,
                        container_name=p_container,
                        log_tail=p_logs,
                        recent_events=p_events,
                        restart_count=p_restarts,
                        org_id=org_id,
                        observability_context=obs_ctx,
                    )
                except Exception as exc:
                    logger.warning(f"Async AI copilot call failed for {cluster_id}/{p_name}: {exc}")
                    diag = None

            if not diag:
                diag = diagnose_pod_issue(
                    pod_name=p_name,
                    namespace=p_ns,
                    status=p_status,
                    last_reason=p_reason,
                    message=p_msg,
                    container_name=p_container,
                    log_tail=p_logs,
                    recent_events=p_events,
                    deployments=deployments,
                    restart_count=p_restarts,
                    image=iss_dict.get("image"),
                    deployment_revision=iss_dict.get("deployment_revision"),
                )
                enrich_deterministic_diagnosis_with_memory(db, diag, p_status, p_reason, p_msg, org_id=org_id)

            set_cached_diagnosis(cluster_id, p_name, p_status, p_restarts, diag)
            apply_diagnosis_to_issue(iss_dict, diag, deployments)
            diagnosed_count += 1

            # Ensure incident exists and has root cause
            inc = (
                db.query(IncidentDB)
                .filter(IncidentDB.cluster_id == cluster_id, IncidentDB.pod_name == p_name, IncidentDB.status == "ACTIVE")
                .first()
            )
            if not inc:
                inc = IncidentDB(
                    cluster_id=cluster_id,
                    org_id=org_id,
                    cluster_name=cluster_name,
                    issue_type=p_status,
                    namespace=p_ns,
                    pod_name=p_name,
                    severity="CRITICAL" if p_status in ["CrashLoopBackOff", "OOMKilled"] else "WARNING",
                    message=f"{p_msg} [AI Root Cause: {diag.get('root_cause')}]",
                    status="ACTIVE",
                    created_at=utc_now_str(),
                )
                db.add(inc)
                db.flush()
                new_alerts.append(alert_for_incident(inc, p_restarts))
            elif "[AI Root Cause:" not in (inc.message or ""):
                inc.message = f"{p_msg} [AI Root Cause: {diag.get('root_cause')}]"

            record_incident_event(
                db,
                incident_id=inc.id,
                cluster_id=cluster_id,
                org_id=org_id,
                pod_name=p_name,
                namespace=p_ns,
                event_type="DIAGNOSED",
                details=f"provider={diag.get('ai_provider')}, action={iss_dict['action_type']}, root_cause={diag.get('root_cause')}",
            )

            # Evaluate per-cluster remediation policy (nothing to queue when no automatic fix would help)
            pol_res = evaluate_and_queue_remediation(
                db=db,
                cluster_id=cluster_id,
                org_id=org_id,
                pod_name=p_name,
                namespace=p_ns,
                action_type=iss_dict["action_type"],
                reason=diag.get("root_cause") or p_msg,
                current_memory_mb=current_mem_mb,
                respect_ai_toggle=True,
                target_revision=target_revision_for(
                    iss_dict["action_type"], p_ns, p_name, iss_dict.get("deployment_revision"), deployments
                ),
            ) if iss_dict["action_type"] else {"queued": False, "status": "NO_AUTOMATIC_FIX"}
            if pol_res.get("throttled"):
                iss_dict["auto_heal_throttled"] = True
                base_sug = iss_dict.get("suggested_action") or ""
                if "Cooldown Active" not in base_sug and "policy limit" not in base_sug:
                    iss_dict["suggested_action"] = f"{base_sug} [⚠️ {pol_res.get('reason')}]".strip()
            else:
                iss_dict["auto_heal_throttled"] = False
                if pol_res.get("queued") or pol_res.get("pending_approval"):
                    queued_actions.append(pol_res)

            enriched_by_pod[p_name] = iss_dict

        # Update stored cluster telemetry JSON with enriched diagnoses
        cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
        if cluster and cluster.raw_telemetry_json and enriched_by_pod:
            try:
                raw_obj = json.loads(cluster.raw_telemetry_json)
                existing_issues = (raw_obj.get("issues") or [])
                if isinstance(existing_issues, list):
                    raw_obj["issues"] = [
                        enriched_by_pod.get(i.get("pod_name"), i) if isinstance(i, dict) else i
                        for i in existing_issues
                    ]
                    cluster.raw_telemetry_json = json.dumps(raw_obj)
            except Exception as exc:
                logger.warning("Failed to update cluster raw_telemetry_json after analysis: %s", exc)

        db.commit()
        schedule_alerts(new_alerts)
        response_cache.invalidate_cluster(cluster_id, org_id)
        return {
            "cluster_id": cluster_id,
            "diagnosed_count": diagnosed_count,
            "queued_actions": queued_actions,
        }
    except Exception as exc:
        logger.error(f"Error processing analysis job for {cluster_id}: {exc}")
        db.rollback()
        return {"cluster_id": cluster_id, "diagnosed_count": 0, "queued_actions": [], "error": str(exc)}
    finally:
        if own_db:
            db.close()


class AnalysisWorker:
    """Background worker consuming telemetry analysis jobs from Redis or local asyncio.Queue."""

    def __init__(self):
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._redis = None
        # False in an API process (ZELQORA_ROLE=api): workers take the Redis queue's jobs, this process only runs
        # the jobs it had to keep in its local queue because Redis was unreachable.
        self._consume_shared_queue = True

    def is_running(self) -> bool:
        return self._running and self._task is not None and not self._task.done()

    async def start(self, consume_shared_queue: bool = True):
        if self._running:
            return
        self._consume_shared_queue = consume_shared_queue
        self._running = True
        self._task = asyncio.create_task(self._worker_loop())

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logger.warning("Analysis worker task raised on shutdown: %s", exc)
            self._task = None
        if self._redis:
            try:
                await self._redis.close()
            except Exception as exc:
                logger.warning("Failed to close the analysis queue's Redis connection: %s", exc)
            self._redis = None

    async def enqueue(self, job: dict[str, Any]) -> str:
        """Enqueues a telemetry analysis job to Redis (if configured) or local asyncio.Queue."""
        if settings.REDIS_URL:
            try:
                import redis.asyncio as aioredis

                if not self._redis:
                    self._redis = aioredis.from_url(settings.REDIS_URL, socket_connect_timeout=1.0, socket_timeout=1.0)
                await self._redis.lpush(ANALYSIS_QUEUE_KEY, json.dumps(job))
                return "redis"
            except Exception as exc:
                logger.warning("Redis unreachable, analysing this telemetry in this process instead: %s", exc)

        await self._queue.put(job)
        return "asyncio"

    async def _worker_loop(self):
        while self._running:
            try:
                job = None
                if settings.REDIS_URL and self._consume_shared_queue:
                    try:
                        import redis.asyncio as aioredis

                        if not self._redis:
                            self._redis = aioredis.from_url(settings.REDIS_URL, socket_connect_timeout=1.0, socket_timeout=1.0)
                        item = await self._redis.rpop(ANALYSIS_QUEUE_KEY)
                        if item:
                            raw = item.decode("utf-8") if isinstance(item, bytes) else item
                            job = json.loads(raw)
                    except Exception:
                        job = None

                if job is None:
                    try:
                        job = await asyncio.wait_for(self._queue.get(), timeout=1.0)
                    except asyncio.TimeoutError:
                        continue

                if job:
                    await process_analysis_job(job)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning(f"Analysis worker loop error: {exc}")
                await asyncio.sleep(0.5)


analysis_worker = AnalysisWorker()
