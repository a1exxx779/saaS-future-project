import asyncio
import hashlib
import json
import logging
import os
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, List, Literal, Optional, TypeVar

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value
from starlette.concurrency import run_in_threadpool

from app.api.auth import require_stream_user
from app.config import settings
from app.core.action_signing import ed25519_signature_fields
from app.core.cache import response_cache
from app.core.cluster_access import allowed_clusters, event_for
from app.core.observability import metrics_registry
from app.core.redis_breaker import redis_failed, redis_usable
from app.core.security import validate_k8s_name
from app.core.time_utils import parse_utc_datetime
from app.db.database import SessionLocal, get_db
from app.db.models import (
    ClusterDB,
    ClusterTokenDB,
    IncidentDB,
    RemediationActionDB,
    TelemetrySnapshotDB,
    UserDB,
    utc_now_str,
)
from app.services.agent_versions import MIN_ROLLBACK_TO_VERSION, MIN_RUNBOOK_VERSION, version_at_least
from app.services.ai_copilot import diagnose_pod_issue
from app.services.ai_learning import generate_error_signature, record_healing_feedback
from app.services.alerting import alert_for_incident, schedule_alerts
from app.services.analysis_worker import (
    analysis_worker,
    apply_diagnosis_to_issue,
    get_cached_diagnosis,
    job_run,
)
from app.services.audit import get_client_ip, record_audit_event
from app.services.change_tracking_service import (
    detect_and_record_telemetry_changes,
)
from app.services.cloud_provider import provider_label
from app.services.cluster_overview import SUMMARY_LISTS, live_cluster_data, overview_from_telemetry
from app.services.fix_planner import classify_agent_result, failure_family
from app.services.fix_pull_requests import ended_event, follow_pull_requests
from app.services.incidents import another_thing, namespace_of, pod_key, same_pod, what_fails, what_is_fixed
from app.services.metrics_trend import snapshot_due
from app.services.plans import require_room_for_clusters
from app.services.remediation_policy import (
    REPORT_PREFIX,
    claim_fix_status,
    evaluate_and_queue_remediation,
    is_action_throttled,
    lock_cluster,
    normalize_action_name,
    record_incident_event,
    restart_failed_at,
    restarts_that_failed,
    same_target,
)
from app.services.remediation_preview import dry_run_tasks, record_dry_run_result
from app.services.report_rhythm import remember_gap
from app.services.runbooks import parse_steps, proposal_view, propose_runbook_for_issue
from app.services.secret_masking import mask_issue, mask_text
from app.services.self_healing import reported_mb
from app.services.sessions import session_version
from app.services.stale_fixes import expire_stale_fixes, expired_event, reported_revisions, target_revision_for
from app.services.trivy_operator import TrivyOperatorSummary
from app.services.usage import drop_estimated_usage, usage_percent
from app.services.version_history import remember_versions
from app.services.workload_owner import owner_of, remember_owner, same_version, same_workload

router = APIRouter()


def is_auto_heal_throttled(
    db: Session,
    cluster_id: str,
    pod_name: str,
    namespace: str,
    max_attempts: int = 2,
    window_seconds: int = 600,
) -> bool:
    """Prevents infinite remediation loops by delegating to the policy throttle check."""
    throttled, _ = is_action_throttled(
        db,
        cluster_id=cluster_id,
        pod_name=pod_name,
        namespace=namespace,
        max_pod_attempts_10m=max_attempts,
    )
    return throttled


# Pydantic Schemas
class AgentPermissions(BaseModel):
    profile: Literal["readonly", "remediation", "remediation-namespaced"]
    namespaces: List[Annotated[str, StringConstraints(max_length=63)]] = Field(default_factory=list, max_length=500)


class TelemetryPushPayload(BaseModel):
    cluster_id: Optional[str] = None
    cluster_name: str
    agent_version: Optional[str] = "1.1.0"
    overall_status: str = "Healthy"
    total_nodes: int = 3
    ready_nodes: int = 3
    total_pods: int = 0
    problematic_pods_count: int = 0
    nodes: Optional[List[Any]] = Field(default=None, max_length=500)
    issues: Optional[List[Any]] = Field(default=None, max_length=1000)
    namespaces: Optional[List[Any]] = Field(default=None, max_length=500)
    workloads: Optional[List[Any]] = Field(default=None, max_length=2000)
    deployments: Optional[List[Any]] = Field(default=None, max_length=500)
    # The current version of each StatefulSet and DaemonSet (agent 1.14.0+): app.services.workload_owner.
    workload_revisions: Optional[List[Any]] = Field(default=None, max_length=1000)
    # The apps that ask for much more than they use (agent 1.29.0+): app.services.cheaper_requests.
    cheaper_requests: Optional[Any] = None
    # Where the cluster's nodes run (agent 1.14.0+): app.services.cloud_provider.
    cloud_provider: Optional[str] = None
    # Set by the server, never taken from the agent: app.services.version_history.
    versions_before: Optional[List[Any]] = None
    # Set by the server too: app.services.report_rhythm.
    report_gaps: Optional[List[Any]] = None
    configmaps: Optional[List[Any]] = Field(default=None, max_length=500)
    security_findings: Optional[List[Any]] = Field(default=None, max_length=2000)
    pvcs: Optional[List[Any]] = Field(default=None, max_length=1000)
    # What Trivy Operator found in the cluster, read by the agent (1.9.0+); absent from older agents.
    trivy_operator: Optional[TrivyOperatorSummary] = None
    # What the agent can't see in this cluster, and why (agent 1.19.0+).
    not_checked: Optional[List[Any]] = Field(default=None, max_length=20)
    # What the agent may change, from its Helm chart's RBAC profile (agent 1.4.0+); absent when unknown.
    permissions: Optional[AgentPermissions] = None


def _detect_and_record_telemetry_changes(
    db: Session,
    cluster: Optional[ClusterDB],
    payload: TelemetryPushPayload,
    cluster_id: str,
    org_id: str,
    now_iso: str,
) -> list[str]:
    """Detects image, Deployment revision, ConfigMap hash, and PodSpec template changes across consecutive telemetry pushes."""
    return detect_and_record_telemetry_changes(db, cluster, payload, cluster_id, org_id, now_iso)


class RemediationAckPayload(BaseModel):
    action_id: Optional[str] = None
    cluster_id: Optional[str] = None
    cluster_name: str = "Cluster"
    pod_name: str
    namespace: str = "default"
    action_type: str = "restart"
    status: str = "COMPLETED"
    verified: bool = True
    rolled_back: Optional[bool] = False
    post_heal_pod_status: Optional[str] = None
    verification_details: Optional[str] = None
    executed_command: Optional[str] = None
    stdout: Optional[str] = None
    stderr: Optional[str] = None


_ShortText = Annotated[str, StringConstraints(max_length=300)]


class DryRunResultPayload(BaseModel):
    """An agent's report on the dry run of a fix waiting for approval (agent 1.10.0+, v4 item 19)."""

    action_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    cluster_id: Optional[_ShortText] = None
    cluster_name: Optional[_ShortText] = None
    requested_at: Annotated[str, StringConstraints(max_length=64)]
    status: Literal["PASSED", "FAILED"]
    workload: Optional[_ShortText] = None
    container: Optional[_ShortText] = None
    memory_limit: Optional[Annotated[str, StringConstraints(max_length=32)]] = None
    # A fix has at most 2 commands; a runbook (agent 1.11.0+) up to 2 for each of its 10 steps.
    commands: List[Annotated[str, StringConstraints(max_length=1000)]] = Field(default_factory=list, max_length=20)
    details: Optional[Annotated[str, StringConstraints(max_length=4000)]] = None
    stderr: Optional[Annotated[str, StringConstraints(max_length=2000)]] = None


# The cross-process listener's check on its Redis connection (QA-028): after this long without anything from Redis
# it sends a PING, and after LIVE_EVENTS_SILENCE_SECONDS without an answer it reconnects. A connection that died
# without being closed (failover to a new address, a NAT or load balancer dropping it) otherwise waits forever.
LIVE_EVENTS_PING_SECONDS = 10.0
LIVE_EVENTS_SILENCE_SECONDS = 30.0
LIVE_EVENTS_READ_SECONDS = 1.0  # one read's wait: how often the listener looks at the time
_LIVE_EVENTS_PING = "zelqora-live-events"
T = TypeVar("T")


