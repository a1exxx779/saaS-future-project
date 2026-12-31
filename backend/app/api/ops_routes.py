"""Operational endpoints: thin HTTP route layer delegating to remediation, scorecard, security audit, cost radar, and GitOps services."""

from __future__ import annotations

from typing import Optional

import httpx
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.cluster_routes import stored_overview
from app.core.egress import validate_outbound_url
from app.core.rbac import get_scoped_cluster, require_role, scoped_query
from app.db.database import get_db
from app.db.models import ClusterDB, UserDB
from app.services.audit import get_client_ip
from app.services.cloud_pricing_service import get_org_cost_radar_report_service
from app.services.connected_repositories import validate_gitops_repo_url as _validate_gitops_repo_url
from app.services.git_repository import discover_remote_branches
from app.services.gitops_service import detect_gitops_drift_service
from app.services.incident_fixes import attach_fixes
from app.services.incident_list import IncidentFilters, incident_filters, list_org_incidents, summarize_org_incidents
from app.services.remediation_policy import DEFAULT_ALLOWED_ACTIONS, get_cluster_policy
from app.services.remediation_preview import request_dry_run_service
from app.services.remediation_service import (
    approve_remediation_action_service,
    get_cluster_remediation_status_service,
    list_remediation_approvals_service,
    reject_remediation_action_service,
    run_autonomous_ai_cluster_scan_service,
    trigger_self_healing_service,
    update_cluster_policy_service,
)
from app.services.remediation_service import (
    fire_and_forget_broadcast as _fire_and_forget_broadcast,
)
from app.services.scorecard_service import (
    build_cluster_scorecard,
    compute_incident_mttr_and_uptime,
    compute_mttr_breakdown,
    ingest_k8s_event_webhook_service,
    parse_incident_dt,
)
from app.services.security_audit import run_cluster_security_audit

router = APIRouter()

__all__ = [
    "_discover_remote_branches",
    "_fire_and_forget_broadcast",
    "_validate_gitops_repo_url",
    "compute_incident_mttr_and_uptime",
    "compute_mttr_breakdown",
    "parse_incident_dt",
    "router",
]


class K8sEventWebhookPayload(BaseModel):
    cluster_id: str = "cluster-01"
    cluster_name: str = "prod-us-west"
    event_reason: str
    message: str
    namespace: Optional[str] = "default"
    pod_name: Optional[str] = None
    severity: str = "WARNING"


class RemediationPolicyUpdate(BaseModel):
    mode: str = "auto"  # auto | approve | off
    allowed_actions: list[str] = list(DEFAULT_ALLOWED_ACTIONS)
    allowed_namespaces: list[str] = ["*"]
    max_actions_per_hour: int = 6


def _discover_remote_branches(repo_url: str, auth_token: Optional[str] = None) -> list[str]:
    """Compatibility wrapper delegating branch discovery to gitops_service with the route's validator hook."""
    return discover_remote_branches(repo_url, auth_token, validator_fn=validate_outbound_url)


