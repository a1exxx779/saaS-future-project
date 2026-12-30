"""Integration & Incident lifecycle endpoints: thin HTTP route layer delegating to scorecard, GitOps, and webhook integration services."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.auth import security_bearer
from app.api.cluster_routes import stored_overview
from app.core.rbac import get_scoped_cluster, require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.services.audit import get_client_ip
from app.services.gitops_service import get_argocd_and_flux_controller_status_service
from app.services.incident_story import incident_story
from app.services.remediation_policy import derive_incident_assignee as _derive_incident_assignee
from app.services.scorecard_service import (
    assign_incident_owner_service,
    build_cluster_heartbeat_status,
    get_incident_detail_service,
    list_cluster_workload_changes_service,
    record_cluster_workload_change_service,
)
from app.services.scorecard_service import (
    build_incident_postmortem_markdown as _build_incident_postmortem_markdown,
)
from app.services.webhook_integration_service import (
    ALLOWED_INTEGRATION_PROVIDERS as _ALLOWED_INTEGRATION_PROVIDERS,
)
from app.services.webhook_integration_service import (
    apply_slack_action_decision as _apply_slack_action_decision,
)
from app.services.webhook_integration_service import (
    create_integration_config_service,
    handle_slack_slash_command_service,
    ingest_alertmanager_webhook_service,
    ingest_opsgenie_webhook_service,
    ingest_pagerduty_webhook_service,
    list_integration_configs_service,
    parse_slack_action_body,
    revoke_integration_config_service,
)
from app.services.webhook_integration_service import (
    has_provider_sig_header as _has_provider_sig_header,
)
from app.services.webhook_integration_service import (
    parse_json_model as _parse_json_model,
)
from app.services.webhook_integration_service import (
    resolve_integration_principal as _resolve_integration_principal,
)
from app.services.webhook_integration_service import (
    sync_external_alert_incident as _sync_external_alert_incident,
)
from app.services.webhook_integration_service import (
    verify_opsgenie_signature as _verify_opsgenie_signature,
)
from app.services.webhook_integration_service import (
    verify_pagerduty_signature as _verify_pagerduty_signature,
)
from app.services.webhook_integration_service import (
    verify_provider_signature as _verify_provider_signature,
)
from app.services.webhook_integration_service import (
    verify_slack_signature as _verify_slack_signature,
)

router = APIRouter()

__all__ = [
    "_ALLOWED_INTEGRATION_PROVIDERS",
    "_apply_slack_action_decision",
    "_build_incident_postmortem_markdown",
    "_derive_incident_assignee",
    "_has_provider_sig_header",
    "_parse_json_model",
    "_parse_slack_action_body",
    "_resolve_integration_principal",
    "_sync_external_alert_incident",
    "_verify_opsgenie_signature",
    "_verify_pagerduty_signature",
    "_verify_provider_signature",
    "_verify_slack_signature",
    "router",
]


async def _raw_body(request: Request) -> bytes:
    """The body as it was signed. Read here so the webhooks can be plain functions: those run in the threadpool, where
    waiting for the database doesn't hold up the server's event loop."""
    return await request.body()


class IncidentAssignPayload(BaseModel):
    assigned_to: str


class IntegrationConfigCreate(BaseModel):
    provider: str
    name: str
    signing_secret: Optional[str] = None


class SlackInteractiveApprovalPayload(BaseModel):
    action_id: str
    decision: str  # "approve" | "reject"
    slack_user: str = "slack-operator"


class AlertmanagerAlertItem(BaseModel):
    status: str = "firing"  # "firing" | "resolved"
    labels: dict[str, Any] = {}
    annotations: dict[str, Any] = {}


class AlertmanagerWebhookPayload(BaseModel):
    version: str = "4"
    status: str = "firing"
    cluster_id: Optional[str] = None
    alerts: list[AlertmanagerAlertItem] = []


class PagerDutyWebhookPayload(BaseModel):
    event_action: str = "trigger"  # trigger | acknowledge | resolve
    dedup_key: Optional[str] = None
    cluster_id: Optional[str] = None
    payload: dict[str, Any] = {}


class OpsgenieWebhookPayload(BaseModel):
    action: str = "Create"  # Create | Acknowledge | Close
    cluster_id: Optional[str] = None
    alert: dict[str, Any] = {}


class WorkloadChangePayload(BaseModel):
    pod_name: str
    namespace: str = "default"
    change_type: str = "image_update"  # image_update | configmap_diff | revision_bump
    previous_value: str
    new_value: str
    revision: Optional[str] = None


def _parse_slack_action_body(raw_body: bytes, content_type: str) -> SlackInteractiveApprovalPayload:
    return parse_slack_action_body(raw_body, content_type, SlackInteractiveApprovalPayload)


@router.get("/clusters/{cluster_id}/heartbeat-status")
def get_cluster_onboarding_heartbeat_status(
    cluster_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Live onboarding wizard probe checking whether the cluster has received its first heartbeat."""
    cluster = get_scoped_cluster(db, cluster_id, user)
    return build_cluster_heartbeat_status(cluster)


