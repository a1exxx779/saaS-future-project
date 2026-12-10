"""Background collection of clusters connected with a kubeconfig ("direct" mode).

The worker (app.services.poller) calls each direct cluster's Kubernetes API every
DIRECT_COLLECT_INTERVAL_SECONDS and stores the result on the cluster row, as the agent's pushes are stored for
agent clusters. API requests only read what is stored: a slow or unreachable cluster can't hold up a page load.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy import or_
from starlette.concurrency import run_in_threadpool

from app.core.cache import response_cache
from app.core.crypto import decrypt_secret
from app.core.secret_policy import is_dev_environment
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.k8s.collector import K8sClusterCollector
from app.models.schemas import ClusterOverview, PodIssue

logger = logging.getLogger(__name__)

# Shown in place of a collection time until the worker has collected a direct cluster.
AWAITING_COLLECTION = "Waiting for the first collection"

# Returned by _collect_unless_busy when this process is still collecting the cluster.
BUSY = "busy"

# ZELQORA is a hosted service: a real cluster connects through the agent, which only makes outbound calls. Connecting
# with a kubeconfig means storing the customer's credentials and calling their API server from our network, so it is
# off outside development unless KUBECONFIG_CLUSTERS_ENABLED turns it on (demos, local development, self-hosted trials).
KUBECONFIG_CLUSTERS_SETTING = "KUBECONFIG_CLUSTERS_ENABLED"
KUBECONFIG_CLUSTERS_OFF = (
    "Connecting a cluster with a kubeconfig is turned off on this service. Install the ZELQORA agent in the cluster "
    "instead: it only makes outbound calls, and ZELQORA never stores your cluster's credentials."
)
AGENT_REQUIRED_STATUS = "AgentRequired"
AGENT_REQUIRED_CHECKED_AT = "Not collected: kubeconfig connections are turned off"
AGENT_REQUIRED_MESSAGE = (
    "Kubeconfig connections are turned off on this service, so ZELQORA no longer connects to this cluster's API "
    "server. Install the ZELQORA agent in the cluster to keep monitoring it: on the cluster's Security tab, an admin "
    "rotates the agent token, then runs the install commands shown there with the new token. Once the agent reports, "
    "the cluster switches to it and the stored kubeconfig is deleted."
)

# Clusters this process is collecting right now. A collection that took longer than the timeout keeps running in its
# thread; while it does, later passes skip that cluster instead of starting a second collection beside it.
_in_flight: set[str] = set()
_in_flight_lock = threading.Lock()


def _int_env(name: str, default: int, minimum: int) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def kubeconfig_clusters_enabled() -> bool:
    """Whether clusters may be connected (and collected) with a kubeconfig: on in development, off elsewhere."""
    raw = os.getenv(KUBECONFIG_CLUSTERS_SETTING, "").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return is_dev_environment()


def collect_interval_seconds() -> int:
    return _int_env("DIRECT_COLLECT_INTERVAL_SECONDS", 30, 10)


def collect_timeout_seconds() -> int:
    return _int_env("DIRECT_COLLECT_TIMEOUT_SECONDS", 25, 5)


def collect_concurrency() -> int:
    return _int_env("DIRECT_COLLECT_CONCURRENCY", 8, 1)


def is_direct_cluster(cluster: ClusterDB) -> bool:
    """A real cluster read through its kubeconfig (not a demo cluster, not an agent cluster)."""
    return not cluster.is_mock and cluster.connection_mode != "agent-push" and cluster.kubeconfig_content != "agent-push"


def telemetry_json(overview: ClusterOverview) -> str:
    """What is stored in raw_telemetry_json. Never the agent token, which is shown once and stored only as a hash."""
    return json.dumps(overview.model_dump(exclude={"agent_token"}))


def overview_values(overview: ClusterOverview, collected_at: Optional[str] = None) -> dict[str, Any]:
    """The cluster columns a collection sets."""
    values: dict[str, Any] = {
        "raw_telemetry_json": telemetry_json(overview),
        "overall_status": overview.overall_status,
        "total_nodes": overview.total_nodes,
        "ready_nodes": overview.ready_nodes,
        "total_pods": overview.total_pods,
        "problematic_pods_count": overview.problematic_pods_count,
    }
    if collected_at:
        values["last_telemetry_pushed_at"] = collected_at
    return values


def store_overview(cluster: ClusterDB, overview: ClusterOverview, collected_at: Optional[str] = None) -> None:
    for column, value in overview_values(overview, collected_at).items():
        setattr(cluster, column, value)


def awaiting_collection_overview(cluster: ClusterDB, token_prefix: Optional[str] = None) -> ClusterOverview:
    """What the API shows for a direct cluster the worker hasn't collected yet: its stored summary, no live call."""
    return ClusterOverview(
        cluster_id=cluster.id,
        name=cluster.name,
        provider=cluster.provider or "Kubernetes Cluster",
        overall_status=cluster.overall_status or "Healthy",
        total_nodes=cluster.total_nodes or 0,
        ready_nodes=cluster.ready_nodes or 0,
        total_pods=cluster.total_pods or 0,
        problematic_pods_count=cluster.problematic_pods_count or 0,
        nodes=[],
        issues=[],
        namespaces=[],
        last_checked_at=AWAITING_COLLECTION,
        token_prefix=token_prefix,
        is_mock=cluster.is_mock,
        connection_mode=cluster.connection_mode,
    )


