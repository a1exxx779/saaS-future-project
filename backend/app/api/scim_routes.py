"""The SCIM 2.0 API an organization's identity provider calls (roadmap item 22, part D).

Every route here takes a SCIM token, never a user's session. Its admins manage the tokens under /org/scim.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import ScimTokenDB
from app.services import scim, scim_groups
from app.services.audit import get_client_ip


class ScimResponse(JSONResponse):
    media_type = "application/scim+json"


class ScimRoute(APIRoute):
    """Answers refusals in SCIM's error format, which identity providers show to their admins."""

    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def scim_handler(request: Request) -> Response:
            try:
                return await handler(request)
            except scim.ScimError as exc:
                return ScimResponse(scim.error_body(exc.status, exc.detail, exc.scim_type), status_code=exc.status)
            except HTTPException as exc:
                return ScimResponse(scim.error_body(exc.status_code, str(exc.detail)), status_code=exc.status_code, headers=exc.headers)

        return scim_handler


def require_scim_token(request: Request, db: Session = Depends(get_db)) -> ScimTokenDB:
    header = (request.headers.get("Authorization") or "").strip()
    token = scim.authenticate(db, header[7:].strip() if header.lower().startswith("bearer ") else None)
    if token is None:
        raise HTTPException(status_code=401, detail="A valid SCIM token is required.", headers={"WWW-Authenticate": "Bearer"})
    return token


async def scim_body(request: Request) -> dict[str, Any]:
    """The request's JSON object, whatever its Content-Type: identity providers send application/scim+json or
    application/json."""
    try:
        body = json.loads(await request.body())
    except (ValueError, RecursionError) as exc:
        raise scim.ScimError(400, "The request isn't valid JSON.", "invalidSyntax") from exc
    if not isinstance(body, dict):
        raise scim.ScimError(400, "The request must be a JSON object.", "invalidSyntax")
    return body


# The token is checked first, before a body is read.
router = APIRouter(route_class=ScimRoute, default_response_class=ScimResponse, dependencies=[Depends(require_scim_token)])


@router.get("/ServiceProviderConfig")
def service_provider_config():
    return scim.service_provider_config()


@router.get("/ResourceTypes")
def resource_types():
    return scim.resource_types()


@router.get("/Schemas")
def schemas():
    return scim.schemas()


@router.get("/Users")
def list_users(
    # `filter`, `startIndex` and `count` are read as texts, so a bad one gets a SCIM error and not a 422.
    filter: Optional[str] = None,
    startIndex: Optional[str] = None,
    count: Optional[str] = None,
    token: ScimTokenDB = Depends(require_scim_token),
    db: Session = Depends(get_db),
):
    return scim.list_users(db, token.org_id, filter_text=filter, start_index=startIndex, count=count)


@router.post("/Users", status_code=201)
def create_user(
    request: Request,
    response: Response,
    token: ScimTokenDB = Depends(require_scim_token),
    body: dict[str, Any] = Depends(scim_body),
    db: Session = Depends(get_db),
):
    resource = scim.user_resource(db, scim.create_user(db, token, body, get_client_ip(request)))
    response.headers["Location"] = resource["meta"]["location"]
    return resource


@router.get("/Users/{user_id}")
def get_user(user_id: str, token: ScimTokenDB = Depends(require_scim_token), db: Session = Depends(get_db)):
    return scim.user_resource(db, scim.get_user(db, token.org_id, user_id))


@router.put("/Users/{user_id}")
def replace_user(
    user_id: str,
    request: Request,
    token: ScimTokenDB = Depends(require_scim_token),
    body: dict[str, Any] = Depends(scim_body),
    db: Session = Depends(get_db),
):
    staged = scim.staged_from_resource(body)
    return scim.user_resource(db, scim.update_user(db, token, user_id, staged, get_client_ip(request)))


@router.patch("/Users/{user_id}")
def patch_user(
    user_id: str,
    request: Request,
    token: ScimTokenDB = Depends(require_scim_token),
    body: dict[str, Any] = Depends(scim_body),
    db: Session = Depends(get_db),
):
    staged = scim.staged_from_patch(body)
    return scim.user_resource(db, scim.update_user(db, token, user_id, staged, get_client_ip(request)))


@router.delete("/Users/{user_id}", status_code=204)
def delete_user(
    user_id: str, request: Request, token: ScimTokenDB = Depends(require_scim_token), db: Session = Depends(get_db)
):
    scim.delete_user(db, token, user_id, get_client_ip(request))
    return Response(status_code=204)


@router.get("/Groups")
def list_groups(
    filter: Optional[str] = None,
    startIndex: Optional[str] = None,
    count: Optional[str] = None,
    attributes: Optional[str] = None,
    excludedAttributes: Optional[str] = None,
    token: ScimTokenDB = Depends(require_scim_token),
    db: Session = Depends(get_db),
):
    return scim_groups.list_groups(
        db, token.org_id, filter_text=filter, start_index=startIndex, count=count,
        members=scim_groups.shows_members(attributes, excludedAttributes),
    )


@router.post("/Groups", status_code=201)
def create_group(
    request: Request,
    response: Response,
    token: ScimTokenDB = Depends(require_scim_token),
    body: dict[str, Any] = Depends(scim_body),
    db: Session = Depends(get_db),
):
    group = scim_groups.create_group(db, token, body, get_client_ip(request))
    resource = scim_groups.group_resources(db, [group])[0]
    response.headers["Location"] = resource["meta"]["location"]
    return resource


@router.get("/Groups/{group_id}")
def get_group(
    group_id: str,
    attributes: Optional[str] = None,
    excludedAttributes: Optional[str] = None,
    token: ScimTokenDB = Depends(require_scim_token),
    db: Session = Depends(get_db),
):
    group = scim_groups.get_group(db, token.org_id, group_id)
    return scim_groups.group_resources(db, [group], members=scim_groups.shows_members(attributes, excludedAttributes))[0]


@router.put("/Groups/{group_id}")
def replace_group(
    group_id: str,
    request: Request,
    token: ScimTokenDB = Depends(require_scim_token),
    body: dict[str, Any] = Depends(scim_body),
    db: Session = Depends(get_db),
):
    group = scim_groups.update_group(db, token, group_id, scim_groups.from_resource(body), get_client_ip(request))
    return scim_groups.group_resources(db, [group])[0]


@router.patch("/Groups/{group_id}", status_code=204)
def patch_group(
    group_id: str,
    request: Request,
    token: ScimTokenDB = Depends(require_scim_token),
    body: dict[str, Any] = Depends(scim_body),
    db: Session = Depends(get_db),
):
    scim_groups.update_group(db, token, group_id, scim_groups.from_patch(body), get_client_ip(request))
    return Response(status_code=204)


@router.delete("/Groups/{group_id}", status_code=204)
def delete_group(
    group_id: str, request: Request, token: ScimTokenDB = Depends(require_scim_token), db: Session = Depends(get_db)
):
    scim_groups.delete_group(db, token, group_id, get_client_ip(request))
    return Response(status_code=204)