class RedisSilent(ConnectionError):
    """Nothing came from Redis on the live-event subscription for LIVE_EVENTS_SILENCE_SECONDS."""


# Real-Time Distributed SSE Event Broadcaster (In-Memory + Multi-Replica Redis Pub/Sub Adapter)
class EventBroadcaster:
    def __init__(self, redis_url: Optional[str] = None):
        self._listeners: set[asyncio.Queue] = set()
        self.redis_url = redis_url or getattr(settings, "REDIS_URL", None)
        self._redis_client = None
        self._channel_name = "zelqora:telemetry:events"
        self._listen_task = None
        self._is_closing = False
        # Event loop that owns the SSE listener queues; captured at startup so sync (threadpool) routes can publish
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._pending_tasks: set = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._listeners.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue):
        self._listeners.discard(q)

    async def start(self):
        """Captures the serving event loop and starts the background Redis listener task if a Redis URL is configured."""
        self._loop = asyncio.get_running_loop()
        self._is_closing = False
        if self.redis_url and not self._listen_task and not self._is_closing:
            self._listen_task = asyncio.create_task(self._start_listener())

    async def _start_listener(self):
        """Starts a background loop to consume Redis Pub/Sub and relay to local listeners with auto-reconnect."""
        if not self.redis_url:
            return

        import redis.asyncio as aioredis

        retry_delay = 1.0
        while not self._is_closing:
            pubsub = None
            try:
                if not self._redis_client:
                    self._redis_client = self._new_client(aioredis)

                pubsub = self._redis_client.pubsub()
                if asyncio.iscoroutine(pubsub):
                    pubsub = await pubsub
                await pubsub.subscribe(self._channel_name)
                retry_delay = 1.0
                await self._relay(pubsub)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                if not self._is_closing:
                    logging.getLogger(__name__).warning(
                        "Live events from other API processes stopped (%s); reconnecting in %.0f s", exc, retry_delay
                    )
                    await asyncio.sleep(retry_delay)
                    retry_delay = min(retry_delay * 2, 30.0)
            finally:
                if pubsub is not None:
                    try:
                        await pubsub.aclose()  # its connection, which a reconnect would otherwise leave open
                    except Exception as exc:
                        logging.getLogger(__name__).debug("Closing the live-event subscription failed: %s", exc)

    def _new_client(self, aioredis):
        # Bounded connects and replies: a publish to an unreachable Redis fails instead of waiting for TCP to give up.
        # The subscription reads with its own timeout (_relay), so these don't cut a quiet subscription short.
        return aioredis.from_url(self.redis_url, socket_connect_timeout=3, socket_timeout=5)

    async def _relay(self, pubsub) -> None:
        """Relays the channel's events to this process's listeners until Redis goes silent (RedisSilent) or the
        broadcaster closes. Each read waits at most LIVE_EVENTS_READ_SECONDS, so a dead connection is noticed (QA-028)."""
        loop = asyncio.get_running_loop()
        heard = pinged = loop.time()
        while not self._is_closing:
            message = await pubsub.get_message(timeout=LIVE_EVENTS_READ_SECONDS)
            now = loop.time()
            if message is not None:
                heard = now
                if isinstance(message, dict) and message.get("type") == "message":
                    data_val = message.get("data")
                    if isinstance(data_val, bytes):
                        data_val = data_val.decode("utf-8")
                    try:
                        event_data = json.loads(data_val)
                    except (TypeError, ValueError):
                        logging.getLogger(__name__).warning("Ignored a live event that isn't JSON")
                        continue
                    await self._fanout_local(event_data)
                continue
            if now - heard >= LIVE_EVENTS_SILENCE_SECONDS:
                raise RedisSilent(f"no answer from Redis for {LIVE_EVENTS_SILENCE_SECONDS:g} s")
            if now - heard >= LIVE_EVENTS_PING_SECONDS and now - pinged >= LIVE_EVENTS_PING_SECONDS:
                await pubsub.ping(_LIVE_EVENTS_PING)  # its pong is a message, so it counts as hearing from Redis
                pinged = now

    async def _fanout_local(self, event_data: dict):
        for q in list(self._listeners):
            try:
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    except Exception as exc:
                        logging.getLogger(__name__).debug("Failed to drop oldest SSE event from full queue: %s", exc)
                q.put_nowait(event_data)
            except Exception as exc:
                logging.getLogger(__name__).warning("Redis pubsub publish failed: %s", exc)
                metrics_registry.inc_error("telemetry_redis_pubsub")

    async def broadcast(self, event_data: dict):
        # An event that isn't JSON would end every listener's stream and count as a Redis failure.
        try:
            message = json.dumps(event_data)
        except (TypeError, ValueError) as exc:
            logging.getLogger(__name__).error("Live event %s can't be sent: %s", event_data.get("event"), exc)
            metrics_registry.inc_error("telemetry_broadcast")
            return

        # 1. Immediate sub-millisecond local fanout
        await self._fanout_local(event_data)

        # 2. Distributed cross-pod fanout if Redis Pub/Sub is configured
        if self.redis_url and not self._is_closing and redis_usable():
            try:
                import redis.asyncio as aioredis

                if not self._redis_client:
                    self._redis_client = self._new_client(aioredis)
                    await self.start()
                await self._redis_client.publish(self._channel_name, message)
            except Exception as exc:
                logging.getLogger(__name__).warning("Redis pubsub publish failed: %s", exc)
                metrics_registry.inc_error("telemetry_redis_pubsub")
                redis_failed("live events", exc)

    def publish_nowait(self, event_data: dict) -> bool:
        """Schedules a broadcast without awaiting it, from the event loop, a sync route's worker thread or the analysis
        worker's own loop.

        Sync FastAPI routes run in a threadpool with no event loop, so asyncio.get_event_loop() raises there and
        events were silently dropped. Hand the coroutine to the captured serving loop instead (asyncio.Queue is
        not thread-safe, so the fan-out must run on that loop). Returns False if no loop is available.
        """
        try:
            try:
                running = asyncio.get_running_loop()
            except RuntimeError:
                running = None

            loop = self._loop
            serving = loop is not None and loop.is_running()
            if running is not None and (running is loop or not serving):
                task = running.create_task(self.broadcast(event_data))
                self._pending_tasks.add(task)
                task.add_done_callback(self._pending_tasks.discard)
                return True

            if loop is not None and serving and not self._is_closing:
                asyncio.run_coroutine_threadsafe(self.broadcast(event_data), loop)
                return True
        except Exception as exc:
            logging.getLogger(__name__).warning("Failed to schedule SSE broadcast %s: %s", event_data.get("event"), exc)
            metrics_registry.inc_error("telemetry_broadcast")
            return False

        logging.getLogger(__name__).debug("SSE broadcast skipped (no serving event loop): %s", event_data.get("event"))
        return False

    async def close(self):
        """Gracefully cancels listener tasks and disconnects the Redis client."""
        self._is_closing = True
        if self._listen_task:
            self._listen_task.cancel()
            try:
                await self._listen_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logging.getLogger(__name__).warning("SSE Redis listener task raised on close: %s", exc)
            self._listen_task = None

        if self._redis_client:
            try:
                await self._redis_client.close()
            except Exception as exc:
                logging.getLogger(__name__).warning("Redis pubsub publish failed: %s", exc)
                metrics_registry.inc_error("telemetry_redis_pubsub")
            self._redis_client = None


broadcaster = EventBroadcaster()


STREAM_ACCOUNT_CHECK_SECONDS = 15


def _may_keep_streaming(user_id: str, org_id: str, opened_at_version: int, allowed: Optional[frozenset[str]] = None) -> bool:
    try:
        with SessionLocal() as db:
            user = db.query(UserDB).filter(UserDB.id == user_id).first()
    except SQLAlchemyError as exc:
        # The stream ends and the browser opens a new one, which is checked again.
        logging.getLogger(__name__).warning("Ending a live stream: its account couldn't be checked (%s)", type(exc).__name__)
        return False
    return (
        user is not None and user.is_active is not False and user.org_id == org_id and user.session_version == opened_at_version
        and allowed_clusters(user) == allowed
    )