@router.get("/incidents/{incident_id}")
def get_incident_detail_with_timeline(
    incident_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Returns an incident with its timeline, its fixes and, while it is open, its pod in the cluster's last report."""
    return incident_story(db, incident_id, user, stored_overview)


@router.patch("/incidents/{incident_id}/assign")
def assign_incident_owner(
    incident_id: str,
    payload: IncidentAssignPayload,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Assigns or claims ownership of an incident and logs an ASSIGNED timeline event + audit record."""
    return assign_incident_owner_service(
        db,
        incident_id=incident_id,
        assigned_to_raw=payload.assigned_to,
        user=user,
        client_ip=get_client_ip(request),
    )


@router.get("/incidents/{incident_id}/postmortem")
def export_incident_postmortem(
    incident_id: str,
    format: str = "json",
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Exports an incident postmortem in Markdown (format=md or format=json)."""
    detail = get_incident_detail_service(db, incident_id, user)
    if format.lower() in ("md", "markdown", "text"):
        return PlainTextResponse(content=detail["postmortem_markdown"], media_type="text/markdown")
    return {
        "incident_id": incident_id,
        "shareable_url": detail["shareable_url"],
        "markdown": detail["postmortem_markdown"],
    }


@router.post("/integrations/configs")
def create_integration_config(
    payload: IntegrationConfigCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Creates a per-integration webhook token and optional encrypted provider signing secret (admin only)."""
    return create_integration_config_service(
        db,
        user=user,
        client_ip=get_client_ip(request),
        provider_raw=payload.provider,
        name_raw=payload.name,
        signing_secret=payload.signing_secret,
    )


@router.get("/integrations/configs")
def list_integration_configs(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Lists active and revoked per-integration webhook configs for the caller's org (admin only)."""
    return list_integration_configs_service(db, user)


@router.delete("/integrations/configs/{config_id}")
def revoke_integration_config(
    config_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Revokes a per-integration webhook token (admin only)."""
    return revoke_integration_config_service(
        db,
        config_id=config_id,
        user=user,
        client_ip=get_client_ip(request),
    )


@router.post("/integrations/slack/actions")
def handle_slack_interactive_approval(
    request: Request,
    raw_body: bytes = Depends(_raw_body),
    db: Session = Depends(get_db),
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
):
    """Handles Slack interactive callbacks (native form-urlencoded or JSON) with signature/token verification."""
    user = _resolve_integration_principal(request, raw_body, "slack", db, auth)
    payload = _parse_slack_action_body(raw_body, request.headers.get("content-type", ""))
    return _apply_slack_action_decision(
        action_id=payload.action_id,
        decision_raw=payload.decision,
        slack_user=payload.slack_user,
        request=request,
        db=db,
        user=user,
    )


@router.post("/integrations/slack/commands")
def handle_slack_slash_command(
    request: Request,
    raw_body: bytes = Depends(_raw_body),
    db: Session = Depends(get_db),
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
):
    """Handles native Slack slash commands (e.g. `/zelqora approve <action_id>`) with Slack signature verification."""
    user = _resolve_integration_principal(request, raw_body, "slack", db, auth)
    return handle_slack_slash_command_service(raw_body, request, db, user)


@router.post("/integrations/alertmanager/webhook")
def ingest_prometheus_alertmanager_webhook(
    request: Request,
    raw_body: bytes = Depends(_raw_body),
    db: Session = Depends(get_db),
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
):
    """Ingests standard Prometheus Alertmanager v4 webhook alerts into ZELQORA incidents & timeline."""
    user = _resolve_integration_principal(request, raw_body, "alertmanager", db, auth)
    payload = _parse_json_model(raw_body, AlertmanagerWebhookPayload)
    return ingest_alertmanager_webhook_service(db, user=user, payload=payload)


@router.post("/integrations/pagerduty/webhook")
def ingest_pagerduty_webhook(
    request: Request,
    raw_body: bytes = Depends(_raw_body),
    db: Session = Depends(get_db),
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
):
    """Ingests PagerDuty Events v2 webhooks (trigger/acknowledge/resolve) with signature/token verification."""
    user = _resolve_integration_principal(request, raw_body, "pagerduty", db, auth)
    body = _parse_json_model(raw_body, PagerDutyWebhookPayload)
    return ingest_pagerduty_webhook_service(
        db,
        user=user,
        body=body,
        client_ip=get_client_ip(request),
    )


@router.post("/integrations/opsgenie/webhook")
def ingest_opsgenie_webhook(
    request: Request,
    raw_body: bytes = Depends(_raw_body),
    db: Session = Depends(get_db),
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
):
    """Ingests Opsgenie alert webhooks (Create/Acknowledge/Close) with signature/token verification."""
    user = _resolve_integration_principal(request, raw_body, "opsgenie", db, auth)
    body = _parse_json_model(raw_body, OpsgenieWebhookPayload)
    return ingest_opsgenie_webhook_service(
        db,
        user=user,
        body=body,
        client_ip=get_client_ip(request),
    )


@router.get("/integrations/gitops/controllers")
def get_argocd_and_flux_controller_status(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Returns Argo CD Application and Flux Kustomization controller reconciliation status per cluster."""
    return get_argocd_and_flux_controller_status_service(db, user)


@router.post("/clusters/{cluster_id}/changes")
def record_cluster_workload_change(
    cluster_id: str,
    body: WorkloadChangePayload,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Records an image, ConfigMap, or deployment revision diff so AI root-cause analysis has change context."""
    cluster = get_scoped_cluster(db, cluster_id, user)
    return record_cluster_workload_change_service(
        db,
        cluster=cluster,
        pod_name=body.pod_name,
        namespace=body.namespace,
        change_type=body.change_type,
        previous_value=body.previous_value,
        new_value=body.new_value,
        revision=body.revision,
        user=user,
    )


@router.get("/clusters/{cluster_id}/changes")
def list_cluster_workload_changes(
    cluster_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Lists tracked image/ConfigMap/revision diffs for a cluster."""
    get_scoped_cluster(db, cluster_id, user)
    return list_cluster_workload_changes_service(db, cluster_id)
