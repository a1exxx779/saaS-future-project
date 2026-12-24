"""The fleet pages' lists: failing pods, nodes and namespaces of every cluster, one page at a time."""

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.cluster_routes import stored_overview
from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.services.fleet_lists import by_cpu_usage, filter_failing_pods, fleet_rows

router = APIRouter()

Limit = Query(50, ge=1, le=200)
Offset = Query(0, ge=0)


def _page(rows: list[dict[str, Any]], limit: int, offset: int) -> dict[str, Any]:
    return {"total": len(rows), "items": rows[offset : offset + limit]}


@router.get("/failing-pods")
def list_failing_pods(
    q: str = Query("", max_length=200, description="Text in the cluster, namespace, pod, status or severity."),
    workload: Optional[str] = Query(None, max_length=253, description="Exact pod or Deployment name."),
    namespace: Optional[str] = Query(None, max_length=253),
    limit: int = Limit,
    offset: int = Offset,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """The failing pods of every cluster, in the order of the cluster list. `GET /clusters/{id}` has their diagnosis."""
    rows = fleet_rows(db, user, "issues", stored_overview)
    return _page(filter_failing_pods(rows, q, workload, namespace), limit, offset)


@router.get("/nodes")
def list_nodes(
    limit: int = Limit, offset: int = Offset, db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))
):
    """The nodes of every cluster, in the order of the cluster list."""
    return _page(fleet_rows(db, user, "nodes", stored_overview), limit, offset)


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