def _give_back_session(_user: UserDB = Depends(require_stream_user), db: Session = Depends(get_db)) -> None:
    """Closes the request's session once it has checked the token. FastAPI does that only after the answer, and a live
    stream never ends: every open page would keep a connection, with a read lock on `users` that no migration gets
    past."""
    db.close()


# Real-Time Server-Sent Events (SSE) Telemetry Stream
@router.get("/stream/events", dependencies=[Depends(_give_back_session)])
async def stream_live_telemetry_events(
    max_events: Optional[int] = None,
    user: UserDB = Depends(require_stream_user),
):
    """Server-Sent Events (SSE) stream of real-time, org-scoped cluster telemetry updates."""
    user_org_id, user_id, opened_at_version = user.org_id, getattr(user, "id", None), session_version(user)
    allowed = allowed_clusters(user)
    queue = broadcaster.subscribe()

    async def event_generator():
        count = 0
        checked_at = time.monotonic()
        try:
            # Send initial connection handshake
            init_payload = {
                "event": "CONNECTED",
                "org_id": user_org_id,
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                "status": "Healthy",
            }
            count += 1
            yield f"data: {json.dumps(init_payload)}\n\n"

            while True:
                if max_events and count >= max_events:
                    break
                # The token was checked when the stream opened; a user suspended or removed since then, or whose
                # password changed, loses it too. One who may see other clusters now gets a new one.
                if time.monotonic() - checked_at >= STREAM_ACCOUNT_CHECK_SECONDS:
                    if not await run_in_threadpool(_may_keep_streaming, user_id, user_org_id, opened_at_version, allowed):
                        break
                    checked_at = time.monotonic()
                try:
                    event_data = await asyncio.wait_for(queue.get(), timeout=12.0)
                    evt_org = event_data.get("org_id") if isinstance(event_data, dict) else None
                    if evt_org != user_org_id:  # an event without an organization is nobody's, not everyone's
                        continue
                    event_data = event_for(allowed, event_data)
                    if event_data is None:
                        continue
                    count += 1
                    yield f"data: {json.dumps(event_data)}\n\n"
                except asyncio.TimeoutError:
                    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                    heartbeat = {"event": "fleet_heartbeat", "org_id": user_org_id, "timestamp": now_str, "status": "Healthy"}
                    yield f"data: {json.dumps(heartbeat)}\n\n"
        finally:
            broadcaster.unsubscribe(queue)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


_MAX_TELEMETRY_PUSH_BYTES = 5 * 1024 * 1024


# An agent reports every action it runs. Agents from 1.2 verify in the background for up to about 2.5 minutes,
# so a missing report is only treated as lost after this long.
UNREPORTED_ACTION_TIMEOUT_SECONDS = 600


def _expire_unreported_actions(db: Session, c_id: str, active_issue_pods: Optional[set], now_iso: str) -> None:
    """Marks actions the agent never reported on as UNVERIFIED (never COMPLETED: nobody checked the fix worked).

    A pod name dropping out of the issue list is not proof of a fix: a restart or rollback replaces the pod, so its
    name disappears even while the new pods crash. A late report from the agent still overwrites this.
    """
    now = datetime.now(timezone.utc)
    for act in db.query(RemediationActionDB).filter(
        RemediationActionDB.cluster_id == c_id, RemediationActionDB.status == "DISPATCHED"
    ):
        try:
            dispatched = datetime.fromisoformat(str(act.dispatched_at).replace("Z", "+00:00"))
            if dispatched.tzinfo is None:
                dispatched = dispatched.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if (now - dispatched).total_seconds() < UNREPORTED_ACTION_TIMEOUT_SECONDS:
            continue
        what = what_is_fixed(act.owner_kind)
        if active_issue_pods is None:
            seen = f"The {what}'s current state is unknown."
        elif pod_key(act.namespace, act.pod_name) in active_issue_pods:
            seen = f"The {what} still shows the error."
        elif what != "pod":
            seen = f"The {what} no longer shows the error."
        else:
            seen = "The pod no longer shows the error, but a replaced pod can fail under a new name."
        # Only while still DISPATCHED: a result the agent sent in the meantime is kept, not overwritten.
        claim_fix_status(
            db,
            act,
            ("DISPATCHED",),
            {
                "status": "UNVERIFIED",
                "completed_at": now_iso,
                "verification_details": (
                    f"The agent didn't report a result within {UNREPORTED_ACTION_TIMEOUT_SECONDS // 60} minutes, "
                    f"so the fix wasn't confirmed. {seen}"
                ),
            },
        )


_REPORT_PREFIX = REPORT_PREFIX
_REPORTED_STATUSES = ("COMPLETED", "UNVERIFIED", "REGRESSED", "FAILED")


def _already_reported(act: RemediationActionDB) -> bool:
    """True when the agent's report on this action was already recorded, so another one is a resend."""
    return act.status in _REPORTED_STATUSES and (
        act.verification_details or ""
    ).startswith(_REPORT_PREFIX)


# A fix verified as working is watched this long: the same error on the same workload within it means the fix
# didn't hold (for example a memory leak that needs longer to hit the raised limit, or a crash after a delay).
REGRESSION_WATCH_SECONDS = 900
# Issues are only matched after this long, so a push gathered before the fix finished can't count against it.
REGRESSION_GRACE_SECONDS = 60
# The grace must stay longer than one agent push interval to keep that guarantee.
_MIN_REGRESSION_GRACE_SECONDS = 5


def regression_grace_seconds() -> int:
    """REGRESSION_GRACE_SECONDS from the environment (the KinD CI job shortens it), else the 60 s default."""
    raw = os.getenv("REGRESSION_GRACE_SECONDS")
    if raw is None or not raw.strip():
        return REGRESSION_GRACE_SECONDS
    try:
        return max(_MIN_REGRESSION_GRACE_SECONDS, int(raw))
    except ValueError:
        logging.getLogger(__name__).warning("Ignoring REGRESSION_GRACE_SECONDS=%r: not a whole number of seconds.", raw)
        return REGRESSION_GRACE_SECONDS


