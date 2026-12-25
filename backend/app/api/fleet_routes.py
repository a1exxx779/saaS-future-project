"""The fleet pages' lists: failing pods, nodes and namespaces of every cluster, one page at a time."""

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.cluster_routes import stored_overview
from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.services.fleet_lists import (
    NODE_STATES,
    POD_STATES,
    by_cpu_usage,
    count_states,
    filter_failing_pods,
    filter_nodes,
    fleet_rows,
    sort_rows,
)

router = APIRouter()

Limit = Query(50, ge=1, le=200)
Offset = Query(0, ge=0)
Order = Query("asc", description="`desc` turns the sorting around. Entries without a value stay last.")
# What a list can be sorted by, and the field of its rows.
POD_SORTS = {
    "state": "state", "pod": "pod_name", "status": "status", "cluster": "cluster_name", "namespace": "namespace",
    "node": "node_name", "restarts": "restart_count",
}
NODE_SORTS = {
    "state": "state", "node": "name", "cluster": "cluster_name", "role": "role", "version": "kubelet_version",
    "cpu": "cpu_cores", "memory": "memory_mb",
}


def _page(rows: list[dict[str, Any]], limit: int, offset: int) -> dict[str, Any]:
    return {"total": len(rows), "items": rows[offset : offset + limit]}


def _state_page(
    rows: list[dict[str, Any]], states: tuple[str, ...], state: Optional[str], sort_by: Optional[str], order: str, limit: int, offset: int
) -> dict[str, Any]:
    """A page of the rows in `state`, with how many there are in each state."""
    counts = count_states(rows, states)
    if state:
        rows = [r for r in rows if r["state"] == state]
    if sort_by:
        rows = sort_rows(rows, sort_by, order == "desc", states)
    return {**_page(rows, limit, offset), "counts": counts}


@router.get("/failing-pods")
def list_failing_pods(
    q: str = Query("", max_length=200, description="Text in the cluster, namespace, pod, status or severity."),
    workload: Optional[str] = Query(None, max_length=253, description="Exact pod or Deployment name."),
    namespace: Optional[str] = Query(None, max_length=253),
    state: Optional[Literal["critical", "warning", "offline"]] = Query(None, description="`offline`: its cluster stopped reporting."),
    sort: Optional[Literal["state", "pod", "status", "cluster", "namespace", "node", "restarts"]] = Query(None, description="By `state`: the worst first."),
    order: Literal["asc", "desc"] = Order,
    limit: int = Limit,
    offset: int = Offset,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """The failing pods of every cluster, in the order of the cluster list unless sorted. `counts` has how many are in each
    state, whatever `state` asks for. `GET /clusters/{id}` has their diagnosis."""
    rows = fleet_rows(db, user, "issues", stored_overview)
    found = filter_failing_pods(rows, q, workload, namespace)
    return _state_page(found, POD_STATES, state, POD_SORTS.get(sort or ""), order, limit, offset)


@router.get("/nodes")
def list_nodes(
    q: str = Query("", max_length=200, description="Text in the cluster, node, role, status or Kubernetes version."),
    state: Optional[Literal["not_ready", "ready", "offline"]] = Query(None, description="`offline`: its cluster stopped reporting."),
    sort: Optional[Literal["state", "node", "cluster", "role", "version", "cpu", "memory"]] = Query(None, description="By `state`: the worst first."),
    order: Literal["asc", "desc"] = Order,
    limit: int = Limit,
    offset: int = Offset,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """The nodes of every cluster, in the order of the cluster list unless sorted. `counts` has how many are in each
    state, whatever `state` asks for."""
    rows = filter_nodes(fleet_rows(db, user, "nodes", stored_overview), q)
    return _state_page(rows, NODE_STATES, state, NODE_SORTS.get(sort or ""), order, limit, offset)


@router.get("/namespaces")
def list_namespaces(
    sort: Optional[Literal["cpu"]] = Query(None, description="`cpu`: the most CPU used first, unmeasured last."),
    limit: int = Limit,
    offset: int = Offset,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """The namespaces of every cluster, in the order of the cluster list or by CPU use."""
    rows = fleet_rows(db, user, "namespaces", stored_overview)
    return _page(by_cpu_usage(rows) if sort == "cpu" else rows, limit, offset)
