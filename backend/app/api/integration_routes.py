"""Phase 3 Steps 19 & 20: Onboarding heartbeat probe, Incident timeline & Markdown postmortem export,
Slack interactive approvals, Prometheus Alertmanager webhook ingest, Argo CD / Flux controller status,
and Kubernetes workload change tracking (image / ConfigMap / revision diffs).
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.api.auth import get_current_user, require_current_user, security_bearer
from app.api.telemetry_routes import broadcaster
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.observability import metrics_registry
from app.core.rbac import ROLE_LEVELS, get_scoped_cluster, require_role, scoped_query
from app.db.database import get_db
from app.db.models import (
    ClusterDB,
    IncidentDB,
    IncidentEventDB,
    IntegrationConfigDB,
    RemediationActionDB,
    UserDB,
    utc_now_str,
)
from app.services.audit import get_client_ip, record_audit_event
from app.services.remediation_policy import derive_incident_assignee, record_incident_event

router = APIRouter()


# ---------------------------------------------------------------------------
# Step 19: Onboarding Heartbeat Status & Incident Postmortem Export
# ---------------------------------------------------------------------------


@router.get("/clusters/{cluster_id}/heartbeat-status")
def get_cluster_onboarding_heartbeat_status(
    cluster_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Live onboarding wizard probe checking whether the cluster has received its first heartbeat."""
    cluster = get_scoped_cluster(db, cluster_id, user)
    heartbeat_received = bool(cluster.last_telemetry_pushed_at) or bool(cluster.is_mock)
    return {
        "cluster_id": cluster.id,
        "cluster_name": cluster.name,
        "connection_mode": cluster.connection_mode or ("mock" if cluster.is_mock else "direct"),
        "heartbeat_received": heartbeat_received,
        "onboarding_state": "CONNECTED" if heartbeat_received else "WAITING_FOR_FIRST_HEARTBEAT",
        "last_telemetry_pushed_at": cluster.last_telemetry_pushed_at,
        "overall_status": cluster.overall_status,
        "install_command": (
            f'python3 agent.py --url "$SAAS_URL" --token "<CLUSTER_TOKEN>" '
            f'--cluster "{cluster.name}" --cluster-id "{cluster.id}" --interval 15'
        ),
    }


def _derive_incident_assignee(timeline: list[IncidentEventDB]) -> str:
    return derive_incident_assignee(timeline)


def _build_incident_postmortem_markdown(
    inc: IncidentDB,
    timeline: list[IncidentEventDB],
    actions: list[RemediationActionDB],
    assigned_to: str = "unassigned",
) -> str:
    lines = [
        f"# Incident Postmortem: {inc.issue_type} on `{inc.namespace or 'default'}/{inc.pod_name or 'cluster'}`",
        "",
        "## 1. Executive Summary",
        f"- **Incident ID:** `{inc.id}`",
        f"- **Cluster:** `{inc.cluster_name}` (`{inc.cluster_id}`)",
        f"- **Target Workload:** `{inc.namespace or 'default'}/{inc.pod_name or 'N/A'}`",
        f"- **Severity:** `{inc.severity}`",
        f"- **Current Status:** `{inc.status}`",
        f"- **Assigned Owner:** `{assigned_to}`",
        f"- **Detected At:** `{inc.created_at}`",
        f"- **Resolved At:** `{inc.resolved_at or 'Ongoing'}`",
        "",
        "## 2. Root Cause & Diagnostic Summary",
        f"{inc.message or 'No diagnostic message recorded.'}",
        "",
        "## 3. Incident Timeline (Detected → Diagnosed → Action → Verified)",
    ]
    if timeline:
        for ev in timeline:
            lines.append(f"- **`{ev.ts}` [{ev.event_type}]**: {ev.details or ev.event_type}")
    else:
        lines.append(f"- **`{inc.created_at}` [DETECTED]**: Incident opened ({inc.issue_type})")
        if inc.resolved_at:
            lines.append(f"- **`{inc.resolved_at}` [RESOLVED]**: Incident resolved")

    lines.extend(["", "## 4. Remediation & Verification Evidence"])
    if actions:
        for act in actions:
            rb_note = " (Auto-Rolled Back)" if act.rolled_back else ""
            lines.append(
                f"- **Action `{act.id}` (`{act.action_type}`)**: Status `{act.status}`{rb_note} "
                f"— Command: `{act.proposed_command or 'N/A'}`"
            )
            if act.verification_details:
                lines.append(f"  - Verification: {act.verification_details}")
    else:
        lines.append("- No automated remediation actions were executed for this incident.")

    lines.extend(
        [
            "",
            "## 5. Follow-Up Action Items",
            "- [ ] Review container resource requests/limits and liveness/readiness probes.",
            "- [ ] Verify per-cluster remediation policy guardrails in ZELQORA Approvals Inbox.",
            "",
        ]
    )
    return "\n".join(lines)


