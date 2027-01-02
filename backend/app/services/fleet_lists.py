"""What every cluster of an organization reported, as flat lists: the failing pods, nodes and namespaces the fleet pages
show one page at a time. GET /clusters doesn't carry them, so it stays small however large the clusters are."""

import re
import threading
from collections.abc import Callable, Iterable
from typing import Any, Optional

from sqlalchemy.orm import Session, selectinload

from app.agent.push_agent import infer_deployment_name, parse_k8s_cpu_cores, parse_k8s_memory_mb
from app.core.cache import response_cache
from app.core.cluster_access import allowed_clusters
from app.core.rbac import scoped_query
from app.db.models import ClusterDB, UserDB
from app.models.schemas import ClusterOverview
from app.services.cluster_overview import CRITICAL_STATUSES, SILENT_AGENT_POD

FLEET_LISTS = ("issues", "nodes", "namespaces")
# The states the lists are filtered and sorted by, the worst first. "offline": the cluster stopped reporting, so what its
# last report said may no longer be true.
POD_STATES = ("critical", "offline", "warning")
NODE_STATES = ("not_ready", "offline", "ready")
_CACHE_SECONDS = 5
_REASON_MAX = 200
# The overview asks for two lists at once: the second request waits for what the first one reads.
_reading = [threading.Lock() for _ in range(32)]


def _pod_state(namespace: str, pod_name: str, status: str, offline: bool) -> str:
    if offline or (namespace, pod_name) == SILENT_AGENT_POD or status == "Unreachable":  # the last two aren't pods
        return "offline"
    return "critical" if status in CRITICAL_STATUSES else "warning"


def _read_fleet(db: Session, user: UserDB, overview_of: Callable[..., ClusterOverview]) -> dict[str, Any]:
    fleet: dict[str, Any] = {}
    query = scoped_query(db, ClusterDB, user).options(selectinload(ClusterDB.token)).order_by(ClusterDB.id)
    for c in query.yield_per(50):
        overview = overview_of(c, FLEET_LISTS)
        offline = overview.overall_status == "Offline"
        fleet[c.id] = {
            "issues": [
                {
                    "namespace": i.namespace,
                    "pod_name": i.pod_name,
                    "status": i.status,
                    "last_reason": i.last_reason[:_REASON_MAX] if i.last_reason else None,
                    "restart_count": i.restart_count,
                    "node_name": i.node_name if i.node_name != "N/A" else None,
                    "state": _pod_state(i.namespace, i.pod_name, i.status, offline),
                }
                for i in overview.issues
            ],
            "nodes": [
                {
                    **n.model_dump(),
                    "state": "offline" if offline else "ready" if n.status == "Ready" else "not_ready",
                    # Null when the capacity wasn't reported.
                    "cpu_cores": parse_k8s_cpu_cores(n.cpu_capacity) or None,
                    "memory_mb": parse_k8s_memory_mb(n.memory_capacity) or None,
                }
                for n in overview.nodes
            ],
            "namespaces": [n.model_dump() for n in overview.namespaces],
        }
    return fleet


def fleet_rows(db: Session, user: UserDB, name: str, overview_of: Callable[..., ClusterOverview]) -> list[dict[str, Any]]:
    """The organization's `issues`, `nodes` or `namespaces`, each with its cluster, in the order of the cluster list.

    Somebody limited to chosen clusters gets only those. The reports are read at most every 5 seconds per organization, not after every push: with hundreds of agents one
    arrives all the time. Which clusters exist, and their names, is read each time."""
    clusters = (
        scoped_query(db, ClusterDB, user)
        .with_entities(ClusterDB.id, ClusterDB.name)
        .order_by(ClusterDB.created_at, ClusterDB.id)
        .all()
    )
    if allowed_clusters(user) is not None:  # only a part: not for the cache that the whole organization shares
        fleet = _read_fleet(db, user, overview_of)
    else:
        fleet = _shared_fleet(db, user, overview_of)
    return [
        {"cluster_id": cid, "cluster_name": cluster_name, **row}
        for cid, cluster_name in clusters
        for row in fleet.get(cid, {}).get(name, [])
    ]


def _shared_fleet(db: Session, user: UserDB, overview_of: Callable[..., ClusterOverview]) -> dict[str, Any]:
    key = f"fleet_lists_{user.org_id}"
    fleet = response_cache.get(key)
    if fleet is None:
        with _reading[hash(user.org_id) % len(_reading)]:
            fleet = response_cache.get(key)
            if fleet is None:
                fleet = _read_fleet(db, user, overview_of)
                response_cache.set(key, fleet, ttl_seconds=_CACHE_SECONDS)
    return fleet


def _severity(row: dict[str, Any]) -> str:
    return "critical" if row["status"] in CRITICAL_STATUSES else "warning"


def filter_failing_pods(
    rows: Iterable[dict[str, Any]], q: str = "", workload: Optional[str] = None, namespace: Optional[str] = None, q_types: Iterable[str] = ()
) -> list[dict[str, Any]]:
    """Failing pods whose cluster, namespace, name, status or severity contains `q`, or whose status is one of
    `q_types`; `workload` is an exact pod or Deployment name."""
    text = q.strip().lower()
    return [
        r
        for r in rows
        if (not namespace or r["namespace"] == namespace)
        and (not workload or workload in (r["pod_name"], infer_deployment_name(r["pod_name"])))
        and (not text or r["status"] in q_types or any(text in v.lower() for v in (r["cluster_name"], r["namespace"], r["pod_name"], r["status"], _severity(r))))
    ]


def filter_nodes(rows: Iterable[dict[str, Any]], q: str = "") -> list[dict[str, Any]]:
    """Nodes whose cluster, name, role, status or Kubernetes version contains `q`."""
    text = q.strip().lower()
    return [r for r in rows if not text or any(text in r[k].lower() for k in ("cluster_name", "name", "role", "status", "kubelet_version"))]


def filter_namespaces(rows: Iterable[dict[str, Any]], q: str = "") -> list[dict[str, Any]]:
    """Namespaces whose cluster or name contains `q`."""
    text = q.strip().lower()
    return [r for r in rows if not text or text in r["cluster_name"].lower() or text in r["namespace"].lower()]


def count_states(rows: Iterable[dict[str, Any]], states: tuple[str, ...]) -> dict[str, int]:
    counts = dict.fromkeys(states, 0)
    for r in rows:
        counts[r["state"]] += 1
    return counts


def _natural(text: str) -> list[tuple[int, int, str]]:
    """Sorts numbers in a text by their value: node-2 before node-10, v1.9 before v1.31."""
    return [(0, int(part), "") if part.isdecimal() else (1, 0, part) for part in re.split(r"([0-9]+)", text.lower()) if part]


def sort_rows(rows: list[dict[str, Any]], key: str, descending: bool, states: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Rows by one field, those without a value last either way; equal ones keep their order. By `state`: the worst first."""

    def value(row: dict[str, Any]) -> Any:
        v = row[key]
        return states.index(v) if key == "state" else _natural(v) if isinstance(v, str) else v

    known = [r for r in rows if r[key] not in (None, "")]
    return sorted(known, key=value, reverse=descending) + [r for r in rows if r[key] in (None, "")]