def agent_required_overview(cluster: ClusterDB) -> ClusterOverview:
    """What a kubeconfig cluster shows once kubeconfig connections are off: how to switch it to the agent."""
    return ClusterOverview(
        cluster_id=cluster.id,
        name=cluster.name,
        provider=cluster.provider or "Kubernetes Cluster",
        overall_status="Unreachable",
        total_nodes=0,
        ready_nodes=0,
        total_pods=0,
        problematic_pods_count=1,
        nodes=[],
        issues=[
            PodIssue(
                pod_name="zelqora-agent",
                namespace="zelqora-system",
                status=AGENT_REQUIRED_STATUS,
                restart_count=0,
                message=AGENT_REQUIRED_MESSAGE,
                last_reason="Kubeconfig connections are turned off",
            )
        ],
        namespaces=[],
        last_checked_at=AGENT_REQUIRED_CHECKED_AT,
        connection_mode=cluster.connection_mode,
    )


def mark_agent_required(cluster_id: str) -> Optional[dict[str, Any]]:
    """Stores the agent-required overview for a kubeconfig cluster, without connecting to it.

    Returns the live event the first time; None when the cluster already shows it (or isn't a kubeconfig cluster).
    The last collection time is kept: it is when ZELQORA last saw the cluster.
    """
    db = SessionLocal()
    try:
        cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
        if cluster is None or not is_direct_cluster(cluster):
            return None
        overview = agent_required_overview(cluster)
        if cluster.raw_telemetry_json == telemetry_json(overview):
            return None
        store_overview(cluster, overview)
        org_id = cluster.org_id
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    response_cache.invalidate_cluster(cluster_id, org_id)
    return {
        "event": "CLUSTER_TELEMETRY_UPDATED",
        "cluster_id": cluster_id,
        "org_id": org_id,
        "cluster_name": overview.name,
        "overall_status": overview.overall_status,
        "problematic_pods_count": overview.problematic_pods_count,
        "cluster_data": overview.model_dump(mode="json", exclude={"agent_token"}),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def collect_and_store(cluster_id: str) -> Optional[dict[str, Any]]:
    """Collects one direct cluster and stores the result. Returns the live event to publish, or None.

    Runs in a worker thread: the Kubernetes client is synchronous. An unreachable cluster is stored as
    "Unreachable" with the reason (K8sClusterCollector never raises for that).

    The result is stored only if nothing newer was stored after this collection began: a collection that outlived
    the timeout (or ran on a worker that lost the lock) finishes later and must not replace a newer result.
    """
    from app.services.fix_planner import attach_fix_plans

    db = SessionLocal()
    try:
        cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
        if cluster is None or not is_direct_cluster(cluster):
            return None
        started = datetime.now(timezone.utc)
        collector = K8sClusterCollector(kubeconfig_str=decrypt_secret(cluster.kubeconfig_content), is_mock=False)
        overview = collector.get_cluster_overview(cluster_id=cluster.id, name=cluster.name)
        overview.provider = cluster.provider or overview.provider
        overview.connection_mode = cluster.connection_mode
        now = datetime.now(timezone.utc)
        overview.last_checked_at = now.strftime("%Y-%m-%d %H:%M:%S UTC")
        org_id = cluster.org_id
        stored = (
            db.query(ClusterDB)
            .filter(
                ClusterDB.id == cluster_id,
                or_(ClusterDB.last_telemetry_pushed_at.is_(None), ClusterDB.last_telemetry_pushed_at < started),
            )
            .update(overview_values(overview, now.isoformat()), synchronize_session=False)
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    if not stored:
        logger.info("Not storing the collection of cluster %s: a newer one was stored while it ran", cluster_id)
        return None

    response_cache.invalidate_cluster(cluster_id, org_id)
    return {
        "event": "CLUSTER_TELEMETRY_UPDATED",
        "cluster_id": cluster_id,
        "org_id": org_id,
        "cluster_name": overview.name,
        "overall_status": overview.overall_status,
        "problematic_pods_count": overview.problematic_pods_count,
        "cluster_data": attach_fix_plans(overview).model_dump(mode="json", exclude={"agent_token"}),
        "timestamp": now.isoformat(),
    }


def _direct_cluster_ids() -> list[str]:
    db = SessionLocal()
    try:
        rows = (
            db.query(ClusterDB.id, ClusterDB.kubeconfig_content)
            .filter(
                or_(ClusterDB.is_mock.is_(False), ClusterDB.is_mock.is_(None)),
                or_(ClusterDB.connection_mode != "agent-push", ClusterDB.connection_mode.is_(None)),
            )
            .order_by(ClusterDB.id)
            .all()
        )
        return [cid for cid, kubeconfig in rows if kubeconfig and kubeconfig != "agent-push"]
    finally:
        db.close()


def _collect_unless_busy(cluster_id: str) -> Optional[dict[str, Any]] | str:
    """collect_and_store, unless this process is still collecting the cluster (then BUSY).

    The cluster is marked in the worker thread itself, so the mark is always cleared when that thread ends.
    """
    with _in_flight_lock:
        if cluster_id in _in_flight:
            return BUSY
        _in_flight.add(cluster_id)
    try:
        return collect_and_store(cluster_id)
    finally:
        with _in_flight_lock:
            _in_flight.discard(cluster_id)


async def collect_direct_clusters(
    publish: Callable[[dict[str, Any]], Awaitable[None]],
    should_continue: Optional[Callable[[], bool]] = None,
) -> dict[str, int]:
    """Collects every direct cluster, a few at a time, each within the timeout; publishes each result.

    should_continue is asked before each cluster starts; once it says no (the worker lost its lock), the clusters
    not yet started are skipped and left to the worker that holds the lock now.
    """
    ids = await run_in_threadpool(_direct_cluster_ids)
    if not kubeconfig_clusters_enabled():
        return await _mark_all_agent_required(ids, publish)
    gate = asyncio.Semaphore(collect_concurrency())
    timeout = collect_timeout_seconds()
    counts = {"collected": 0, "timed_out": 0, "failed": 0, "busy": 0, "skipped": 0}

    async def one(cid: str) -> None:
        async with gate:
            if should_continue is not None and not should_continue():
                counts["skipped"] += 1
                return
            try:
                event = await asyncio.wait_for(run_in_threadpool(_collect_unless_busy, cid), timeout=timeout)
            except asyncio.TimeoutError:
                # The thread finishes on its own and stores its result only if nothing newer was stored meanwhile.
                # Until it ends, later passes skip the cluster (BUSY). Nothing waits for it here.
                counts["timed_out"] += 1
                logger.warning("Collecting cluster %s took over %ss; moving on", cid, timeout)
                return
            except Exception as exc:
                counts["failed"] += 1
                logger.warning("Collecting cluster %s failed: %s", cid, exc)
                return
            if event == BUSY:
                counts["busy"] += 1
                logger.warning("Cluster %s is still being collected by an earlier pass; skipped", cid)
                return
            if event:
                counts["collected"] += 1
                try:
                    await publish(event)
                except Exception as exc:
                    logger.warning("Publishing the collection of cluster %s failed: %s", cid, exc)

    await asyncio.gather(*(one(cid) for cid in ids))
    return counts


async def _mark_all_agent_required(
    ids: list[str], publish: Callable[[dict[str, Any]], Awaitable[None]]
) -> dict[str, int]:
    """Kubeconfig connections are off: no cluster is called; each shows how to switch to the agent."""
    counts = {"collected": 0, "timed_out": 0, "failed": 0, "busy": 0, "skipped": 0, "agent_required": len(ids)}
    for cid in ids:
        try:
            event = await run_in_threadpool(mark_agent_required, cid)
        except Exception as exc:
            counts["failed"] += 1
            logger.warning("Marking cluster %s as needing the agent failed: %s", cid, exc)
            continue
        if event:
            try:
                await publish(event)
            except Exception as exc:
                logger.warning("Publishing the agent requirement of cluster %s failed: %s", cid, exc)
    return counts
