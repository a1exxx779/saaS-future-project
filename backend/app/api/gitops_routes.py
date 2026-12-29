"""Thin HTTP router for Argo CD & Flux v2 GitOps controller API configuration, verification, and live status, for removing the Git repository, and
for sending a fix to it as a pull request."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.services.audit import get_client_ip
from app.services.fix_pull_requests import open_pull_request_service, preview_pull_request_service
from app.services.gitops_controllers_service import (
    fetch_live_argocd_applications,
    fetch_live_flux_resources,
    get_org_gitops_controllers_masked,
    get_org_gitops_controllers_raw,
    save_org_gitops_controllers_config,
)
from app.services.gitops_service import get_live_argocd_and_flux_status_service, remove_gitops_repository_service

router = APIRouter()


class GitOpsControllersConfigUpdate(BaseModel):
    argocd_enabled: bool = False
    argocd_url: str = ""
    argocd_token: Optional[str] = None
    flux_enabled: bool = False
    flux_url: str = ""
    flux_token: Optional[str] = None
    flux_namespace: str = "flux-system"


class GitOpsControllersVerifyRequest(BaseModel):
    argocd_url: Optional[str] = None
    argocd_token: Optional[str] = None
    flux_url: Optional[str] = None
    flux_token: Optional[str] = None
    flux_namespace: Optional[str] = None


class PullRequestOpen(BaseModel):
    digest: str  # of the change that was shown


@router.get("/remediations/{action_id}/pull-request")
def preview_remediation_pull_request(
    action_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """The change a pull request with this fix would make in the connected repository, and its text. Writes nothing."""
    return preview_pull_request_service(db, action_id=action_id, user=user)


@router.post("/remediations/{action_id}/pull-request")
def open_remediation_pull_request(
    action_id: str,
    body: PullRequestOpen,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Pushes the change that was shown as a new branch of the connected repository, and opens its pull request."""
    return open_pull_request_service(db, action_id=action_id, digest=body.digest, user=user, client_ip=get_client_ip(request))


@router.delete("/gitops/repository")
def remove_gitops_repository(
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Disconnects the Git repository and deletes its saved access token."""
    return remove_gitops_repository_service(db, user=user, client_ip=get_client_ip(request))


@router.get("/gitops/controllers/config")
def get_gitops_controllers_config(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Returns tenant-scoped Argo CD & Flux API configuration with tokens masked (admin only)."""
    return get_org_gitops_controllers_masked(db, user.org_id)


@router.put("/gitops/controllers/config")
def update_gitops_controllers_config(
    body: GitOpsControllersConfigUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Updates tenant-scoped Argo CD & Flux API configuration (admin only)."""
    return save_org_gitops_controllers_config(
        db,
        org_id=user.org_id,
        payload=body.model_dump(),
        actor=user,
        client_ip=get_client_ip(request),
    )


@router.post("/gitops/controllers/verify")
async def verify_gitops_controllers_connection(
    body: GitOpsControllersVerifyRequest,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Tests live API connectivity against configured or supplied Argo CD and/or Flux endpoints (admin only)."""
    saved = get_org_gitops_controllers_raw(db, user.org_id)
    argocd_url = (body.argocd_url if body.argocd_url is not None else saved["argocd_url"]).strip().rstrip("/")
    argocd_same_target = bool(argocd_url) and argocd_url == saved["argocd_url"].rstrip("/")
    if body.argocd_token and "..." not in body.argocd_token and "••" not in body.argocd_token:
        argocd_tok = body.argocd_token.strip()
    else:
        argocd_tok = saved["argocd_token"] if argocd_same_target else ""

    flux_url = (body.flux_url if body.flux_url is not None else saved["flux_url"]).strip().rstrip("/")
    flux_same_target = bool(flux_url) and flux_url == saved["flux_url"].rstrip("/")
    if body.flux_token and "..." not in body.flux_token and "••" not in body.flux_token:
        flux_tok = body.flux_token.strip()
    else:
        flux_tok = saved["flux_token"] if flux_same_target else ""
    flux_ns = (body.flux_namespace or saved["flux_namespace"] or "flux-system").strip()

    argocd_res = await fetch_live_argocd_applications(argocd_url, argocd_tok) if argocd_url else None
    flux_res = await fetch_live_flux_resources(flux_url, flux_tok, flux_ns) if flux_url else None
    return {
        "argocd": argocd_res,
        "flux": flux_res,
        "success": bool((argocd_res and argocd_res["connected"]) or (flux_res and flux_res["connected"])),
    }


@router.get("/gitops/controllers/live")
async def get_live_gitops_controllers_status(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Returns live Argo CD Applications and Flux Kustomizations/HelmReleases alongside per-cluster status."""
    return await get_live_argocd_and_flux_status_service(db, user)
