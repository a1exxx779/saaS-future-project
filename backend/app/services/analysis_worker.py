"""Async AI analysis worker moving LLM calls off the HTTP request path.

Supports Redis queue (`zelqora:analysis:queue`) when REDIS_URL is configured, with an
in-process asyncio.Queue worker fallback so single-container deployments work seamlessly.

A job is one agent push's issues. Every push with issues queues one, so a slow or stopped worker falls behind: the
queue keeps at most ANALYSIS_QUEUE_MAX jobs (the oldest are dropped), a job older than ANALYSIS_JOB_MAX_AGE_SECONDS
is dropped unread, and a job acts only on pods the cluster still reports as failing. Newer pushes queue newer jobs
for what still fails (roadmap item 26, part D).
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.core.background_loop import BackgroundLoop
from app.core.cache import response_cache
from app.core.observability import background_span, metrics_registry, note_on_span, step_span, trace_carrier
from app.core.redis_breaker import redis_failed, redis_usable
from app.core.time_utils import parse_utc_datetime
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, utc_now_str
from app.services.ai_copilot import diagnose_pod_issue
from app.services.ai_diagnosis import NOT_FOR_THE_MODEL
from app.services.ai_gateway import call_custom_ai_copilot, is_custom_ai_ready
from app.services.ai_learning import enrich_deterministic_diagnosis_with_memory
from app.services.alerting import alert_for_incident, schedule_alerts
from app.services.fix_planner import plan_fix
from app.services.incident_list import last_diagnosis
from app.services.incidents import CERTIFICATES, ROUTES, namespace_of, pod_key, same_pod
from app.services.investigation_evidence import InvestigationBudget
from app.services.observability_context_service import (
    fetch_pod_observability_context,
    is_observability_context_enabled,
    with_observability,
)
from app.services.organizations import require_org_id
from app.services.remediation_policy import evaluate_and_queue_remediation, lock_cluster, record_incident_event
from app.services.runbooks import proposal_view, propose_runbook_for_issue
from app.services.stale_fixes import reported_revisions, target_revision_for
from app.services.workload_owner import owner_of, remember_owner

logger = logging.getLogger("analysis_worker")

# Problems no AI model is asked about. Why a Service leads to no pod, or a route to no Service, or when a certificate
# expires is known exactly, and the cause can change while the incident stays open.
NOT_ASKED = NOT_FOR_THE_MODEL | {"ServiceWithoutPods", *ROUTES, *CERTIFICATES}

_DIAGNOSIS_CACHE: dict[str, dict[str, Any]] = {}
ANALYSIS_QUEUE_KEY = "zelqora:analysis:queue"
DIAG_CACHE_PREFIX = "zelqora:diag:"
ANALYSIS_QUEUE_MAX = 1000
ANALYSIS_JOB_MAX_AGE_SECONDS = 300


def _positive_int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning("%s=%r is not a whole number; using %d", name, raw, default)
        return default
    if value < 1:
        logger.warning("%s=%r must be at least 1; using %d", name, raw, default)
        return default
    return value


def analysis_queue_max() -> int:
    return _positive_int_env("ANALYSIS_QUEUE_MAX", ANALYSIS_QUEUE_MAX)


def analysis_job_max_age_seconds() -> int:
    return _positive_int_env("ANALYSIS_JOB_MAX_AGE_SECONDS", ANALYSIS_JOB_MAX_AGE_SECONDS)


def analysis_job_age_seconds(job: dict[str, Any], now: Optional[datetime] = None) -> Optional[float]:
    """How long ago the push behind this job arrived, or None for a job without the time (queued by an older API)."""
    try:
        pushed = parse_utc_datetime(job.get("pushed_at")) if job.get("pushed_at") else None
    except (ValueError, TypeError):
        pushed = None
    if pushed is None:
        return None
    return ((now or datetime.now(timezone.utc)) - pushed).total_seconds()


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


def job_run(issue: dict[str, Any]) -> str:
    """Which run of a job an issue is about, and whether Kubernetes still tries it; empty for a pod. All runs share the
    name of the job and no restart count, and each can fail for a cause of its own."""
    job = issue.get("job")
    if not isinstance(job, dict) or not job.get("name"):
        return ""
    return f"{job['name']}{' (trying)' if job.get('still_trying') else ''}"


def build_diag_cache_key(
    cluster_id: str, pod_name: str, status: str, restart_count: int, namespace: Optional[str] = None, run: str = ""
) -> str:
    bucket = compute_restart_bucket(restart_count)
    # With the namespace: two namespaces' `redis-0` have different logs and causes.
    return f"{cluster_id}:{namespace_of(namespace)}/{pod_name}:{status}:{bucket}{f':{run}' if run else ''}"


def get_cached_diagnosis(
    cluster_id: str, pod_name: str, status: str, restart_count: int, namespace: Optional[str] = None, run: str = ""
) -> Optional[dict[str, Any]]:
    key = build_diag_cache_key(cluster_id, pod_name, status, restart_count, namespace, run)
    cached = _DIAGNOSIS_CACHE.get(key)
    if cached:
        return cached
    if settings.REDIS_URL and redis_usable():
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
            redis_failed("diagnosis cache", exc)
    return None


def set_cached_diagnosis(
    cluster_id: str, pod_name: str, status: str, restart_count: int, diag: dict[str, Any], namespace: Optional[str] = None,
    run: str = "",
):
    key = build_diag_cache_key(cluster_id, pod_name, status, restart_count, namespace, run)
    _DIAGNOSIS_CACHE[key] = diag
    if settings.REDIS_URL and redis_usable():
        try:
            import redis

            client = redis.from_url(settings.REDIS_URL, socket_connect_timeout=1.0, socket_timeout=1.0)
            client.setex(f"{DIAG_CACHE_PREFIX}{key}", 600, json.dumps(diag))
            client.close()
        except Exception as exc:
            logger.warning("Redis diagnosis cache set failed (%s); kept in memory only", exc)
            redis_failed("diagnosis cache", exc)


def apply_diagnosis_to_issue(
    iss_dict: dict[str, Any], diag: dict[str, Any], deployments: Optional[list[Any]] = None
) -> dict[str, Any]:
    """Stores a diagnosis on an issue. The fix comes from the fix planner, never from the diagnosis.

    An LLM diagnosis explains the cause in more depth, but its output is untrusted (its prompt includes workload logs)
    and it can name a fix that doesn't match the error, so the action, fix text and command are the planner's.
    """
    if isinstance(diag.get("root_cause"), str):
        # Some models escape quotes twice, which shows as \"name\".
        diag["root_cause"] = diag["root_cause"].replace('\\"', '"')
    plan = plan_fix(iss_dict, deployments or [])
    iss_dict["fix_plan"] = plan
    # The built-in diagnosis is the plan's own problem, perhaps of an earlier report: how full a volume was, for example.
    built_in = str(diag.get("ai_provider") or "").startswith("Built-in")
    iss_dict["root_cause"] = plan["problem"] if built_in else diag.get("root_cause") or plan["problem"]
    iss_dict["action_type"] = plan["action"]
    iss_dict["suggested_action"] = plan["fix"]
    iss_dict["kubectl_fix_cmd"] = plan["command"]
    iss_dict["blast_radius"] = []
    iss_dict["confidence_score"] = diag.get("confidence_score", 0.92)
    iss_dict["ai_provider"] = diag.get("ai_provider")
    iss_dict["ai_checks"] = diag.get("checks")  # what an AI investigation looked up; None for any other diagnosis
    return iss_dict


async def process_analysis_job(job: dict[str, Any], db: Optional[Session] = None) -> dict[str, Any]:
    """Runs LLM/SRE diagnosis for queued telemetry issues, caches results, and applies remediation policy."""
    org_id = require_org_id(job.get("org_id"))  # before opening a session, so a bad job can't leak one
    age = analysis_job_age_seconds(job)
    max_age = analysis_job_max_age_seconds()
    if age is not None and age > max_age:
        # Its fixes would be for telemetry minutes old: a newer push has queued a job for what still fails.
        logger.warning("Dropped an analysis job for %s queued %.0f s ago (over %d s)", job.get("cluster_id"), age, max_age)
        metrics_registry.inc_error("analysis_stale_job")
        return {"cluster_id": job.get("cluster_id"), "diagnosed_count": 0, "queued_actions": [], "skipped": "stale"}
    own_db = db is None
    if own_db:
        db = SessionLocal()

    cluster_id = job["cluster_id"]
    cluster_name = job.get("cluster_name", cluster_id)
    issues = job.get("issues", [])
    deployments = job.get("deployments") or []
    revisions = reported_revisions(deployments, job.get("workload_revisions"))
    diagnosed_count = 0
    queued_actions: list[dict[str, Any]] = []
    new_alerts: list = []  # incidents this job opened; alerted after the commit

    try:
        cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
        still_failing = _reported_pods(cluster)
        enriched_by_pod: dict[tuple[str, Optional[str]], dict[str, Any]] = {}
        investigations = InvestigationBudget()
        for raw_iss in issues:
            iss_dict = dict(raw_iss)
            p_name = iss_dict.get("pod_name")
            if not p_name:
                continue
            p_ns = namespace_of(iss_dict.get("namespace"))
            if still_failing is not None and pod_key(p_ns, p_name) not in still_failing:
                continue  # recovered since this push: no diagnosis, no incident, no fix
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

            diag = get_cached_diagnosis(cluster_id, p_name, p_status, p_restarts, p_ns, job_run(iss_dict))
            obs_ctx: Optional[dict[str, Any]] = None
            if not diag and is_observability_context_enabled(org_id=org_id):
                with step_span("logs and metrics of the pod"):
                    obs_ctx = await fetch_pod_observability_context(
                        org_id=org_id,
                        namespace=p_ns,
                        pod_name=p_name,
                    )

            if not diag and p_status not in NOT_ASKED and is_custom_ai_ready(org_id=org_id):
                try:
                    with step_span("AI diagnosis"):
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
                            lookups=investigations.lookups_for(
                                db, org_id=org_id, cluster=cluster, namespace=p_ns, pod_name=p_name
                            ),
                            reported=iss_dict,
                        )
                except Exception as exc:
                    logger.warning(f"Async AI copilot call failed for {cluster_id}/{p_name}: {exc}")
                    diag = None

            if not diag:
                known_logs, known_events = with_observability(p_logs, p_events, obs_ctx)
                diag = diagnose_pod_issue(
                    pod_name=p_name,
                    namespace=p_ns,
                    status=p_status,
                    last_reason=p_reason,
                    message=p_msg,
                    container_name=p_container,
                    log_tail=known_logs,
                    recent_events=known_events,
                    deployments=deployments,
                    restart_count=p_restarts,
                    image=iss_dict.get("image"),
                    deployment_revision=iss_dict.get("deployment_revision"),
                    reported=iss_dict,
                )
                enrich_deterministic_diagnosis_with_memory(db, diag, p_status, p_reason, p_msg, org_id=org_id)

            apply_diagnosis_to_issue(iss_dict, diag, deployments)
            set_cached_diagnosis(cluster_id, p_name, p_status, p_restarts, diag, p_ns, job_run(iss_dict))
            diagnosed_count += 1

            # Ensure incident exists and has root cause. Read, then opened if missing: one request at a time per cluster
            # (PostgreSQL), released by the commit after this pod.
            lock_cluster(db, cluster_id)
            inc = (
                db.query(IncidentDB)
                .filter(IncidentDB.cluster_id == cluster_id, same_pod(p_ns, p_name), IncidentDB.status == "ACTIVE")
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
                remember_owner(inc, owner_of(iss_dict))
                db.add(inc)
                db.flush()
                new_alerts.append(alert_for_incident(inc, p_restarts))
            elif "[AI Root Cause:" not in (inc.message or ""):
                inc.message = f"{p_msg} [AI Root Cause: {diag.get('root_cause')}]"

            details = f"provider={diag.get('ai_provider')}, action={iss_dict['action_type']}, root_cause={diag.get('root_cause')}" + (
                f", looked up: {'; '.join(diag['checks'])}" if diag.get("checks") else ""
            )
            # Every report of a pod still failing comes through here: only a new diagnosis is news.
            if details != last_diagnosis(db, inc.id):
                record_incident_event(
                    db,
                    incident_id=inc.id,
                    cluster_id=cluster_id,
                    org_id=org_id,
                    pod_name=p_name,
                    namespace=p_ns,
                    event_type="DIAGNOSED",
                    details=details,
                )

            # A runbook the organization linked to this error type is proposed, for approval, in place of the
            # built-in fix. Otherwise the per-cluster remediation policy decides (nothing to queue when no
            # automatic fix would help).
            pol_res = propose_runbook_for_issue(
                db,
                cluster_id=cluster_id,
                org_id=org_id,
                pod_name=p_name,
                namespace=p_ns,
                plan_kind=(iss_dict.get("fix_plan") or {}).get("kind"),
                instead_of=iss_dict["action_type"],
                reason=diag.get("root_cause") or p_msg,
                owner=owner_of(iss_dict),
                target_revision=target_revision_for(
                    "runbook", p_ns, p_name, iss_dict.get("deployment_revision"), revisions,
                    owner_kind=iss_dict.get("owner_kind"), owner_name=iss_dict.get("owner_name"),
                ),
            )
            if pol_res is not None:
                iss_dict["runbook_proposal"] = proposal_view(pol_res)
            else:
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
                        iss_dict["action_type"], p_ns, p_name, iss_dict.get("deployment_revision"), revisions,
                        owner_kind=iss_dict.get("owner_kind"), owner_name=iss_dict.get("owner_name"),
                    ),
                    owner=owner_of(iss_dict),
                    rollback_to=iss_dict["fix_plan"]["rollback_to"],
                    rollback_change=iss_dict["fix_plan"]["rollback_change"],
                    needs_approval=iss_dict["fix_plan"]["needs_approval"],
                    target_size=iss_dict["fix_plan"]["target_size"],
                    planned_command=iss_dict["fix_plan"]["command"],
                ) if iss_dict["action_type"] else {"queued": False, "status": "NO_AUTOMATIC_FIX"}
            if pol_res.get("throttled"):
                iss_dict["auto_heal_throttled"] = True
                base_sug = iss_dict.get("suggested_action") or ""
                if "Cooldown Active" not in base_sug and "policy limit" not in base_sug:
                    iss_dict["suggested_action"] = f"{base_sug} [{pol_res.get('reason')}]".strip()
            else:
                iss_dict["auto_heal_throttled"] = False
                if pol_res.get("queued") or pol_res.get("pending_approval"):
                    queued_actions.append(pol_res)
            # Queueing locks the cluster's fix queue until commit (PostgreSQL): committed here, before the next pod's
            # AI call, so pushes from the cluster aren't held up for the whole analysis.
            db.commit()

            enriched_by_pod[pod_key(p_ns, p_name)] = iss_dict

        # Update stored cluster telemetry JSON with enriched diagnoses
        if cluster and cluster.raw_telemetry_json and enriched_by_pod:
            try:
                raw_obj = json.loads(cluster.raw_telemetry_json)
                existing_issues = (raw_obj.get("issues") or [])
                if isinstance(existing_issues, list):
                    raw_obj["issues"] = [
                        enriched_by_pod.get(pod_key(i.get("namespace"), i.get("pod_name")), i) if isinstance(i, dict) else i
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
        metrics_registry.inc_error("analysis_job")
        db.rollback()
        return {"cluster_id": cluster_id, "diagnosed_count": 0, "queued_actions": [], "error": str(exc)}
    finally:
        if own_db:
            db.close()


async def _run_queued_job(job: dict[str, Any]) -> None:
    """One job of the queue; when tracing is on, a part of the trace of the push that queued it."""
    with background_span("analysis job", queued_in=job.get("trace") or {}):
        waited = analysis_job_age_seconds(job)
        note_on_span(
            cluster_id=job.get("cluster_id"),
            issues=len(job.get("issues") or []),
            waited_seconds=None if waited is None else round(waited, 3),
        )
        result = await process_analysis_job(job)
        note_on_span(
            diagnosed=result.get("diagnosed_count"), fixes=len(result.get("queued_actions") or []), skipped=result.get("skipped")
        )


def _reported_pods(cluster: Optional[ClusterDB]) -> Optional[set[tuple[str, Optional[str]]]]:
    """The pods the cluster's latest stored telemetry reports as failing, or None when unknown."""
    if cluster is None or not cluster.raw_telemetry_json:
        return None
    try:
        issues = (json.loads(cluster.raw_telemetry_json) or {}).get("issues")
    except (ValueError, TypeError, AttributeError):
        return None
    if not isinstance(issues, list):
        return None
    return {pod_key(i.get("namespace"), i.get("pod_name")) for i in issues if isinstance(i, dict)}


