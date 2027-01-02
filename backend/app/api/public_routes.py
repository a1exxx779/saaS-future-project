"""The public API, version 1: what an organization's own scripts may read with an API key (Growth item 4, docs/PUBLIC_API.md).

Every route takes a key, never a person's session, and only reads. The rest of the API belongs to the website and can change at
any time; a key doesn't open it. The answers are described in app.models.public_api.
"""

from __future__ import annotations

from typing import Any, Literal, NamedTuple, Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.openapi.utils import get_openapi
from sqlalchemy.orm import Session

from app.api.cluster_routes import stored_overview
from app.core.cluster_access import limit_session
from app.db.database import get_db
from app.db.models import ApiKeyDB, UserDB
from app.models.public_api import ApiKeyInfo, ClusterDetail, ClusterPage, Costs, FixPage, IncidentDetail, IncidentPage
from app.services import api_keys, public_api
from app.services.audit import get_client_ip
from app.services.cloud_pricing_service import get_org_cost_radar_report_service
from app.services.incident_list import IncidentFilters

PREFIX = "/api/public/v1"
MAX_PAGE = 200
MAX_HOURS = 24 * 366


class Caller(NamedTuple):
    key: ApiKeyDB
    user: UserDB  # a viewer with the key's clusters


def require_api_key(request: Request, response: Response, db: Session = Depends(get_db)) -> Caller:
    header = (request.headers.get("Authorization") or "").strip()
    key = api_keys.authenticate(db, header[7:].strip() if header.lower().startswith("bearer ") else None, get_client_ip(request))
    user = api_keys.reader(key)
    limit_session(db, user)
    response.headers["Cache-Control"] = "no-store"
    return Caller(key, user)


router = APIRouter()
_Limit = Query(50, ge=1, le=MAX_PAGE, description="How many to answer with.")
_Offset = Query(0, ge=0, le=10**9, description="How many to skip.")
_Since = Query(None, ge=1, le=MAX_HOURS, description="Only the last N hours.")
_ClusterId = Query(None, max_length=200)


@router.get("/key", response_model=ApiKeyInfo)
def about_the_key(caller: Caller = Depends(require_api_key)):
    """The key's own name, end date and clusters: to check that it works."""
    return public_api.key_info(caller.key, caller.user)


@router.get("/clusters", response_model=ClusterPage)
def list_clusters(limit: int = _Limit, offset: int = _Offset, caller: Caller = Depends(require_api_key), db: Session = Depends(get_db)):
    """The clusters and how each one is, the oldest first."""
    return public_api.clusters(db, caller.user, stored_overview, limit=limit, offset=offset)


@router.get("/clusters/{cluster_id}", response_model=ClusterDetail)
def get_cluster(cluster_id: str, caller: Caller = Depends(require_api_key), db: Session = Depends(get_db)):
    """One cluster with what fails in it."""
    return public_api.cluster(db, caller.user, stored_overview, cluster_id)


@router.get("/incidents", response_model=IncidentPage)
def list_incidents(
    status: Optional[Literal["open", "resolved"]] = None,
    severity: Optional[Literal["critical", "warning"]] = None,
    cluster_id: Optional[str] = _ClusterId,
    namespace: Optional[str] = Query(None, max_length=253),
    since_hours: Optional[int] = Query(None, ge=1, le=MAX_HOURS, description="Open at some point in the last N hours."),
    limit: int = _Limit,
    offset: int = _Offset,
    caller: Caller = Depends(require_api_key),
    db: Session = Depends(get_db),
):
    """The incidents, the newest first."""
    filters = IncidentFilters(
        status={"open": "ACTIVE", "resolved": "RESOLVED"}.get(status or ""), severity=severity and severity.upper(), cluster_id=cluster_id,
        namespace=namespace, since_hours=since_hours,
    )
    return public_api.incidents(db, caller.user, filters, limit=limit, offset=offset)


@router.get("/incidents/{incident_id}", response_model=IncidentDetail)
def get_incident(incident_id: str, caller: Caller = Depends(require_api_key), db: Session = Depends(get_db)):
    """One incident with its likely cause and its fixes."""
    return public_api.incident(db, caller.user, incident_id)


@router.get("/fixes", response_model=FixPage)
def list_fixes(
    status: Optional[Literal[tuple(dict.fromkeys(public_api.FIX_STATUSES.values()))]] = None,  # type: ignore[valid-type]
    cluster_id: Optional[str] = _ClusterId,
    since_hours: Optional[int] = _Since,
    limit: int = _Limit,
    offset: int = _Offset,
    caller: Caller = Depends(require_api_key),
    db: Session = Depends(get_db),
):
    """The fixes that were proposed, approved or done, the newest first."""
    return public_api.fixes(db, caller.user, cluster_id=cluster_id, status=status, since_hours=since_hours, limit=limit, offset=offset)


@router.get("/costs", response_model=Costs)
async def get_costs(caller: Caller = Depends(require_api_key), db: Session = Depends(get_db)):
    """What the clusters reserve and don't use, as an estimate per month, the most expensive first."""
    return public_api.costs(await get_org_cost_radar_report_service(db, caller.user))


@router.get("/openapi.json", include_in_schema=False)
def description() -> dict[str, Any]:
    """These addresses in the OpenAPI format, for the tools that read it. Open to everybody: it holds nobody's data."""
    document = get_openapi(
        title="ZELQORA public API", version="1", routes=router.routes, servers=[{"url": PREFIX}],
        description="Reads an organization's clusters, incidents, fixes and costs with an API key. Nothing here changes anything.",
    )
    document["components"]["securitySchemes"] = {"apiKey": {"type": "http", "scheme": "bearer"}}
    document["security"] = [{"apiKey": []}]
    return document