def _watch_for_regressions(db: Session, c_id: str, org_id: str, issues: list[dict], now_iso: str) -> list[dict[str, Any]]:
    """Marks recently COMPLETED fixes REGRESSED when the same kind of error comes back on what they fixed.

    Returns, for each regressed fix, the action and the incident it was for (None when unknown). The agent checks a fix for about 15
    seconds after the rollout; an error that comes back later is only visible here, in the pods the agent reports
    as failing. "What they fixed" is the workload, or the pod itself for clearing finalizers or deleting a pod; a
    different kind of error (a bad image deployed after a memory fix) is a new problem, not the fix failing.
    """
    if not issues:
        return []
    now = datetime.now(timezone.utc)
    recent = (
        db.query(RemediationActionDB)
        .filter(
            RemediationActionDB.cluster_id == c_id,
            RemediationActionDB.status == "COMPLETED",
            RemediationActionDB.completed_at >= now - timedelta(seconds=REGRESSION_WATCH_SECONDS),
            RemediationActionDB.completed_at <= now - timedelta(seconds=regression_grace_seconds()),
        )
        .all()
    )
    regressed = []
    for act in recent:
        original = (
            db.query(IncidentDB)
            .filter(
                IncidentDB.cluster_id == c_id,
                IncidentDB.pod_name == act.pod_name,
                IncidentDB.namespace == (act.namespace or "default"),
                # The incident the fix was for, not one recorded since on a pod that kept its name.
                IncidentDB.created_at <= act.completed_at,
            )
            .order_by(IncidentDB.created_at.desc())
            .first()
        ) if not act.cost_facts else None
        # Without the incident the fix was for, any failure of the target counts.
        family = failure_family(original.issue_type) if original is not None else None
        hit = next(
            (
                iss for iss in issues
                if (iss.get("namespace") or "default") == (act.namespace or "default")
                and same_target(act.action_type, iss.get("pod_name"), act.pod_name, owner_of(iss), owner_of(act))
                and (family is None or failure_family(iss.get("status")) == family)
            ),
            None,
        )
        if hit is None:
            continue
        status = hit.get("status") or "an error"
        minutes = max(1, int((now - parse_utc_datetime(act.completed_at)).total_seconds() // 60))
        # A rollback replaces the failing version. A new pod of that version means somebody released it again.
        again = (
            original is not None
            and normalize_action_name(act.action_type or "") == "rollback"
            and same_version(act.pod_name, hit.get("pod_name"), owner_of(act), owner_of(hit))
        )
        what = (
            "The rollback worked, but the version with the error was released again, by a person or a tool such as Argo CD"
            if again else "The app asks for less, and has a problem since" if act.cost_facts else "Fixed, but the error came back"
        )
        note = f"{what}: {what_fails(status).lower()} {hit.get('pod_name')} shows {status} {minutes} min after the fix."
        regressed_values = {
            "status": "REGRESSED",
            "verification_details": f"{act.verification_details or ''} {note}".strip(),
        }
        if not claim_fix_status(db, act, ("COMPLETED",), regressed_values):
            continue  # Another push found it first: its feedback is counted once.
        record_incident_event(
            db,
            cluster_id=c_id,
            org_id=org_id,
            pod_name=hit.get("pod_name"),
            namespace=act.namespace or "default",
            event_type="REGRESSED",
            details=f"action={act.action_type}, {note}",
            ts=now_iso,
        )
        regressed.append({"action": act, "original": original, "note": note})
    return regressed


# Telemetry Ingestion Endpoint
def _unread_cluster(payload: TelemetryPushPayload) -> bool:
    """Whether the agent couldn't list the cluster's pods (QA-025).

    Agents up to 1.11.0 report a failed `kubectl get pods -A` (throttled, timed out, refused) as a cluster with no
    pods and no errors. Taken at its word, that push closes every open incident and expires every fix waiting for
    approval. A working agent always lists at least its own pod, so no pods with an empty workload list is that
    failure. Newer agents send nothing instead.
    """
    return payload.total_pods == 0 and payload.workloads is not None and len(payload.workloads) == 0


# What self-heal decided about an issue. Only the server sets these. The analysis worker does so shortly after a push, so
# the next push keeps them until the worker decides again: otherwise they would disappear at every push.
_SERVER_DECIDED = ("runbook_proposal", "auto_heal_throttled")


def _decided_before(cluster: ClusterDB) -> dict[tuple[str, Optional[str]], dict[str, Any]]:
    """The stored issues with such a decision, by pod."""
    raw = cluster.raw_telemetry_json or ""
    if not any(f'"{key}"' in raw for key in _SERVER_DECIDED):
        return {}
    try:
        issues = json.loads(raw).get("issues")
    except (ValueError, AttributeError):
        return {}
    return {
        pod_key(i.get("namespace"), i.get("pod_name")): i
        for i in (issues if isinstance(issues, list) else [])
        if isinstance(i, dict) and any(i.get(key) for key in _SERVER_DECIDED)
    }


def _live_cluster_data(cluster: ClusterDB, telemetry: dict[str, Any], token_prefix: Optional[str]) -> dict[str, Any]:
    """The cluster as GET /clusters lists it, for the live event; empty when the telemetry can't be read that way."""
    try:
        return live_cluster_data(overview_from_telemetry(cluster, telemetry, token_prefix, SUMMARY_LISTS))
    except Exception as exc:
        logging.getLogger(__name__).warning("The pushed telemetry of cluster %s is unreadable: %s", cluster.id, exc)
        return {}


def _then_release(work: Callable[..., T], db: Session, *args: Any) -> T:
    """Runs database work in the threadpool and gives its connection back at once. A connection kept until the request
    goes on is one that other reports wait for: with many arriving together, none was left to finish any of them."""
    try:
        return work(db, *args)
    finally:
        db.close()


def _ingest_telemetry_db_sync(
    db: Session,
    payload: TelemetryPushPayload,
    fallback_c_id: str,
    provided_hash: str,
    run_inline_policy: bool,
) -> tuple[str, str, list[dict[str, Any]], Optional[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Execute synchronous SQLAlchemy telemetry ingestion on a worker threadpool.

    The cluster's data is None when the push was ignored (`_unread_cluster`)."""
    token_rec = (
        db.query(ClusterTokenDB)
        .filter(
            ClusterTokenDB.token_hash == provided_hash,
            ClusterTokenDB.is_revoked.is_(False),
        )
        .first()
    )

    explicit_cid = (payload.cluster_id or "").strip()
    if not token_rec:
        raise HTTPException(
            status_code=403,
            detail=f"Security violation: Invalid or revoked agent token for cluster '{explicit_cid or fallback_c_id}'.",
        )
    if explicit_cid and token_rec.cluster_id != explicit_cid:
        raise HTTPException(
            status_code=403,
            detail=f"Security violation: Token is authorized for cluster '{token_rec.cluster_id}', not '{explicit_cid}'.",
        )
    c_id = token_rec.cluster_id
    token_rec.last_used_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    cluster = db.query(ClusterDB).filter(ClusterDB.id == c_id).first()
    if cluster is None:
        # Tokens reference their cluster, so this is a token left over from before foreign keys were enforced. The
        # cluster used to be recreated in org-default: another tenant's data. Refuse instead.
        raise HTTPException(status_code=403, detail=f"Security violation: The cluster for this agent token ('{c_id}') no longer exists.")
    org_id = cluster.org_id
    now_iso = datetime.now(timezone.utc).isoformat()

    if _unread_cluster(payload):
        # Nothing is stored: not the empty snapshot, not "no errors", and not the push as a sign of life, so the
        # cluster shows as not reporting while its agent can't read it.
        logging.getLogger(__name__).warning(
            "Cluster %s: its agent (%s) couldn't list the cluster's pods; the push was ignored", c_id, payload.agent_version
        )
        db.commit()  # the token's last use
        return c_id, org_id, [], None, [], []

    if cluster.is_mock and cluster.last_telemetry_pushed_at is None:
        # Demo clusters don't count toward the plan. One that an agent reports to shows a real cluster, so it does.
        require_room_for_clusters(db, org_id)

    provider = provider_label(payload.cloud_provider)
    if provider and provider != cluster.provider:
        logging.getLogger(__name__).info("Cluster %s runs on %s, not %s: its agent says so", c_id, provider, cluster.provider)
        cluster.provider = provider

    # Detect image, Deployment revision, ConfigMap hash, and PodSpec diffs FIRST so stale diagnosis cache entries are evicted before lookup
    tracked_diffs = _detect_and_record_telemetry_changes(db, cluster, payload, c_id, org_id, now_iso)
    if tracked_diffs:
        db.flush()

    # Usage an older agent estimated from requests is dropped before it is stored or charted (app.services.usage).
    drop_estimated_usage(payload.agent_version, payload.namespaces, payload.workloads)
    cpu_used_pct: Optional[float] = None
    mem_used_pct: Optional[float] = None
    if payload.namespaces:
        cpu_used_pct, mem_used_pct = usage_percent(payload.namespaces)
    elif payload.nodes:
        cpu_vals = [float(n.get("cpu_usage_percent", 0)) for n in payload.nodes if isinstance(n, dict) and "cpu_usage_percent" in n]
        mem_vals = [float(n.get("memory_usage_percent", 0)) for n in payload.nodes if isinstance(n, dict) and "memory_usage_percent" in n]
        if cpu_vals:
            cpu_used_pct = round(sum(cpu_vals) / len(cpu_vals), 1)
        if mem_vals:
            mem_used_pct = round(sum(mem_vals) / len(mem_vals), 1)

    pushed_issues = payload.issues or []
    payload.versions_before = remember_versions(cluster.raw_telemetry_json, payload.deployments, pushed_issues, parse_utc_datetime(now_iso))
    payload.report_gaps = remember_gap(cluster.raw_telemetry_json, cluster.last_telemetry_pushed_at, parse_utc_datetime(now_iso))
    revisions = reported_revisions(payload.deployments, payload.workload_revisions)
    enriched_issues = []
    active_issue_pods = set()
    issues_for_worker = []
    new_alerts = []  # sent after the caller's commit (app.services.alerting)

    # Before the issues queue new fixes: a fix that just regressed must not be repeated automatically.
    regressions = _watch_for_regressions(
        db,
        c_id,
        org_id,
        [i if isinstance(i, dict) else (i.model_dump() if hasattr(i, "model_dump") else dict(i)) for i in pushed_issues],
        now_iso,
    )
    db.flush()

    if pushed_issues:
        # Each issue's active incident is read, then opened if missing: one request at a time per cluster (PostgreSQL).
        lock_cluster(db, c_id)
    failed_restarts = restarts_that_failed(db, c_id) if pushed_issues else []
    decided_before = _decided_before(cluster) if pushed_issues and not run_inline_policy else {}
    for iss in pushed_issues:
        iss_dict = iss if isinstance(iss, dict) else (iss.model_dump() if hasattr(iss, "model_dump") else dict(iss))
        for key in _SERVER_DECIDED:
            iss_dict.pop(key, None)
        mask_issue(iss_dict)  # before anything stores, shows or sends it
        for amount in {"memory_limit_mb", "largest_node_memory_mb"} & iss_dict.keys():
            iss_dict[amount] = reported_mb(iss_dict[amount])
        iss_dict["restart_failed_at"] = restart_failed_at(failed_restarts, iss_dict, payload.deployments)
        p_name = iss_dict.get("pod_name")
        p_ns = namespace_of(iss_dict.get("namespace"))
        p_status = iss_dict.get("status", "CrashLoopBackOff")
        p_msg = iss_dict.get("message") or f"Pod {p_name} entered status {p_status}"
        p_reason = iss_dict.get("last_reason")
        p_container = iss_dict.get("container_name")
        p_restarts = int(iss_dict.get("restart_count") or 0)
        p_logs = iss_dict.get("log_tail")
        p_events = iss_dict.get("recent_events")

        if not p_name:
            continue
        active_issue_pods.add(pod_key(p_ns, p_name))
        issues_for_worker.append(dict(iss_dict))

        diag = get_cached_diagnosis(c_id, p_name, p_status, p_restarts, p_ns, job_run(iss_dict))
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
                deployments=payload.deployments or [],
                restart_count=p_restarts,
                image=iss_dict.get("image"),
                deployment_revision=iss_dict.get("deployment_revision"),
                reported=iss_dict,
            )
            diag["ai_provider"] = "Built-in diagnosis"
            diag["confidence_score"] = 0.92

        apply_diagnosis_to_issue(iss_dict, diag, payload.deployments or [])
        before = decided_before.get(pod_key(p_ns, p_name))
        if before and before.get("status") == iss_dict.get("status"):
            iss_dict.update({key: before[key] for key in _SERVER_DECIDED if before.get(key)})

        existing_inc = db.query(IncidentDB).filter(IncidentDB.cluster_id == c_id, same_pod(p_ns, p_name), IncidentDB.status == "ACTIVE").first()
        if existing_inc and another_thing(existing_inc.issue_type, p_status):
            # A Service and its Ingress often have one name. What is listed now isn't what this incident is about.
            existing_inc.status = "RESOLVED"
            existing_inc.resolved_at = utc_now_str()
            record_incident_event(
                db,
                incident_id=existing_inc.id,
                cluster_id=c_id,
                org_id=org_id,
                pod_name=p_name,
                namespace=p_ns,
                event_type="RESOLVED",
                details=(
                    f"Closed: the last report lists another problem of this {what_fails(p_status)} instead, which has its own incident."
                    if what_fails(p_status) == what_fails(existing_inc.issue_type)
                    else f"Closed: the last report lists the {what_fails(p_status)} of this name instead, which has its own incident."
                ),
                ts=now_iso,
            )
            existing_inc = None
        if not existing_inc:
            inc = IncidentDB(
                cluster_id=c_id,
                org_id=org_id,
                cluster_name=payload.cluster_name,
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
            record_incident_event(
                db,
                incident_id=inc.id,
                cluster_id=c_id,
                org_id=org_id,
                pod_name=p_name,
                namespace=p_ns,
                event_type="DETECTED",
                details=f"status={p_status}, restarts={p_restarts}",
                ts=now_iso,
            )
        else:
            remember_owner(existing_inc, owner_of(iss_dict))  # e.g. opened by an alert, which names no owner

        pol_res: Optional[dict[str, Any]] = None
        if run_inline_policy:
            permissions = payload.permissions.model_dump() if payload.permissions else None
            # A runbook the organization linked to this error is proposed in place of the built-in fix (v4 item 20).
            pol_res = propose_runbook_for_issue(
                db,
                cluster_id=c_id,
                org_id=org_id,
                pod_name=p_name,
                namespace=p_ns,
                plan_kind=(iss_dict.get("fix_plan") or {}).get("kind"),
                instead_of=iss_dict["action_type"],
                reason=diag.get("root_cause") or p_msg,
                agent_permissions=permissions,
                owner=owner_of(iss_dict),
                target_revision=target_revision_for(
                    "runbook", p_ns, p_name, iss_dict.get("deployment_revision"), revisions,
                    owner_kind=iss_dict.get("owner_kind"), owner_name=iss_dict.get("owner_name"),
                ),
            )
            if pol_res is not None:
                iss_dict["runbook_proposal"] = proposal_view(pol_res)
            elif iss_dict["action_type"]:
                pol_res = evaluate_and_queue_remediation(
                    db=db,
                    cluster_id=c_id,
                    org_id=org_id,
                    pod_name=p_name,
                    namespace=p_ns,
                    action_type=iss_dict["action_type"],
                    reason=diag.get("root_cause") or p_msg,
                    current_memory_mb=iss_dict.get("memory_limit_mb"),
                    respect_ai_toggle=True,
                    agent_permissions=permissions,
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
                )
        if pol_res is not None:
            if pol_res.get("throttled"):
                iss_dict["auto_heal_throttled"] = True
                base_sug = iss_dict.get("suggested_action") or ""
                if "Cooldown Active" not in base_sug and "policy limit" not in base_sug:
                    iss_dict["suggested_action"] = f"{base_sug} [{pol_res.get('reason')}]".strip()
            else:
                iss_dict["auto_heal_throttled"] = False

        enriched_issues.append(iss_dict)

    if payload.issues is not None:
        payload.issues = enriched_issues

    raw_data_str = json.dumps(payload.model_dump())
    # The cluster's agent reports now, so a kubeconfig stored when it was connected directly is never used again:
    # it is deleted rather than kept as credentials ZELQORA no longer needs (v4 item 27).
    kubeconfig_deleted = bool(cluster.kubeconfig_content) and cluster.kubeconfig_content != "agent-push"
    if kubeconfig_deleted:
        cluster.kubeconfig_content = None
    cluster.connection_mode = "agent-push"
    cluster.overall_status = payload.overall_status
    cluster.ready_nodes = payload.ready_nodes
    cluster.total_nodes = payload.total_nodes
    cluster.total_pods = payload.total_pods
    cluster.problematic_pods_count = payload.problematic_pods_count
    cluster.raw_telemetry_json = raw_data_str

    cluster.last_telemetry_pushed_at = now_iso

    # The cluster row has every push; its history at most one snapshot per TELEMETRY_SNAPSHOT_INTERVAL_SECONDS.
    if snapshot_due(db, c_id, parse_utc_datetime(now_iso)):
        db.add(
            TelemetrySnapshotDB(
                cluster_id=c_id,
                org_id=org_id,
                ts=now_iso,
                nodes=payload.total_nodes,
                pods_total=payload.total_pods,
                issues_count=payload.problematic_pods_count,
                cpu_used=cpu_used_pct,
                mem_used=mem_used_pct,
            )
        )

    if payload.issues is not None and payload.problematic_pods_count == len(pushed_issues):
        open_incidents = db.query(IncidentDB).filter(IncidentDB.cluster_id == c_id, IncidentDB.status == "ACTIVE").all()
        for inc in open_incidents:
            if pod_key(inc.namespace, inc.pod_name) not in active_issue_pods:
                inc.status = "RESOLVED"
                inc.resolved_at = utc_now_str()
                record_incident_event(
                    db,
                    incident_id=inc.id,
                    cluster_id=c_id,
                    org_id=org_id,
                    pod_name=inc.pod_name,
                    namespace=inc.namespace or "default",
                    event_type="RESOLVED",
                    details="The last report no longer shows this error.",
                    ts=now_iso,
                )

    issues_known = payload.issues is not None and payload.problematic_pods_count == len(pushed_issues)
    _expire_unreported_actions(db, c_id, active_issue_pods if issues_known else None, now_iso)
    # After incidents resolved above and before pending fixes are handed to the agent (in the caller).
    expired_fixes = expire_stale_fixes(db, c_id, revisions, now_iso)
    ended_in_git = follow_pull_requests(db, c_id, revisions, payload.pvcs, now_iso, issues_known)

    db.commit()
    if kubeconfig_deleted:
        logging.getLogger(__name__).info("Cluster %s switched to its agent; deleted its stored kubeconfig", c_id)
        record_audit_event(
            db,
            action="CLUSTER_KUBECONFIG_DELETED",
            org_id=org_id,
            actor_id=f"agent:{c_id}",
            target=c_id,
            details="The cluster's agent reported, so the cluster switched from its kubeconfig to the agent and the stored kubeconfig was deleted.",
        )
    # The fix was counted as a success when it was verified; the error coming back counts against it.
    for reg in regressions:
        if reg["original"] is not None:
            signature = generate_error_signature(reg["original"].issue_type, message=reg["original"].message)
            record_healing_feedback(db, signature, was_successful=False, org_id=org_id)
    regression_events = [
        {
            "event": "REMEDIATION_REGRESSED",
            "org_id": org_id,
            "action_id": reg["action"].id,
            "cluster_id": c_id,
            "cluster_name": cluster.name,
            "pod_name": reg["action"].pod_name,
            "namespace": reg["action"].namespace,
            "action_type": reg["action"].action_type,
            "status": "REGRESSED",
            "verification_details": reg["note"],
        }
        for reg in regressions
    ]
    fix_events = regression_events + [expired_event(act, cluster.name) for act in expired_fixes]
    fix_events += [ended_event(act, cluster.name) for act in ended_in_git]
    response_cache.invalidate_cluster(c_id, org_id)

    token_prefix = token_rec.token_prefix if not token_rec.is_revoked else None
    cluster_dict = _live_cluster_data(cluster, payload.model_dump(), token_prefix)
    return c_id, org_id, issues_for_worker, cluster_dict, fix_events, new_alerts


def _dispatch_pending_actions_sync(
    db: Session,
    c_id: str,
    org_id: str,
    provided_hash: str,
    agent_version: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Fetch, sign, and mark pending remediation actions as DISPATCHED in threadpool.

    Each fix is claimed (PENDING to DISPATCHED) before it is sent: of two pushes from the cluster that overlap, or a
    push and an expiry, only one moves a fix, so the agent is never handed the same fix twice nor one just expired.

    A runbook goes only to an agent that runs runbooks (MIN_RUNBOOK_VERSION), and a rollback to a chosen revision only to
    one that knows it (MIN_ROLLBACK_TO_VERSION): an older one would refuse the signature, so the fix fails here with how
    to fix it instead of waiting for an answer that never comes."""
    pending_actions_db = (
        db.query(RemediationActionDB)
        .filter(
            RemediationActionDB.cluster_id == c_id,
            RemediationActionDB.status == "PENDING",
        )
        .all()
    )
    pending_actions = []
    runs_runbooks = version_at_least(agent_version, MIN_RUNBOOK_VERSION)
    for act in pending_actions_db:
        too_old = None
        if act.action_type == "runbook" and not runs_runbooks:
            too_old = f"can't run runbooks: update it to {MIN_RUNBOOK_VERSION} or later, then start the run again"
        elif act.rollback_to and not version_at_least(agent_version, MIN_ROLLBACK_TO_VERSION):
            too_old = f"can't go back to a chosen revision: update it to {MIN_ROLLBACK_TO_VERSION} or later"
        if too_old:
            note = f"The cluster's agent ({agent_version or 'unknown version'}) {too_old}. Nothing was changed."
            failed = {"status": "FAILED", "completed_at": datetime.now(timezone.utc).isoformat(), "verification_details": note}
            if not claim_fix_status(db, act, ("PENDING",), failed):
                continue
            record_incident_event(
                db,
                cluster_id=c_id,
                org_id=org_id,
                pod_name=act.pod_name,
                namespace=act.namespace,
                event_type="FAILED",
                details=f"action_id={act.id}, {note}",
            )
            continue
        if not claim_fix_status(
            db, act, ("PENDING",), {"status": "DISPATCHED", "dispatched_at": datetime.now(timezone.utc).isoformat()}
        ):
            continue  # Sent by another push, or expired, since it was read.
        action_item = {
            "action_id": act.id,
            "cluster_id": c_id,
            "action_type": act.action_type,
            "pod_name": act.pod_name,
            "namespace": act.namespace,
            "target_memory_limit": act.target_memory_limit,
            "queued_at": act.queued_at,
        }
        if act.rollback_to:
            action_item["rollback_to"] = act.rollback_to
        if act.target_size:
            action_item["target_size"] = act.target_size
        if act.action_type == "runbook":
            # The copy taken when the run started; the signature covers every step.
            action_item["runbook_steps"] = parse_steps(act.runbook_steps)
            action_item["runbook_name"] = act.runbook_name
        # Signed with a key the database never holds: agents run a fix only with this signature (1.6.0+).
        action_item.update(ed25519_signature_fields(action_item, provided_hash))
        pending_actions.append(action_item)
        record_incident_event(
            db,
            cluster_id=c_id,
            org_id=org_id,
            pod_name=act.pod_name,
            namespace=act.namespace,
            event_type="DISPATCHED",
            details=f"action_id={act.id}, action_type={act.action_type}",
        )
    db.commit()
    return pending_actions


@router.post("/telemetry/push")
async def ingest_agent_telemetry(
    payload: TelemetryPushPayload,
    request: Request,
    x_zelqora_agent_token: Optional[str] = Header(None),
    x_cluster_token: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > _MAX_TELEMETRY_PUSH_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="Telemetry payload exceeds maximum allowed size (5 MiB).",
                )
        except ValueError:
            pass
    raw_body = await request.body()
    if len(raw_body) > _MAX_TELEMETRY_PUSH_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Telemetry payload exceeds maximum allowed size (5 MiB).",
        )
    token = x_zelqora_agent_token or x_cluster_token
    if not token or not token.strip():
        raise HTTPException(
            status_code=401,
            detail="Authentication token required via X-Zelqora-Agent-Token or X-Cluster-Token header.",
        )

    clean_token = token.strip()
    provided_hash = hashlib.sha256(clean_token.encode()).hexdigest()
    fallback_c_id = payload.cluster_id or f"cluster-{payload.cluster_name.lower().replace(' ', '-')}"
    run_inline_policy = (not analysis_worker.is_running()) and (not settings.REDIS_URL)

    c_id, org_id, issues_for_worker, cluster_dict, fix_events, new_alerts = await run_in_threadpool(
        _then_release,
        _ingest_telemetry_db_sync,
        db,
        payload,
        fallback_c_id,
        provided_hash,
        run_inline_policy,
    )

    schedule_alerts(new_alerts)  # committed above; delivery runs in the background, off the agent's request

    # Enqueue async AI analysis & policy evaluation off the request path
    if issues_for_worker and not run_inline_policy:
        await analysis_worker.enqueue(
            {
                "cluster_id": c_id,
                "cluster_name": payload.cluster_name,
                "org_id": org_id,
                "issues": issues_for_worker,
                "deployments": payload.deployments or [],
                "workload_revisions": payload.workload_revisions or [],
                # The worker drops a job this old (it would act on stale telemetry): see analysis_worker.
                "pushed_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    # Instant sub-millisecond SSE broadcast to all connected UI clients
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running() and cluster_dict is not None:
            asyncio.create_task(
                broadcaster.broadcast(
                    {
                        "event": "CLUSTER_TELEMETRY_UPDATED",
                        "cluster_id": c_id,
                        "org_id": org_id,
                        "cluster_name": payload.cluster_name,
                        "agent_version": payload.agent_version or "1.1.0",
                        "overall_status": payload.overall_status,
                        "problematic_pods_count": payload.problematic_pods_count,
                        "cluster_data": cluster_dict or None,  # without it the browser reloads
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                )
            )
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to broadcast telemetry event: %s", exc)
        metrics_registry.inc_error("telemetry_broadcast")
    # An open cluster view would otherwise keep showing these fixes as verified (or waiting) until it reloads.
    for event in fix_events:
        broadcaster.publish_nowait(event)

    pending_actions = await run_in_threadpool(
        _then_release,
        _dispatch_pending_actions_sync,
        db,
        c_id,
        org_id,
        provided_hash,
        payload.agent_version,
    )
    dry_run_actions = await run_in_threadpool(
        _then_release,
        _dispatch_dry_runs_sync,
        db,
        c_id,
        provided_hash,
        payload.agent_version,
    )

    return {
        "status": "success",
        "cluster_id": c_id,
        "agent_version": payload.agent_version or "1.1.0",
        "token_verified": True,
        "pending_actions": pending_actions,
        # Fixes waiting for approval to check with a server-side dry run (agents older than 1.10.0 get none).
        "dry_run_actions": dry_run_actions,
    }


def _dispatch_dry_runs_sync(db: Session, c_id: str, provided_hash: str, agent_version: Optional[str]) -> list[dict[str, Any]]:
    """Signs the cluster's requested dry runs for this agent and marks them SENT, in the threadpool."""
    tasks = dry_run_tasks(db, c_id, provided_hash, agent_version)
    if tasks:
        db.commit()
    return tasks


@router.get("/agent/handshake")
def agent_handshake(
    x_zelqora_agent_token: Optional[str] = Header(None, alias="X-Zelqora-Agent-Token"),
    db: Session = Depends(get_db),
):
    """Pre-flight discovery & capability handshake for in-cluster push agents."""
    token_valid = False
    if x_zelqora_agent_token:
        t_hash = hashlib.sha256(x_zelqora_agent_token.encode()).hexdigest()
        token_record = (
            db.query(ClusterTokenDB)
            .filter(
                ClusterTokenDB.token_hash == t_hash,
                ClusterTokenDB.is_revoked.is_(False),
            )
            .first()
        )
        token_valid = token_record is not None

    return {
        "status": "online",
        "service": "ZELQORA Push Telemetry Gateway",
        "version": "1.0.0",
        "protocol": "outbound-push-v1",
        "token_configured": bool(x_zelqora_agent_token),
        "token_valid": token_valid,
        "recommended_push_interval_sec": 15,
        "supported_features": ["two_way_remediation", "remediation_ack_verification", "gzip_telemetry", "pod_log_tailing"],
        "server_time_utc": datetime.now(timezone.utc).isoformat(),
    }


def _dispatched_action_for(db: Session, c_id: str, payload: RemediationAckPayload) -> Optional[RemediationActionDB]:
    """The fix a result without an action ID reports on (an old agent's): the latest one handed to the agent for this
    pod in this namespace, of the same action when the result names one. Never a fix in another namespace, nor one
    that was never dispatched. A result whose action ID is unknown matches nothing."""
    ns = namespace_of(payload.namespace)
    in_namespace = (
        or_(RemediationActionDB.namespace == ns, RemediationActionDB.namespace.is_(None))
        if ns == "default"
        else RemediationActionDB.namespace == ns
    )
    candidates = (
        db.query(RemediationActionDB)
        .filter(
            RemediationActionDB.cluster_id == c_id,
            RemediationActionDB.pod_name == payload.pod_name,
            in_namespace,
            RemediationActionDB.status == "DISPATCHED",
        )
        .order_by(RemediationActionDB.dispatched_at.desc())
        .all()
    )
    if "action_type" in payload.model_fields_set and payload.action_type:
        wanted = normalize_action_name(payload.action_type)
        candidates = [a for a in candidates if normalize_action_name(a.action_type or "") == wanted]
    return candidates[0] if candidates else None


def _claim_report(
    db: Session, act: RemediationActionDB, final_status: str, now_iso: str, rolled_back: bool, details: str
) -> bool:
    """Writes the agent's report on `act` unless a report on it is recorded by the time of the write (the SQL form of
    `_already_reported`). False when another copy of the report was recorded first. The UNVERIFIED written when no
    report came in time is not a report: a late one still replaces it."""
    not_reported = or_(
        RemediationActionDB.status.notin_(_REPORTED_STATUSES),
        RemediationActionDB.verification_details.is_(None),
        ~RemediationActionDB.verification_details.startswith(_REPORT_PREFIX, autoescape=True),
    )
    values = {
        "status": final_status,
        "completed_at": now_iso,
        "rolled_back": rolled_back,
        "verification_details": details,
    }
    changed = (
        db.query(RemediationActionDB)
        .filter(RemediationActionDB.id == act.id, not_reported)
        .update(values, synchronize_session=False)
    )
    if changed != 1:
        return False
    for key, value in values.items():
        set_committed_value(act, key, value)
    return True


def _acknowledge_remediation_db_sync(
    db: Session,
    payload: RemediationAckPayload,
    fallback_c_id: str,
    provided_hash: str,
    client_ip: str,
) -> tuple[str, str, str, Optional[dict[str, Any]]]:
    """Execute synchronous SQLAlchemy remediation ack persistence on a worker threadpool."""
    token_rec = (
        db.query(ClusterTokenDB)
        .filter(
            ClusterTokenDB.token_hash == provided_hash,
            ClusterTokenDB.is_revoked.is_(False),
        )
        .first()
    )

    explicit_cid = (payload.cluster_id or "").strip()
    if not token_rec or (explicit_cid and token_rec.cluster_id != explicit_cid):
        raise HTTPException(
            status_code=403,
            detail=f"Security violation: Invalid or unauthorized agent token for cluster '{explicit_cid or fallback_c_id}'.",
        )
    c_id = token_rec.cluster_id
    # kubectl's output and the pod's new error can quote a secret too.
    payload.verification_details = mask_text(payload.verification_details)
    payload.stdout = mask_text(payload.stdout)
    payload.stderr = mask_text(payload.stderr)

    now_iso = datetime.now(timezone.utc).isoformat()

    act_rec = None
    if payload.action_id:
        act_rec = db.query(RemediationActionDB).filter(RemediationActionDB.id == payload.action_id).first()
        if act_rec and act_rec.cluster_id != c_id:
            raise HTTPException(
                status_code=403,
                detail=f"Security violation: Action '{payload.action_id}' belongs to cluster '{act_rec.cluster_id}', not '{c_id}'.",
            )
    # The agent resends a report when it didn't get the answer; recording it twice would count the outcome twice
    # (and could turn a REGRESSED fix back into COMPLETED).
    if act_rec and _already_reported(act_rec):
        return c_id, act_rec.status, now_iso, None
    if not act_rec and not payload.action_id:
        act_rec = _dispatched_action_for(db, c_id, payload)

    rolled_back = bool(payload.rolled_back)
    final_status, outcome_note = classify_agent_result(
        (act_rec.action_type if act_rec else None) or payload.action_type,
        payload.status,
        payload.verified,
        rolled_back,
        payload.executed_command,
    )

    open_incs = db.query(IncidentDB).filter(IncidentDB.cluster_id == c_id, IncidentDB.status == "ACTIVE").all()
    for_costs = bool(act_rec and act_rec.cost_facts)  # no incident was the reason, and none is solved by it
    matched_incs = [
        inc
        for inc in open_incs
        if not for_costs and same_workload(inc.pod_name, payload.pod_name, owner_of(inc), owner_of(act_rec))
        and (not inc.namespace or not payload.namespace or inc.namespace == payload.namespace)
    ]
    latest_inc = matched_incs[0] if matched_incs else None if for_costs else (
        db.query(IncidentDB)
        .filter(IncidentDB.cluster_id == c_id, same_pod(payload.namespace, payload.pod_name))
        .order_by(IncidentDB.created_at.desc())
        .first()
    )
    before_status = (
        latest_inc.issue_type
        if latest_inc
        else (act_rec.action_type if act_rec else (payload.action_type or "Unknown"))
    )
    after_status = payload.post_heal_pod_status or ("RolledBack" if rolled_back else final_status)
    evidence_prefix = f"{_REPORT_PREFIX} {before_status} -> {after_status}]"
    raw_details = (payload.verification_details or payload.stderr or "").strip()
    combined_details = " ".join(p for p in (evidence_prefix, outcome_note, raw_details) if p)

    if act_rec and not _claim_report(db, act_rec, final_status, now_iso, rolled_back, combined_details):
        # Another copy of this report (the agent resends when it gets no answer) was recorded while this one was
        # read: counting it again would double the outcome, its events and its audit entry.
        db.rollback()
        return c_id, act_rec.status, now_iso, None

    cluster_obj = db.query(ClusterDB).filter(ClusterDB.id == c_id).first()
    if cluster_obj is None:
        raise HTTPException(status_code=403, detail=f"Security violation: The cluster for this agent token ('{c_id}') no longer exists.")
    ack_org_id = cluster_obj.org_id

    if final_status == "COMPLETED":
        now_utc = utc_now_str()
        for inc in matched_incs:
            inc.status = "RESOLVED"
            inc.resolved_at = now_utc

    record_incident_event(
        db,
        cluster_id=c_id,
        org_id=ack_org_id,
        pod_name=payload.pod_name,
        namespace=payload.namespace,
        event_type="ROLLED_BACK" if rolled_back else {"COMPLETED": "VERIFIED", "UNVERIFIED": "UNVERIFIED"}.get(final_status, "FAILED"),
        details=combined_details or f"action={payload.action_type}, verified={payload.verified}, rolled_back={rolled_back}",
        ts=now_iso,
    )

    db.commit()
    sig = generate_error_signature(
        latest_inc.issue_type if latest_inc else (payload.action_type or "Unknown"),
        message=(latest_inc.message if latest_inc else (act_rec.reason if act_rec else raw_details)),
    )
    if final_status != "UNVERIFIED":
        record_healing_feedback(
            db,
            sig,
            was_successful=(final_status == "COMPLETED" and not rolled_back),
            org_id=ack_org_id,
        )
    response_cache.invalidate_cluster(c_id, ack_org_id)

    record_audit_event(
        db,
        action="REMEDIATION_ACK",
        org_id=ack_org_id,
        actor_id=f"agent:{c_id}",
        actor_email=None,
        target=f"{c_id}/{payload.pod_name}",
        result=final_status,
        ip_address=client_ip,
        details=f"action={payload.action_type}, verified={payload.verified}, rolled_back={rolled_back}",
    )

    event_payload = {
        "event": "REMEDIATION_VERIFIED",
        "org_id": ack_org_id,
        "action_id": payload.action_id or (act_rec.id if act_rec else None),
        "cluster_id": c_id,
        "cluster_name": payload.cluster_name,
        "pod_name": payload.pod_name,
        "namespace": payload.namespace,
        "action_type": payload.action_type,
        "status": final_status,
        "verified": payload.verified,
        "rolled_back": rolled_back,
        "post_heal_pod_status": payload.post_heal_pod_status,
        "verification_details": combined_details or payload.verification_details,
        "executed_command": payload.executed_command,
        "stdout": payload.stdout,
        "stderr": payload.stderr,
        "timestamp": now_iso,
    }
    return c_id, final_status, now_iso, event_payload


def _record_dry_run_db_sync(db: Session, payload: DryRunResultPayload, provided_hash: str) -> tuple[str, bool, Optional[str]]:
    """Keeps an agent's dry-run report on its fix. Returns (cluster id, kept, org id)."""
    token_rec = (
        db.query(ClusterTokenDB)
        .filter(ClusterTokenDB.token_hash == provided_hash, ClusterTokenDB.is_revoked.is_(False))
        .first()
    )
    explicit_cid = (payload.cluster_id or "").strip()
    if not token_rec or (explicit_cid and token_rec.cluster_id != explicit_cid):
        raise HTTPException(status_code=403, detail="Invalid or unauthorized agent token for this cluster.")
    c_id = token_rec.cluster_id
    act = db.query(RemediationActionDB).filter(RemediationActionDB.id == payload.action_id).first()
    # A fix of another cluster is not this agent's to report on, and its existence isn't confirmed either.
    if act is None or act.cluster_id != c_id:
        raise HTTPException(status_code=404, detail=f"Remediation action '{payload.action_id}' not found.")
    # What Kubernetes answered can quote a secret, and agents before 1.14.0 don't mask it.
    payload.details = mask_text(payload.details)
    payload.stderr = mask_text(payload.stderr)
    kept = record_dry_run_result(act, payload.model_dump())
    if kept:
        db.commit()
    return c_id, kept, act.org_id


@router.post("/telemetry/dry-run-result")
async def record_dry_run(
    payload: DryRunResultPayload,
    x_zelqora_agent_token: Optional[str] = Header(None),
    x_cluster_token: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Receives the agent's report on the server-side dry run of a fix waiting for approval."""
    token = x_zelqora_agent_token or x_cluster_token
    if not token or not token.strip():
        raise HTTPException(
            status_code=401,
            detail="Authentication token required via X-Zelqora-Agent-Token or X-Cluster-Token header.",
        )
    provided_hash = hashlib.sha256(token.strip().encode()).hexdigest()
    c_id, kept, org_id = await run_in_threadpool(_record_dry_run_db_sync, db, payload, provided_hash)
    if kept:
        broadcaster.publish_nowait(
            {
                "event": "REMEDIATION_DRY_RUN",
                "org_id": org_id,
                "cluster_id": c_id,
                "action_id": payload.action_id,
                "status": payload.status,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
    # 200 either way: a report on a fix decided meanwhile, or on an older dry run, is simply not kept (resending
    # it wouldn't change that).
    return {"status": "RECORDED" if kept else "IGNORED", "action_id": payload.action_id}


@router.post("/telemetry/remediation-ack")
async def acknowledge_remediation_execution(
    payload: RemediationAckPayload,
    request: Request,
    x_zelqora_agent_token: Optional[str] = Header(None),
    x_cluster_token: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Receives closed-loop execution and verification feedback from the outbound cluster agent after running kubectl."""
    token = x_zelqora_agent_token or x_cluster_token
    if not token or not token.strip():
        raise HTTPException(
            status_code=401,
            detail="Authentication token required via X-Zelqora-Agent-Token or X-Cluster-Token header.",
        )

    clean_token = token.strip()
    provided_hash = hashlib.sha256(clean_token.encode()).hexdigest()
    fallback_c_id = payload.cluster_id or f"cluster-{payload.cluster_name.lower().replace(' ', '-')}"

    # Validate resource names against parameter injection
    if payload.pod_name:
        try:
            validate_k8s_name(payload.pod_name, "pod_name")
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))

    if payload.namespace:
        try:
            validate_k8s_name(payload.namespace, "namespace")
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))

    c_id, final_status, now_iso, event_payload = await run_in_threadpool(
        _then_release,
        _acknowledge_remediation_db_sync,
        db,
        payload,
        fallback_c_id,
        provided_hash,
        get_client_ip(request),
    )

    if event_payload is None:
        return {"status": "ACK_DUPLICATE", "action_status": final_status, "cluster_id": c_id, "pod_name": payload.pod_name}

    try:
        await broadcaster.broadcast(event_payload)
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to broadcast telemetry event: %s", exc)
        metrics_registry.inc_error("telemetry_broadcast")

    return {
        "status": "ACK_RECORDED",
        "action_status": final_status,
        "verified": payload.verified,
        "cluster_id": c_id,
        "pod_name": payload.pod_name,
        "timestamp": now_iso,
    }