class AnalysisWorker:
    """Background worker consuming telemetry analysis jobs from Redis or local asyncio.Queue."""

    def __init__(self):
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._task: Optional[asyncio.Task] = None
        self._running = False
        # A job reads and writes the database throughout: on the server's loop it would hold up every request.
        self._jobs = BackgroundLoop("analysis")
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
        self._jobs.start()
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
        await self._jobs.stop()
        if self._redis:
            try:
                await self._redis.close()
            except Exception as exc:
                logger.warning("Failed to close the analysis queue's Redis connection: %s", exc)
            self._redis = None

    async def enqueue(self, job: dict[str, Any]) -> str:
        """Enqueues a telemetry analysis job to Redis (if configured) or local asyncio.Queue. Either keeps at most
        ANALYSIS_QUEUE_MAX jobs: past that, the oldest are dropped (counted as `analysis_queue_full`)."""
        job.setdefault("pushed_at", datetime.now(timezone.utc).isoformat())
        carrier = trace_carrier()
        if carrier:
            job["trace"] = carrier
        limit = analysis_queue_max()
        if settings.REDIS_URL and redis_usable():
            try:
                import redis.asyncio as aioredis

                if not self._redis:
                    self._redis = aioredis.from_url(settings.REDIS_URL, socket_connect_timeout=1.0, socket_timeout=1.0)
                length = await self._redis.lpush(ANALYSIS_QUEUE_KEY, json.dumps(job))
                if isinstance(length, int) and length > limit:
                    # Workers take jobs from the tail (oldest first): keep the newest `limit`.
                    await self._redis.ltrim(ANALYSIS_QUEUE_KEY, 0, limit - 1)
                    logger.warning("Analysis queue over %d jobs: dropped the %d oldest", limit, length - limit)
                    metrics_registry.inc_error("analysis_queue_full")
                return "redis"
            except Exception as exc:
                logger.warning("Redis unreachable, analysing this telemetry in this process instead: %s", exc)
                redis_failed("analysis queue", exc)

        dropped = 0
        while self._queue.qsize() >= limit:
            self._queue.get_nowait()
            self._queue.task_done()
            dropped += 1
        if dropped:
            logger.warning("Analysis queue over %d jobs: dropped the %d oldest", limit, dropped)
            metrics_registry.inc_error("analysis_queue_full")
        self._queue.put_nowait(job)
        return "asyncio"

    async def _worker_loop(self):
        while self._running:
            try:
                job = None
                if settings.REDIS_URL and self._consume_shared_queue and redis_usable():
                    try:
                        import redis.asyncio as aioredis

                        if not self._redis:
                            self._redis = aioredis.from_url(settings.REDIS_URL, socket_connect_timeout=1.0, socket_timeout=1.0)
                        item = await self._redis.rpop(ANALYSIS_QUEUE_KEY)
                        if item:
                            raw = item.decode("utf-8") if isinstance(item, bytes) else item
                            job = json.loads(raw)
                    except Exception as exc:
                        redis_failed("analysis queue", exc)
                        job = None

                if job is None:
                    try:
                        job = await asyncio.wait_for(self._queue.get(), timeout=1.0)
                    except asyncio.TimeoutError:
                        continue

                if job:
                    await self._jobs.run(_run_queued_job(job))
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning(f"Analysis worker loop error: {exc}")
                metrics_registry.inc_error("analysis_job")
                await asyncio.sleep(0.5)


analysis_worker = AnalysisWorker()
