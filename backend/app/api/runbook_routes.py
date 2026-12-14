"""Runbooks (v4 item 20): customer-defined fixes made of steps from a fixed set. Thin HTTP layer over
app.services.runbooks. Anyone in the organization can read them, admins define them, operators run them."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.services.audit import get_client_ip
from app.services.runbooks import (
    create_runbook_service,
    delete_runbook_service,
    get_runbook_service,
    list_runbooks_service,
    run_runbook_service,
    update_runbook_service,
)

router = APIRouter()


class RunbookBody(BaseModel):
    name: str = Field(max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    # Checked step by step by app.services.runbooks.normalize_steps (422 with what is wrong).
    steps: list[dict[str, Any]] = Field(max_length=50)
    # Error types (fix-plan kinds) the runbook is proposed for; checked by normalize_triggers.
    triggers: Optional[list[str]] = Field(default=None, max_length=20)
    # On an edit: the version the editor loaded. A newer one on the server answers 409 instead of being overwritten.
    # Optional, so older clients still save (without that check). Ignored on create.
    version: Optional[int] = Field(default=None, ge=1)


class RunbookRunBody(BaseModel):
    cluster_id: str = Field(max_length=128)
    pod_name: str = Field(max_length=253)
    namespace: str = Field(default="default", max_length=253)


@router.get("/runbooks")
def list_runbooks(db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    return list_runbooks_service(db, user)


@router.get("/runbooks/{runbook_id}")
def get_runbook(runbook_id: str, db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    return get_runbook_service(db, runbook_id, user)


@router.post("/runbooks")
def create_runbook(
    body: RunbookBody, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    return create_runbook_service(
        db,
        user=user,
        name=body.name,
        description=body.description,
        steps=body.steps,
        triggers=body.triggers,
        client_ip=get_client_ip(request),
    )


@router.put("/runbooks/{runbook_id}")
def update_runbook(
    runbook_id: str,
    body: RunbookBody,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    return update_runbook_service(
        db,
        runbook_id=runbook_id,
        user=user,
        name=body.name,
        description=body.description,
        steps=body.steps,
        triggers=body.triggers,
        expected_version=body.version,
        client_ip=get_client_ip(request),
    )


@router.delete("/runbooks/{runbook_id}")
def delete_runbook(
    runbook_id: str, request: Request, db: Session = Depends(get_db), user: UserDB = Depends(require_role("admin"))
):
    return delete_runbook_service(db, runbook_id=runbook_id, user=user, client_ip=get_client_ip(request))


@router.post("/runbooks/{runbook_id}/run")
def run_runbook(
    runbook_id: str,
    body: RunbookRunBody,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Starts a run on a pod's workload, through the cluster's remediation policy (it may wait for approval)."""
    return run_runbook_service(
        db,
        runbook_id=runbook_id,
        user=user,
        cluster_id=body.cluster_id,
        pod_name=body.pod_name,
        namespace=body.namespace,
        client_ip=get_client_ip(request),
    )
