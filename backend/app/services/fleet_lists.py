"""What every cluster of an organization reported, as flat lists: the failing pods, nodes and namespaces the fleet pages
show one page at a time. GET /clusters doesn't carry them, so it stays small however large the clusters are."""

import threading
from collections.abc import Callable, Iterable
from typing import Any, Optional

from sqlalchemy.orm import Session, selectinload

from app.agent.push_agent import infer_deployment_name
from app.core.cache import response_cache
from app.core.rbac import scoped_query
from app.db.models import ClusterDB, UserDB
from app.models.schemas import ClusterOverview

FLEET_LISTS = ("issues", "nodes", "namespaces")
CRITICAL_STATUSES = ("CrashLoopBackOff", "OOMKilled")
_CACHE_SECONDS = 5
_REASON_MAX = 200
# The overview asks for two lists at once: the second request waits for what the first one reads.
_reading = [threading.Lock() for _ in range(32)]


def _read_fleet(db: Session, user: UserDB, overview_of: Callable[..., ClusterOverview]) -> dict[str, Any]:
    fleet: dict[str, Any] = {}
    query = scoped_query(db, ClusterDB, user).options(selectinload(ClusterDB.token)).order_by(ClusterDB.id)
    for c in query.yield_per(50):
        overview = overview_of(c, FLEET_LISTS)
        fleet[c.id] = {
            "issues": [
                {
                    "namespace": i.namespace,
                    "pod_name": i.pod_name,
                    "status": i.status,
                    "last_reason": i.last_reason[:_REASON_MAX] if i.last_reason else None,
                    "restart_count": i.restart_count,
                }
                for i in overview.issues
            ],
            "nodes": [n.model_dump() for n in overview.nodes],
            "namespaces": [n.model_dump() for n in overview.namespaces],
        }
    return fleet


def fleet_rows(db: Session, user: UserDB, name: str, overview_of: Callable[..., ClusterOverview]) -> list[dict[str, Any]]:
    """The organization's `issues`, `nodes` or `namespaces`, each with its cluster, in the order of the cluster list.

    The reports are read at most every 5 seconds per organization, not after every push: with hundreds of agents one
    arrives all the time. Which clusters exist, and their names, is read each time."""
    clusters = (
        scoped_query(db, ClusterDB, user)
        .with_entities(ClusterDB.id, ClusterDB.name)
        .order_by(ClusterDB.created_at, ClusterDB.id)
        .all()
    )
    key = f"fleet_lists_{user.org_id}"
    fleet = response_cache.get(key)
    if fleet is None:
        with _reading[hash(user.org_id) % len(_reading)]:
            fleet = response_cache.get(key)
            if fleet is None:
                fleet = _read_fleet(db, user, overview_of)
                response_cache.set(key, fleet, ttl_seconds=_CACHE_SECONDS)
    return [
        {"cluster_id": cid, "cluster_name": cluster_name, **row}
        for cid, cluster_name in clusters
        for row in fleet.get(cid, {}).get(name, [])
    ]


def _severity(row: dict[str, Any]) -> str:
    return "critical" if row["status"] in CRITICAL_STATUSES else "warning"


def filter_failing_pods(
    rows: Iterable[dict[str, Any]], q: str = "", workload: Optional[str] = None, namespace: Optional[str] = None
) -> list[dict[str, Any]]:
    """Failing pods whose cluster, namespace, name, status or severity contains `q`; `workload` is an exact pod or
    Deployment name."""
    text = q.strip().lower()
    return [
        r
        for r in rows
        if (not namespace or r["namespace"] == namespace)
        and (not workload or workload in (r["pod_name"], infer_deployment_name(r["pod_name"])))
        and (not text or any(text in v.lower() for v in (r["cluster_name"], r["namespace"], r["pod_name"], r["status"], _severity(r))))
    ]


def by_cpu_usage(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Namespaces using the most CPU first; those nothing measured last."""
    return sorted(rows, key=lambda r: (r["cpu_usage_cores"] is None, -(r["cpu_usage_cores"] or 0.0)))