@router.get("/security-audit")
def get_security_audit(db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    clusters = scoped_query(db, ClusterDB, user).all()
    return run_cluster_security_audit(clusters)


@router.post("/clusters/{cluster_id}/self-heal")
@router.post("/clusters/{cluster_id}/heal")
def trigger_self_healing(
    cluster_id: str,
    request: Request,
    pod_name: Optional[str] = None,
    target_resource: Optional[str] = None,
    namespace: str = "default",
    action: Optional[str] = None,
    action_type: Optional[str] = None,
    dry_run: bool = False,
    simulate_error: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    return trigger_self_healing_service(
        db,
        cluster_id=cluster_id,
        user=user,
        client_ip=get_client_ip(request),
        pod_name=pod_name,
        target_resource=target_resource,
        namespace=namespace,
        action=action,
        action_type=action_type,
        dry_run=dry_run,
        simulate_error=simulate_error,
        broadcast_fn=_fire_and_forget_broadcast,
    )


@router.get("/clusters/{cluster_id}/remediation-status")
def get_cluster_remediation_status(
    cluster_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Returns the latest remediation actions and their live verification status for a cluster."""
    get_scoped_cluster(db, cluster_id, user)
    return get_cluster_remediation_status_service(db, cluster_id)


@router.get("/clusters/{cluster_id}/policy")
def get_cluster_remediation_policy(
    cluster_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    cluster = get_scoped_cluster(db, cluster_id, user)
    return get_cluster_policy(db, cluster_id, cluster.org_id)


@router.put("/clusters/{cluster_id}/policy")
def update_cluster_remediation_policy(
    cluster_id: str,
    body: RemediationPolicyUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    cluster = get_scoped_cluster(db, cluster_id, user)
    return update_cluster_policy_service(
        db,
        cluster=cluster,
        user=user,
        client_ip=get_client_ip(request),
        mode=body.mode,
        allowed_actions=body.allowed_actions,
        allowed_namespaces=body.allowed_namespaces,
        max_actions_per_hour=body.max_actions_per_hour,
    )


@router.get("/remediations/approvals")
def list_remediation_approvals(
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Returns pending approval actions and recent reviewed remediations for the user's organization."""
    return list_remediation_approvals_service(db, user, status=status)


@router.post("/remediations/{action_id}/approve")
def approve_remediation_action(
    action_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    return approve_remediation_action_service(
        db,
        action_id=action_id,
        user=user,
        client_ip=get_client_ip(request),
    )


@router.post("/remediations/{action_id}/dry-run")
def request_remediation_dry_run(
    action_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Asks the cluster's agent to check a fix waiting for approval with a server-side dry run (changes nothing)."""
    return request_dry_run_service(db, action_id=action_id, user=user, client_ip=get_client_ip(request))


@router.post("/remediations/{action_id}/reject")
def reject_remediation_action(
    action_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    return reject_remediation_action_service(
        db,
        action_id=action_id,
        user=user,
        client_ip=get_client_ip(request),
    )


@router.post("/clusters/{cluster_id}/ai-scan")
async def trigger_autonomous_ai_cluster_scan(
    cluster_id: str,
    request: Request,
    auto_heal: bool = True,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Actively scans the cluster with the connected AI agent (or built-in SRE engine), diagnoses every failing pod, and queues verified self-healing."""
    return await run_autonomous_ai_cluster_scan_service(
        db,
        cluster_id=cluster_id,
        user=user,
        auto_heal=auto_heal,
    )


@router.get("/cost-radar")
async def get_cost_radar_analysis(db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    return await get_org_cost_radar_report_service(db, user)


@router.get("/scorecard/{cluster_id}")
def get_cluster_scorecard(cluster_id: str, db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    return build_cluster_scorecard(db, cluster_id, user)


@router.get("/incidents")
def list_incidents(
    filters: IncidentFilters = Depends(incident_filters),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    critical_first: bool = Query(False, description="Critical incidents before the others."),
    fixes: bool = Query(False, description="Adds `latest_fix` and `planned_fix` to each incident."),
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """One page of the organization's incidents that match the filters, newest first, each with its owner."""
    rows = list_org_incidents(db, user, filters, limit=limit, offset=offset, critical_first=critical_first)
    return attach_fixes(db, user, rows, stored_overview) if fixes else rows


@router.get("/incidents/summary")
def get_incidents_summary(
    filters: IncidentFilters = Depends(incident_filters),
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """How many open and resolved incidents match the filters, and the clusters, namespaces and owners to filter by."""
    return summarize_org_incidents(db, user, filters)


@router.post("/k8s/events-webhook")
def ingest_kubernetes_event_webhook(
    payload: K8sEventWebhookPayload,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Receives native K8s Warning/Error events from event exporters with < 2ms ingestion."""
    return ingest_k8s_event_webhook_service(db, payload, user, broadcast_fn=_fire_and_forget_broadcast)


@router.get("/gitops/drift")
def detect_gitops_drift(
    repository_id: Optional[str] = None,
    cluster_id: Optional[str] = None,
    branch: Optional[str] = None,
    repo_url: Optional[str] = None,
    manifest_path: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Compares running workloads with the manifests in one connected Git repository (see `git_status`)."""
    return detect_gitops_drift_service(
        db,
        user=user,
        repository_id=repository_id,
        cluster_id=cluster_id,
        branch=branch,
        repo_url=repo_url,
        manifest_path=manifest_path,
        http_get_fn=httpx.get,
        validator_fn=validate_outbound_url,
    )