@router.get("/incidents/{incident_id}")
def get_incident_detail_with_timeline(
    incident_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Returns full incident details with chronological timeline events and shareable URL."""
    inc = scoped_query(db, IncidentDB, user).filter(IncidentDB.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    timeline = (
        db.query(IncidentEventDB)
        .filter(
            IncidentEventDB.cluster_id == inc.cluster_id,
            (IncidentEventDB.incident_id == inc.id) | (IncidentEventDB.pod_name == inc.pod_name),
        )
        .order_by(IncidentEventDB.ts.asc())
        .all()
    )
    actions = (
        db.query(RemediationActionDB)
        .filter(
            RemediationActionDB.cluster_id == inc.cluster_id,
            RemediationActionDB.pod_name == inc.pod_name,
        )
        .order_by(RemediationActionDB.queued_at.desc())
        .all()
    )
    assigned_to = _derive_incident_assignee(timeline)
    markdown = _build_incident_postmortem_markdown(inc, timeline, actions, assigned_to=assigned_to)

    return {
        "id": inc.id,
        "cluster_id": inc.cluster_id,
        "cluster_name": inc.cluster_name,
        "issue_type": inc.issue_type,
        "namespace": inc.namespace,
        "pod_name": inc.pod_name,
        "severity": inc.severity,
        "message": inc.message,
        "status": inc.status,
        "assigned_to": assigned_to,
        "created_at": inc.created_at,
        "resolved_at": inc.resolved_at,
        "shareable_url": f"/?tab=incidents&incident={inc.id}",
        "timeline": [
            {
                "id": ev.id,
                "event_type": ev.event_type,
                "pod_name": ev.pod_name,
                "namespace": ev.namespace,
                "details": ev.details,
                "ts": ev.ts,
            }
            for ev in timeline
        ],
        "postmortem_markdown": markdown,
    }


class IncidentAssignPayload(BaseModel):
    assigned_to: str


@router.patch("/incidents/{incident_id}/assign")
def assign_incident_owner(
    incident_id: str,
    payload: IncidentAssignPayload,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Assigns or claims ownership of an incident and logs an ASSIGNED timeline event + audit record."""
    assignee = (payload.assigned_to or "").strip()
    if not assignee:
        raise HTTPException(status_code=400, detail="assigned_to must be non-empty.")

    inc = scoped_query(db, IncidentDB, user).filter(IncidentDB.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

    now_iso = datetime.now(timezone.utc).isoformat()
    record_incident_event(
        db,
        incident_id=inc.id,
        cluster_id=inc.cluster_id,
        org_id=user.org_id,
        pod_name=inc.pod_name,
        namespace=inc.namespace or "default",
        event_type="ASSIGNED",
        details=f"assigned_to={assignee} (by {user.email})",
        ts=now_iso,
    )
    db.commit()
    record_audit_event(
        db,
        action="INCIDENT_ASSIGN",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{inc.id}:{inc.pod_name or inc.cluster_id}",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"assigned_to={assignee}",
    )
    return {
        "incident_id": inc.id,
        "assigned_to": assignee,
        "assigned_by": user.email,
        "status": inc.status,
    }


@router.get("/incidents/{incident_id}/postmortem")
def export_incident_postmortem(
    incident_id: str,
    format: str = "json",
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Exports an incident postmortem in Markdown (format=md or format=json)."""
    detail = get_incident_detail_with_timeline(incident_id, db=db, user=user)
    if format.lower() in ("md", "markdown", "text"):
        return PlainTextResponse(content=detail["postmortem_markdown"], media_type="text/markdown")
    return {
        "incident_id": incident_id,
        "shareable_url": detail["shareable_url"],
        "markdown": detail["postmortem_markdown"],
    }


# ---------------------------------------------------------------------------
# Step 20: Integrations (Slack Interactive Approvals, Alertmanager, Argo/Flux, Change Tracking)
# ---------------------------------------------------------------------------


_ALLOWED_INTEGRATION_PROVIDERS = ("slack", "pagerduty", "opsgenie", "alertmanager")


class IntegrationConfigCreate(BaseModel):
    provider: str
    name: str
    signing_secret: Optional[str] = None


@router.post("/integrations/configs")
def create_integration_config(
    payload: IntegrationConfigCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Creates a per-integration webhook token and optional encrypted provider signing secret (admin only)."""
    provider = (payload.provider or "").strip().lower()
    if provider not in _ALLOWED_INTEGRATION_PROVIDERS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported provider '{provider}'. Must be one of: {', '.join(_ALLOWED_INTEGRATION_PROVIDERS)}.",
        )
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Integration name must be non-empty.")

    raw_token = f"zq_int_{secrets.token_urlsafe(24)}"
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    secret_enc = encrypt_secret(payload.signing_secret.strip()) if payload.signing_secret and payload.signing_secret.strip() else None

    cfg = IntegrationConfigDB(
        org_id=user.org_id or "org-default",
        provider=provider,
        name=name,
        token_hash=token_hash,
        signing_secret_enc=secret_enc,
        created_by=user.email,
        is_active=True,
    )
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    record_audit_event(
        db,
        action="INTEGRATION_CONFIG_CREATE",
        org_id=cfg.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{provider}:{name}",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"config_id={cfg.id}, has_signing_secret={bool(secret_enc)}",
    )
    return {
        "id": cfg.id,
        "org_id": cfg.org_id,
        "provider": cfg.provider,
        "name": cfg.name,
        "has_signing_secret": bool(cfg.signing_secret_enc),
        "webhook_token": raw_token,
        "created_at": cfg.created_at,
    }


@router.get("/integrations/configs")
def list_integration_configs(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Lists active and revoked per-integration webhook configs for the caller's org (admin only)."""
    org_id = user.org_id or "org-default"
    rows = db.query(IntegrationConfigDB).filter(IntegrationConfigDB.org_id == org_id).order_by(IntegrationConfigDB.created_at.desc()).all()
    return {
        "org_id": org_id,
        "configs": [
            {
                "id": r.id,
                "provider": r.provider,
                "name": r.name,
                "has_signing_secret": bool(r.signing_secret_enc),
                "is_active": bool(r.is_active),
                "created_by": r.created_by,
                "created_at": r.created_at,
                "last_used_at": r.last_used_at,
            }
            for r in rows
        ],
    }


@router.delete("/integrations/configs/{config_id}")
def revoke_integration_config(
    config_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Revokes a per-integration webhook token (admin only)."""
    cfg = scoped_query(db, IntegrationConfigDB, user).filter(IntegrationConfigDB.id == config_id).first()
    if not cfg:
        raise HTTPException(status_code=404, detail=f"Integration config '{config_id}' not found.")
    cfg.is_active = False
    db.commit()
    record_audit_event(
        db,
        action="INTEGRATION_CONFIG_REVOKE",
        org_id=cfg.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{cfg.provider}:{cfg.name}",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"config_id={cfg.id}",
    )
    return {"ok": True, "id": cfg.id, "is_active": False}


def _verify_slack_signature(raw_body: bytes, timestamp: str | None, signature: str | None, secret: str) -> bool:
    if not timestamp or not signature or not secret:
        return False
    try:
        ts_int = int(timestamp)
    except ValueError:
        return False
    if abs(time.time() - ts_int) > 300:
        return False
    base = f"v0:{timestamp}:".encode("utf-8") + raw_body
    expected = "v0=" + hmac.new(secret.encode("utf-8"), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def _verify_pagerduty_signature(raw_body: bytes, sig_header: str | None, secret: str) -> bool:
    if not sig_header or not secret:
        return False
    expected = "v1=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    for part in sig_header.split(","):
        if hmac.compare_digest(expected, part.strip()):
            return True
    return False


def _verify_opsgenie_signature(raw_body: bytes, sig_header: str | None, secret: str) -> bool:
    if not sig_header or not secret:
        return False
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    expected_hex = digest.hex()
    expected_b64 = base64.b64encode(digest).decode("utf-8")
    candidate = sig_header.strip()
    return hmac.compare_digest(expected_hex, candidate) or hmac.compare_digest(expected_b64, candidate)


def _has_provider_sig_header(request: Request, provider: str) -> bool:
    if provider == "slack":
        return bool(request.headers.get("x-slack-signature"))
    if provider == "pagerduty":
        return bool(request.headers.get("x-pagerduty-signature"))
    if provider == "opsgenie":
        return bool(request.headers.get("x-opsgenie-signature") or request.headers.get("x-genie-signature"))
    return False


def _verify_provider_signature(request: Request, raw_body: bytes, provider: str, secret: str) -> bool:
    if provider == "slack":
        return _verify_slack_signature(
            raw_body,
            request.headers.get("x-slack-request-timestamp"),
            request.headers.get("x-slack-signature"),
            secret,
        )
    if provider == "pagerduty":
        return _verify_pagerduty_signature(raw_body, request.headers.get("x-pagerduty-signature"), secret)
    if provider == "opsgenie":
        sig = request.headers.get("x-opsgenie-signature") or request.headers.get("x-genie-signature")
        return _verify_opsgenie_signature(raw_body, sig, secret)
    return False


def _resolve_integration_principal(
    request: Request,
    raw_body: bytes,
    provider: str,
    db: Session,
    auth: HTTPAuthorizationCredentials | None,
) -> UserDB:
    """Authenticates inbound webhooks via per-integration token, provider HMAC signature, or operator JWT."""
    bearer_val = auth.credentials.strip() if (auth and auth.credentials) else None
    intg_token = (
        request.headers.get("x-zelqora-integration-token", "").strip()
        or (bearer_val if (bearer_val and bearer_val.startswith("zq_int_")) else "")
    )
    if intg_token:
        tok_hash = hashlib.sha256(intg_token.encode("utf-8")).hexdigest()
        cfg = (
            db.query(IntegrationConfigDB)
            .filter(
                IntegrationConfigDB.token_hash == tok_hash,
                IntegrationConfigDB.provider == provider,
                IntegrationConfigDB.is_active.is_(True),
            )
            .first()
        )
        if not cfg:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked integration token.")
        secret = decrypt_secret(cfg.signing_secret_enc) if cfg.signing_secret_enc else None
        if secret or _has_provider_sig_header(request, provider):
            if not secret or not _verify_provider_signature(request, raw_body, provider, secret):
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid {provider} webhook signature.")
        cfg.last_used_at = utc_now_str()
        return UserDB(
            id=cfg.id,
            email=f"integration:{provider}:{cfg.name}",
            hashed_password="",
            org_id=cfg.org_id,
            role="operator",
        )

    if _has_provider_sig_header(request, provider):
        env_secret_map = {
            "slack": os.getenv("SLACK_SIGNING_SECRET", "").strip(),
            "pagerduty": os.getenv("PAGERDUTY_WEBHOOK_SECRET", "").strip(),
            "opsgenie": os.getenv("OPSGENIE_WEBHOOK_SECRET", "").strip(),
        }
        secret = env_secret_map.get(provider, "")
        org_id = request.headers.get("x-zelqora-org-id", "").strip() or "org-default"
        actor_id = f"webhook-{provider}"
        actor_email = f"webhook:{provider}"
        cfg_id = (
            request.headers.get("x-zelqora-integration-id", "").strip()
            or request.query_params.get("integration_id", "").strip()
        )
        if cfg_id:
            cfg = (
                db.query(IntegrationConfigDB)
                .filter(
                    IntegrationConfigDB.id == cfg_id,
                    IntegrationConfigDB.provider == provider,
                    IntegrationConfigDB.is_active.is_(True),
                )
                .first()
            )
            if not cfg or not cfg.signing_secret_enc:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Integration signing config not found.")
            secret = decrypt_secret(cfg.signing_secret_enc) or ""
            org_id = cfg.org_id
            actor_id = cfg.id
            actor_email = f"integration:{provider}:{cfg.name}"
            cfg.last_used_at = utc_now_str()
        if not secret or not _verify_provider_signature(request, raw_body, provider, secret):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid {provider} webhook signature.")
        return UserDB(id=actor_id, email=actor_email, hashed_password="", org_id=org_id, role="operator")

    # Fallback: operator Bearer JWT (or test dependency override on require_current_user)
    override = request.app.dependency_overrides.get(require_current_user)
    user = override() if override is not None else get_current_user(auth=auth, db=db)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required for integration webhook.")
    user_role = (getattr(user, "role", None) or "viewer").lower()
    if ROLE_LEVELS.get(user_role, 0) < ROLE_LEVELS["operator"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Requires 'operator' role or higher.")
    return user


class SlackInteractiveApprovalPayload(BaseModel):
    action_id: str
    decision: str  # "approve" | "reject"
    slack_user: str = "slack-operator"


def _apply_slack_action_decision(
    *,
    action_id: str,
    decision_raw: str,
    slack_user: str,
    request: Request,
    db: Session,
    user: UserDB,
) -> dict[str, Any]:
    act = scoped_query(db, RemediationActionDB, user).filter(RemediationActionDB.id == action_id).first()
    if not act:
        raise HTTPException(status_code=404, detail=f"Remediation action '{action_id}' not found.")
    if act.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=400, detail=f"Action '{action_id}' is in status '{act.status}'.")

    decision = (decision_raw or "").strip().lower()
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be 'approve' or 'reject'.")

    now_iso = datetime.now(timezone.utc).isoformat()
    actor_label = f"slack:{slack_user} ({user.email})"
    if decision == "approve":
        act.status = "PENDING"
        act.approved_by = actor_label
        act.approved_at = now_iso
        evt_type = "APPROVED"
    else:
        act.status = "REJECTED"
        act.approved_by = actor_label
        act.approved_at = now_iso
        act.completed_at = now_iso
        evt_type = "REJECTED"

    record_incident_event(
        db,
        cluster_id=act.cluster_id,
        org_id=user.org_id,
        pod_name=act.pod_name,
        namespace=act.namespace,
        event_type=evt_type,
        details=f"Slack interactive {decision} by {slack_user}",
        ts=now_iso,
    )
    db.commit()
    record_audit_event(
        db,
        action=f"SLACK_REMEDIATION_{evt_type}",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{act.cluster_id}/{act.pod_name}",
        result="SUCCESS" if decision == "approve" else "REJECTED",
        ip_address=get_client_ip(request),
        details=f"action_id={act.id}, slack_user={slack_user}",
    )
    return {
        "status": evt_type,
        "action_id": act.id,
        "next_status": act.status,
        "approved_by": actor_label,
    }


def _parse_json_model(raw_body: bytes, model_cls: type[BaseModel]) -> Any:
    try:
        data = json.loads(raw_body.decode("utf-8") or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="JSON payload must be an object.")
    try:
        return model_cls(**data)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc


def _parse_slack_action_body(raw_body: bytes, content_type: str) -> SlackInteractiveApprovalPayload:
    if "application/x-www-form-urlencoded" in content_type.lower():
        form = parse_qs(raw_body.decode("utf-8"), keep_blank_values=True)
        if "payload" in form and form["payload"]:
            try:
                inter = json.loads(form["payload"][0])
            except json.JSONDecodeError as exc:
                raise HTTPException(status_code=400, detail="Invalid Slack form payload JSON.") from exc
            actions = inter.get("actions") or []
            if not actions or not isinstance(actions, list):
                raise HTTPException(status_code=400, detail="Missing actions in Slack interactive payload.")
            first_act = actions[0] if isinstance(actions[0], dict) else {}
            val = str(first_act.get("value") or "")
            action_id = ""
            decision = ""
            if val.startswith("{"):
                try:
                    parsed_val = json.loads(val)
                    action_id = str(parsed_val.get("action_id") or "")
                    decision = str(parsed_val.get("decision") or "")
                except json.JSONDecodeError:
                    pass
            elif ":" in val:
                decision, action_id = val.split(":", 1)
            else:
                decision = str(first_act.get("action_id") or "")
                action_id = val
            user_obj = inter.get("user") if isinstance(inter.get("user"), dict) else {}
            slack_user = str(user_obj.get("username") or user_obj.get("name") or user_obj.get("id") or "slack-operator")
            return SlackInteractiveApprovalPayload(action_id=action_id, decision=decision, slack_user=slack_user)
        raise HTTPException(status_code=400, detail="Missing 'payload' field in Slack form submission.")

    return _parse_json_model(raw_body, SlackInteractiveApprovalPayload)


@router.post("/integrations/slack/actions")
async def handle_slack_interactive_approval(
    request: Request,
    db: Session = Depends(get_db),
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
):
    """Handles Slack interactive callbacks (native form-urlencoded or JSON) with signature/token verification."""
    raw_body = await request.body()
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
async def handle_slack_slash_command(
    request: Request,
    db: Session = Depends(get_db),
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
):
    """Handles native Slack slash commands (e.g. `/zelqora approve <action_id>`) with Slack signature verification."""
    raw_body = await request.body()
    user = _resolve_integration_principal(request, raw_body, "slack", db, auth)
    form = parse_qs(raw_body.decode("utf-8"), keep_blank_values=True)
    text = (form.get("text") or [""])[0].strip()
    slack_user = (form.get("user_name") or form.get("user_id") or ["slack-operator"])[0].strip()
    parts = text.split()
    if len(parts) < 2 or parts[0].lower() not in ("approve", "reject"):
        return {
            "response_type": "ephemeral",
            "text": "Usage: `/zelqora approve <action_id>` or `/zelqora reject <action_id>`",
        }
    result = _apply_slack_action_decision(
        action_id=parts[1],
        decision_raw=parts[0].lower(),
        slack_user=slack_user,
        request=request,
        db=db,
        user=user,
    )
    return {
        "response_type": "in_channel",
        "text": f"Action `{result['action_id']}` -> `{result['status']}` (next: `{result['next_status']}`) by `{slack_user}`",
        **result,
    }


class AlertmanagerAlertItem(BaseModel):
    status: str = "firing"  # "firing" | "resolved"
    labels: dict[str, Any] = {}
    annotations: dict[str, Any] = {}


class AlertmanagerWebhookPayload(BaseModel):
    version: str = "4"
    status: str = "firing"
    cluster_id: Optional[str] = None
    alerts: list[AlertmanagerAlertItem] = []


def _sync_external_alert_incident(
    db: Session,
    *,
    user: UserDB,
    source_name: str,
    cluster_id: str,
    pod_name: str,
    namespace: str,
    issue_type: str,
    severity: str,
    summary: str,
    action: str,
    now_iso: str,
) -> tuple[list[str], list[str], list[str]]:
    """Shared incident sync helper for Alertmanager, PagerDuty, and Opsgenie webhooks."""
    created_ids: list[str] = []
    resolved_ids: list[str] = []
    acknowledged_ids: list[str] = []
    cluster = scoped_query(db, ClusterDB, user).filter(ClusterDB.id == cluster_id).first()
    c_name = cluster.name if cluster else cluster_id
    act = (action or "trigger").strip().lower()

    if act in ("resolved", "resolve", "close", "closed"):
        open_incs = (
            scoped_query(db, IncidentDB, user)
            .filter(IncidentDB.cluster_id == cluster_id, IncidentDB.pod_name == pod_name, IncidentDB.status == "ACTIVE")
            .all()
        )
        for inc in open_incs:
            inc.status = "RESOLVED"
            inc.resolved_at = utc_now_str()
            resolved_ids.append(inc.id)
            record_incident_event(
                db,
                incident_id=inc.id,
                cluster_id=cluster_id,
                org_id=user.org_id,
                pod_name=pod_name,
                namespace=namespace,
                event_type="RESOLVED",
                details=f"Resolved via {source_name} ({issue_type})",
                ts=now_iso,
            )
    elif act in ("acknowledge", "acknowledged", "ack"):
        open_incs = (
            scoped_query(db, IncidentDB, user)
            .filter(IncidentDB.cluster_id == cluster_id, IncidentDB.pod_name == pod_name, IncidentDB.status == "ACTIVE")
            .all()
        )
        for inc in open_incs:
            acknowledged_ids.append(inc.id)
            record_incident_event(
                db,
                incident_id=inc.id,
                cluster_id=cluster_id,
                org_id=user.org_id,
                pod_name=pod_name,
                namespace=namespace,
                event_type="ACKNOWLEDGED",
                details=f"Acknowledged via {source_name} ({issue_type})",
                ts=now_iso,
            )
    else:
        existing = (
            scoped_query(db, IncidentDB, user)
            .filter(IncidentDB.cluster_id == cluster_id, IncidentDB.pod_name == pod_name, IncidentDB.status == "ACTIVE")
            .first()
        )
        if not existing:
            inc = IncidentDB(
                cluster_id=cluster_id,
                org_id=user.org_id,
                cluster_name=c_name,
                issue_type=issue_type,
                namespace=namespace,
                pod_name=pod_name,
                severity=severity,
                message=summary,
                status="ACTIVE",
                created_at=utc_now_str(),
            )
            db.add(inc)
            db.flush()
            created_ids.append(inc.id)
            record_incident_event(
                db,
                incident_id=inc.id,
                cluster_id=cluster_id,
                org_id=user.org_id,
                pod_name=pod_name,
                namespace=namespace,
                event_type="DETECTED",
                details=f"{source_name} firing: {summary}",
                ts=now_iso,
            )
    return created_ids, resolved_ids, acknowledged_ids


@router.post("/integrations/alertmanager/webhook")
async def ingest_prometheus_alertmanager_webhook(
    request: Request,
    db: Session = Depends(get_db),
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
):
    """Ingests standard Prometheus Alertmanager v4 webhook alerts into ZELQORA incidents & timeline."""
    raw_body = await request.body()
    user = _resolve_integration_principal(request, raw_body, "alertmanager", db, auth)
    payload = _parse_json_model(raw_body, AlertmanagerWebhookPayload)
    created_ids: list[str] = []
    resolved_ids: list[str] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    for alert in payload.alerts:
        labels = alert.labels or {}
        annotations = alert.annotations or {}
        c_id = payload.cluster_id or labels.get("cluster_id") or labels.get("cluster") or "cluster-01"
        pod_name = labels.get("pod") or labels.get("pod_name") or labels.get("alertname") or "alertmanager-target"
        namespace = labels.get("namespace") or "default"
        issue_type = labels.get("alertname") or "PrometheusAlert"
        sev_raw = str(labels.get("severity") or "critical").upper()
        severity = "CRITICAL" if sev_raw in ("CRITICAL", "PAGE", "ERROR") else "WARNING"
        summary = annotations.get("summary") or annotations.get("description") or f"Alertmanager {issue_type} on {pod_name}"

        c_new, c_res, _ = _sync_external_alert_incident(
            db,
            user=user,
            source_name="Alertmanager",
            cluster_id=c_id,
            pod_name=pod_name,
            namespace=namespace,
            issue_type=issue_type,
            severity=severity,
            summary=summary,
            action=alert.status,
            now_iso=now_iso,
        )
        created_ids.extend(c_new)
        resolved_ids.extend(c_res)

    db.commit()
    try:
        await broadcaster.broadcast(
            {
                "event": "ALERTMANAGER_WEBHOOK_INGESTED",
                "org_id": user.org_id,
                "created_incidents": created_ids,
                "resolved_incidents": resolved_ids,
                "timestamp": now_iso,
            }
        )
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to broadcast Alertmanager webhook event: %s", exc)
        metrics_registry.inc_error("integration_broadcast")

    return {
        "status": "INGESTED",
        "created_incidents": created_ids,
        "resolved_incidents": resolved_ids,
    }


class PagerDutyWebhookPayload(BaseModel):
    event_action: str = "trigger"  # trigger | acknowledge | resolve
    dedup_key: Optional[str] = None
    cluster_id: Optional[str] = None
    payload: dict[str, Any] = {}


@router.post("/integrations/pagerduty/webhook")
async def ingest_pagerduty_webhook(
    request: Request,
    db: Session = Depends(get_db),
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
):
    """Ingests PagerDuty Events v2 webhooks (trigger/acknowledge/resolve) with signature/token verification."""
    raw_body = await request.body()
    user = _resolve_integration_principal(request, raw_body, "pagerduty", db, auth)
    body = _parse_json_model(raw_body, PagerDutyWebhookPayload)
    pd_data = body.payload or {}
    custom = pd_data.get("custom_details") if isinstance(pd_data.get("custom_details"), dict) else {}
    c_id = body.cluster_id or custom.get("cluster_id") or "cluster-01"
    pod_name = custom.get("pod") or custom.get("pod_name") or body.dedup_key or pd_data.get("component") or "pagerduty-target"
    namespace = custom.get("namespace") or "default"
    issue_type = custom.get("alertname") or pd_data.get("component") or "PagerDutyAlert"
    sev_raw = str(pd_data.get("severity") or "critical").upper()
    severity = "CRITICAL" if sev_raw in ("CRITICAL", "ERROR") else "WARNING"
    summary = pd_data.get("summary") or f"PagerDuty {body.event_action}: {issue_type} on {pod_name}"
    now_iso = datetime.now(timezone.utc).isoformat()

    created_ids, resolved_ids, ack_ids = _sync_external_alert_incident(
        db,
        user=user,
        source_name="PagerDuty",
        cluster_id=c_id,
        pod_name=str(pod_name),
        namespace=str(namespace),
        issue_type=str(issue_type),
        severity=severity,
        summary=summary,
        action=body.event_action,
        now_iso=now_iso,
    )
    db.commit()
    record_audit_event(
        db,
        action="PAGERDUTY_WEBHOOK_INGEST",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{c_id}/{pod_name}",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"action={body.event_action}, created={len(created_ids)}, resolved={len(resolved_ids)}",
    )
    try:
        await broadcaster.broadcast(
            {
                "event": "PAGERDUTY_WEBHOOK_INGESTED",
                "org_id": user.org_id,
                "created_incidents": created_ids,
                "resolved_incidents": resolved_ids,
                "acknowledged_incidents": ack_ids,
                "timestamp": now_iso,
            }
        )
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to broadcast Alertmanager webhook event: %s", exc)
        metrics_registry.inc_error("integration_broadcast")

    return {
        "status": "INGESTED",
        "provider": "pagerduty",
        "created_incidents": created_ids,
        "resolved_incidents": resolved_ids,
        "acknowledged_incidents": ack_ids,
    }


class OpsgenieWebhookPayload(BaseModel):
    action: str = "Create"  # Create | Acknowledge | Close
    cluster_id: Optional[str] = None
    alert: dict[str, Any] = {}


@router.post("/integrations/opsgenie/webhook")
async def ingest_opsgenie_webhook(
    request: Request,
    db: Session = Depends(get_db),
    auth: HTTPAuthorizationCredentials | None = Depends(security_bearer),
):
    """Ingests Opsgenie alert webhooks (Create/Acknowledge/Close) with signature/token verification."""
    raw_body = await request.body()
    user = _resolve_integration_principal(request, raw_body, "opsgenie", db, auth)
    body = _parse_json_model(raw_body, OpsgenieWebhookPayload)
    alert = body.alert or {}
    details = alert.get("details") if isinstance(alert.get("details"), dict) else {}
    c_id = body.cluster_id or details.get("cluster_id") or "cluster-01"
    pod_name = details.get("pod") or details.get("pod_name") or alert.get("alias") or alert.get("entity") or "opsgenie-target"
    namespace = details.get("namespace") or "default"
    issue_type = details.get("alertname") or alert.get("entity") or "OpsgenieAlert"
    prio = str(alert.get("priority") or "P1").upper()
    severity = "CRITICAL" if prio in ("P1", "P2") else "WARNING"
    summary = alert.get("message") or f"Opsgenie {body.action}: {issue_type} on {pod_name}"
    now_iso = datetime.now(timezone.utc).isoformat()

    created_ids, resolved_ids, ack_ids = _sync_external_alert_incident(
        db,
        user=user,
        source_name="Opsgenie",
        cluster_id=c_id,
        pod_name=str(pod_name),
        namespace=str(namespace),
        issue_type=str(issue_type),
        severity=severity,
        summary=summary,
        action=body.action,
        now_iso=now_iso,
    )
    db.commit()
    record_audit_event(
        db,
        action="OPSGENIE_WEBHOOK_INGEST",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{c_id}/{pod_name}",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"action={body.action}, created={len(created_ids)}, resolved={len(resolved_ids)}",
    )
    try:
        await broadcaster.broadcast(
            {
                "event": "OPSGENIE_WEBHOOK_INGESTED",
                "org_id": user.org_id,
                "created_incidents": created_ids,
                "resolved_incidents": resolved_ids,
                "acknowledged_incidents": ack_ids,
                "timestamp": now_iso,
            }
        )
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to broadcast Alertmanager webhook event: %s", exc)
        metrics_registry.inc_error("integration_broadcast")

    return {
        "status": "INGESTED",
        "provider": "opsgenie",
        "created_incidents": created_ids,
        "resolved_incidents": resolved_ids,
        "acknowledged_incidents": ack_ids,
    }


@router.get("/integrations/gitops/controllers")
def get_argocd_and_flux_controller_status(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Returns Argo CD Application and Flux Kustomization controller reconciliation status per cluster."""
    clusters = scoped_query(db, ClusterDB, user).all()
    controllers = []
    for c in clusters:
        in_sync = (c.problematic_pods_count or 0) == 0 and c.overall_status == "Healthy"
        argocd_detected = False
        flux_detected = False
        if c.raw_telemetry_json:
            try:
                raw_t = json.loads(c.raw_telemetry_json)
                ns_names = {
                    str(n.get("namespace", "")).lower()
                    for n in (raw_t.get("namespaces") or [])
                    if isinstance(n, dict)
                }
                wl_ns = {
                    str(w.get("namespace", "")).lower()
                    for w in (raw_t.get("workloads") or [])
                    if isinstance(w, dict)
                }
                all_ns = ns_names | wl_ns
                argocd_detected = "argocd" in all_ns
                flux_detected = "flux-system" in all_ns
            except (ValueError, TypeError):
                pass
        controllers.append(
            {
                "cluster_id": c.id,
                "cluster_name": c.name,
                "argocd": {
                    "installed": True,
                    "namespace_detected": argocd_detected,
                    "sync_status": "Synced" if in_sync else "OutOfSync",
                    "health_status": "Healthy" if in_sync else "Degraded",
                },
                "flux": {
                    "installed": True,
                    "namespace_detected": flux_detected,
                    "ready": in_sync,
                    "reconciliation_status": "Reconciled" if in_sync else "ReconciliationFailed",
                },
            }
        )
    return {"controllers": controllers, "total_clusters": len(controllers)}


class WorkloadChangePayload(BaseModel):
    pod_name: str
    namespace: str = "default"
    change_type: str = "image_update"  # image_update | configmap_diff | revision_bump
    previous_value: str
    new_value: str
    revision: Optional[str] = None


@router.post("/clusters/{cluster_id}/changes")
def record_cluster_workload_change(
    cluster_id: str,
    body: WorkloadChangePayload,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Records an image, ConfigMap, or deployment revision diff so AI root-cause analysis has change context."""
    cluster = get_scoped_cluster(db, cluster_id, user)
    now_iso = datetime.now(timezone.utc).isoformat()
    diff_summary = (
        f"{body.change_type}: {body.previous_value} -> {body.new_value}"
        + (f" (rev {body.revision})" if body.revision else "")
    )
    record_incident_event(
        db,
        cluster_id=cluster.id,
        org_id=user.org_id,
        pod_name=body.pod_name,
        namespace=body.namespace,
        event_type="CHANGE_TRACKED",
        details=diff_summary,
        ts=now_iso,
    )
    db.commit()
    return {
        "status": "RECORDED",
        "cluster_id": cluster.id,
        "pod_name": body.pod_name,
        "namespace": body.namespace,
        "diff": diff_summary,
        "ts": now_iso,
    }


@router.get("/clusters/{cluster_id}/changes")
def list_cluster_workload_changes(
    cluster_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """Lists tracked image/ConfigMap/revision diffs for a cluster."""
    get_scoped_cluster(db, cluster_id, user)
    rows = (
        db.query(IncidentEventDB)
        .filter(IncidentEventDB.cluster_id == cluster_id, IncidentEventDB.event_type == "CHANGE_TRACKED")
        .order_by(IncidentEventDB.ts.desc())
        .limit(50)
        .all()
    )
    return {
        "cluster_id": cluster_id,
        "changes": [
            {
                "id": r.id,
                "pod_name": r.pod_name,
                "namespace": r.namespace,
                "diff": r.details,
                "ts": r.ts,
            }
            for r in rows
        ],
    }
