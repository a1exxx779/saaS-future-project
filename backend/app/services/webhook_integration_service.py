"""Domain service for external webhook integrations (Slack, Alertmanager, PagerDuty, Opsgenie) and HMAC authentication."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import parse_qs

from fastapi import HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.api.auth import get_current_user, require_current_user
from app.api.telemetry_routes import broadcaster
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.observability import metrics_registry
from app.core.rbac import ROLE_LEVELS, scoped_query
from app.core.replay_guard import claim_once
from app.db.models import (
    ClusterDB,
    IncidentDB,
    IntegrationConfigDB,
    RemediationActionDB,
    UserDB,
    utc_now_str,
)
from app.services.audit import get_client_ip, record_audit_event
from app.services.incidents import same_pod
from app.services.remediation_policy import (
    claim_fix_status,
    lock_cluster,
    record_incident_event,
    runs_no_agent_demo,
    simulate_demo_fix,
)
from app.services.secret_masking import mask_text
from app.services.stale_fixes import expire_if_stale

logger = logging.getLogger(__name__)

ALLOWED_INTEGRATION_PROVIDERS = ("slack", "pagerduty", "opsgenie", "alertmanager")


def create_integration_config_service(
    db: Session,
    *,
    user: UserDB,
    client_ip: Optional[str],
    provider_raw: str,
    name_raw: str,
    signing_secret: Optional[str] = None,
) -> dict[str, Any]:
    """Creates a per-integration webhook token and optional encrypted provider signing secret."""
    provider = (provider_raw or "").strip().lower()
    if provider not in ALLOWED_INTEGRATION_PROVIDERS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported provider '{provider}'. Must be one of: {', '.join(ALLOWED_INTEGRATION_PROVIDERS)}.",
        )
    name = (name_raw or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Integration name must be non-empty.")

    raw_token = f"zq_int_{secrets.token_urlsafe(24)}"
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    secret_enc = (
        encrypt_secret(signing_secret.strip())
        if signing_secret and signing_secret.strip()
        else None
    )

    cfg = IntegrationConfigDB(
        org_id=user.org_id,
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
        ip_address=client_ip,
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


def list_integration_configs_service(db: Session, user: UserDB) -> dict[str, Any]:
    """Lists active and revoked per-integration webhook configs for the caller's org."""
    org_id = user.org_id
    rows = (
        db.query(IntegrationConfigDB)
        .filter(IntegrationConfigDB.org_id == org_id)
        .order_by(IntegrationConfigDB.created_at.desc())
        .all()
    )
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


def revoke_integration_config_service(
    db: Session,
    *,
    config_id: str,
    user: UserDB,
    client_ip: Optional[str],
) -> dict[str, Any]:
    """Revokes a per-integration webhook token."""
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
        ip_address=client_ip,
        details=f"config_id={cfg.id}",
    )
    return {"ok": True, "id": cfg.id, "is_active": False}


SLACK_TIMESTAMP_TOLERANCE_SECONDS = 300


def verify_slack_signature(raw_body: bytes, timestamp: str | None, signature: str | None, secret: str) -> bool:
    if not timestamp or not signature or not secret:
        return False
    try:
        ts_int = int(timestamp)
    except ValueError:
        return False
    if abs(time.time() - ts_int) > SLACK_TIMESTAMP_TOLERANCE_SECONDS:
        return False
    base = f"v0:{timestamp}:".encode("utf-8") + raw_body
    expected = "v0=" + hmac.new(secret.encode("utf-8"), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def verify_pagerduty_signature(raw_body: bytes, sig_header: str | None, secret: str) -> bool:
    if not sig_header or not secret:
        return False
    expected = "v1=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    for part in sig_header.split(","):
        if hmac.compare_digest(expected, part.strip()):
            return True
    return False


def verify_opsgenie_signature(raw_body: bytes, sig_header: str | None, secret: str) -> bool:
    if not sig_header or not secret:
        return False
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    expected_hex = digest.hex()
    expected_b64 = base64.b64encode(digest).decode("utf-8")
    candidate = sig_header.strip()
    return hmac.compare_digest(expected_hex, candidate) or hmac.compare_digest(expected_b64, candidate)


def has_provider_sig_header(request: Request, provider: str) -> bool:
    if provider == "slack":
        return bool(request.headers.get("x-slack-signature"))
    if provider == "pagerduty":
        return bool(request.headers.get("x-pagerduty-signature"))
    if provider == "opsgenie":
        return bool(request.headers.get("x-opsgenie-signature") or request.headers.get("x-genie-signature"))
    return False


def verify_provider_signature(request: Request, raw_body: bytes, provider: str, secret: str) -> bool:
    if provider == "slack":
        ts = request.headers.get("x-slack-request-timestamp")
        sig = request.headers.get("x-slack-signature")
        if not verify_slack_signature(raw_body, ts, sig, secret):
            return False
        # A valid signature can be replayed inside the timestamp window; accept each (timestamp, signature) once.
        # The claim outlives the window on both sides, so a replay can never come back after it expires.
        if not claim_once("slack", f"{ts}:{(sig or '').strip()}", 2 * SLACK_TIMESTAMP_TOLERANCE_SECONDS + 60):
            logger.warning("Rejected replayed Slack webhook (timestamp=%s)", ts)
            return False
        return True
    if provider == "pagerduty":
        return verify_pagerduty_signature(raw_body, request.headers.get("x-pagerduty-signature"), secret)
    if provider == "opsgenie":
        sig = request.headers.get("x-opsgenie-signature") or request.headers.get("x-genie-signature")
        return verify_opsgenie_signature(raw_body, sig, secret)
    return False


def resolve_integration_principal(
    request: Request,
    raw_body: bytes,
    provider: str,
    db: Session,
    auth: HTTPAuthorizationCredentials | None,
) -> UserDB:
    """Authenticates inbound webhooks via per-integration token, tenant-bound provider HMAC signature, or operator JWT."""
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
        if secret or has_provider_sig_header(request, provider):
            if not secret or not verify_provider_signature(request, raw_body, provider, secret):
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid {provider} webhook signature.")
        cfg.last_used_at = utc_now_str()
        return UserDB(
            id=cfg.id,
            email=f"integration:{provider}:{cfg.name}",
            hashed_password="",
            org_id=cfg.org_id,
            role="operator",
        )

    if has_provider_sig_header(request, provider):
        cfg_id = (
            request.headers.get("x-zelqora-integration-id", "").strip()
            or request.query_params.get("integration_id", "").strip()
        )
        if not cfg_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Tenant-bound integration_id or integration token is required for signed provider webhooks.",
            )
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
        if not secret or not verify_provider_signature(request, raw_body, provider, secret):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid {provider} webhook signature.")
        cfg.last_used_at = utc_now_str()
        return UserDB(
            id=cfg.id,
            email=f"integration:{provider}:{cfg.name}",
            hashed_password="",
            org_id=cfg.org_id,
            role="operator",
        )

    override = request.app.dependency_overrides.get(require_current_user)
    user = override() if override is not None else get_current_user(auth=auth, db=db)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required for integration webhook.")
    user_role = (getattr(user, "role", None) or "viewer").lower()
    if ROLE_LEVELS.get(user_role, 0) < ROLE_LEVELS["operator"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Requires 'operator' role or higher.")
    return user


def apply_slack_action_decision(
    *,
    action_id: str,
    decision_raw: str,
    slack_user: str,
    request: Request,
    db: Session,
    user: UserDB,
) -> dict[str, Any]:
    """Approves or rejects a remediation action via a verified Slack interactive callback or slash command."""
    act = scoped_query(db, RemediationActionDB, user).filter(RemediationActionDB.id == action_id).first()
    if not act:
        raise HTTPException(status_code=404, detail=f"Remediation action '{action_id}' not found.")
    if act.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=400, detail=f"Action '{action_id}' is in status '{act.status}'.")

    decision = (decision_raw or "").strip().lower()
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be 'approve' or 'reject'.")
    if decision == "approve":
        stale = expire_if_stale(db, act)
        if stale:
            record_audit_event(
                db,
                action="SLACK_REMEDIATION_APPROVED",
                org_id=user.org_id,
                actor_id=user.id,
                actor_email=user.email,
                target=f"{act.cluster_id}/{act.pod_name}",
                result="EXPIRED",
                ip_address=get_client_ip(request),
                details=f"action_id={act.id}, slack_user={slack_user}",
            )
            raise HTTPException(status_code=409, detail=stale)

    now_iso = datetime.now(timezone.utc).isoformat()
    actor_label = f"slack:{slack_user} ({user.email})"
    if decision == "approve":
        values = {"status": "PENDING", "approved_by": actor_label, "approved_at": now_iso}
        evt_type = "APPROVED"
    else:
        values = {"status": "REJECTED", "approved_by": actor_label, "approved_at": now_iso, "completed_at": now_iso}
        evt_type = "REJECTED"
    # As on the Approvals page: only the first of two decisions read at once takes effect.
    if not claim_fix_status(db, act, ("PENDING_APPROVAL",), values):
        db.rollback()
        raise HTTPException(status_code=409, detail=f"Action '{action_id}' was decided by someone else in the meantime.")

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
    if decision == "approve":
        cluster = db.query(ClusterDB).filter(ClusterDB.id == act.cluster_id).first()
        if runs_no_agent_demo(cluster):
            simulate_demo_fix(db, act.cluster_id, act.pod_name, act, utc_now_str())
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


def parse_json_model(raw_body: bytes, model_cls: type[BaseModel]) -> Any:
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


def parse_slack_action_body(
    raw_body: bytes,
    content_type: str,
    model_cls: type[BaseModel],
) -> Any:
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
            slack_user = str(
                user_obj.get("username") or user_obj.get("name") or user_obj.get("id") or "slack-operator"
            )
            return model_cls(action_id=action_id, decision=decision, slack_user=slack_user)
        raise HTTPException(status_code=400, detail="Missing 'payload' field in Slack form submission.")

    return parse_json_model(raw_body, model_cls)


def handle_slack_slash_command_service(
    raw_body: bytes,
    request: Request,
    db: Session,
    user: UserDB,
) -> dict[str, Any]:
    """Parses and executes a Slack slash command (`/zelqora approve|reject <action_id>`)."""
    form = parse_qs(raw_body.decode("utf-8"), keep_blank_values=True)
    text = (form.get("text") or [""])[0].strip()
    slack_user = (form.get("user_name") or form.get("user_id") or ["slack-operator"])[0].strip()
    parts = text.split()
    if len(parts) < 2 or parts[0].lower() not in ("approve", "reject"):
        return {
            "response_type": "ephemeral",
            "text": "Usage: `/zelqora approve <action_id>` or `/zelqora reject <action_id>`",
        }
    result = apply_slack_action_decision(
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


def sync_external_alert_incident(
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
    if cluster is None:
        raise HTTPException(status_code=404, detail=f"Cluster '{cluster_id}' not found in your organization.")
    c_name = cluster.name
    act = (action or "trigger").strip().lower()
    summary = mask_text(summary) or ""

    if act in ("resolved", "resolve", "close", "closed"):
        open_incs = (
            scoped_query(db, IncidentDB, user)
            .filter(IncidentDB.cluster_id == cluster_id, same_pod(namespace, pod_name), IncidentDB.status == "ACTIVE")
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
            .filter(IncidentDB.cluster_id == cluster_id, same_pod(namespace, pod_name), IncidentDB.status == "ACTIVE")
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
        # Read, then opened if missing: one request at a time per cluster (PostgreSQL), as for agent pushes.
        lock_cluster(db, cluster_id)
        existing = (
            scoped_query(db, IncidentDB, user)
            .filter(IncidentDB.cluster_id == cluster_id, same_pod(namespace, pod_name), IncidentDB.status == "ACTIVE")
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


def _alert_cluster_id(payload: Any, labels: dict) -> str:
    return payload.cluster_id or labels.get("cluster_id") or labels.get("cluster") or "cluster-01"


async def ingest_alertmanager_webhook_service(
    db: Session,
    *,
    user: UserDB,
    payload: Any,
) -> dict[str, Any]:
    """Ingests Prometheus Alertmanager v4 webhook alerts into ZELQORA incidents & timeline."""
    created_ids: list[str] = []
    resolved_ids: list[str] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    # One webhook can carry alerts for several clusters: their locks are taken up front in one order, so two webhooks
    # naming the same clusters in another order can't deadlock.
    for c_id in sorted({_alert_cluster_id(payload, alert.labels or {}) for alert in payload.alerts}):
        lock_cluster(db, c_id)
    for alert in payload.alerts:
        labels = alert.labels or {}
        annotations = alert.annotations or {}
        c_id = _alert_cluster_id(payload, labels)
        pod_name = labels.get("pod") or labels.get("pod_name") or labels.get("alertname") or "alertmanager-target"
        namespace = labels.get("namespace") or "default"
        issue_type = labels.get("alertname") or "PrometheusAlert"
        sev_raw = str(labels.get("severity") or "critical").upper()
        severity = "CRITICAL" if sev_raw in ("CRITICAL", "PAGE", "ERROR") else "WARNING"
        summary = (
            annotations.get("summary")
            or annotations.get("description")
            or f"Alertmanager {issue_type} on {pod_name}"
        )

        c_new, c_res, _ = sync_external_alert_incident(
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
        logger.warning("Failed to broadcast Alertmanager webhook event: %s", exc)
        metrics_registry.inc_error("integration_broadcast")

    return {
        "status": "INGESTED",
        "created_incidents": created_ids,
        "resolved_incidents": resolved_ids,
    }


async def ingest_pagerduty_webhook_service(
    db: Session,
    *,
    user: UserDB,
    body: Any,
    client_ip: Optional[str],
) -> dict[str, Any]:
    """Ingests PagerDuty Events v2 webhooks (trigger/acknowledge/resolve)."""
    pd_data = body.payload or {}
    custom = pd_data.get("custom_details") if isinstance(pd_data.get("custom_details"), dict) else {}
    c_id = body.cluster_id or custom.get("cluster_id") or "cluster-01"
    pod_name = (
        custom.get("pod") or custom.get("pod_name") or body.dedup_key or pd_data.get("component") or "pagerduty-target"
    )
    namespace = custom.get("namespace") or "default"
    issue_type = custom.get("alertname") or pd_data.get("component") or "PagerDutyAlert"
    sev_raw = str(pd_data.get("severity") or "critical").upper()
    severity = "CRITICAL" if sev_raw in ("CRITICAL", "ERROR") else "WARNING"
    summary = pd_data.get("summary") or f"PagerDuty {body.event_action}: {issue_type} on {pod_name}"
    now_iso = datetime.now(timezone.utc).isoformat()

    created_ids, resolved_ids, ack_ids = sync_external_alert_incident(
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
        ip_address=client_ip,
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
        logger.warning("Failed to broadcast PagerDuty webhook event: %s", exc)
        metrics_registry.inc_error("integration_broadcast")

    return {
        "status": "INGESTED",
        "provider": "pagerduty",
        "created_incidents": created_ids,
        "resolved_incidents": resolved_ids,
        "acknowledged_incidents": ack_ids,
    }


async def ingest_opsgenie_webhook_service(
    db: Session,
    *,
    user: UserDB,
    body: Any,
    client_ip: Optional[str],
) -> dict[str, Any]:
    """Ingests Opsgenie alert webhooks (Create/Acknowledge/Close)."""
    alert = body.alert or {}
    details = alert.get("details") if isinstance(alert.get("details"), dict) else {}
    c_id = body.cluster_id or details.get("cluster_id") or "cluster-01"
    pod_name = (
        details.get("pod") or details.get("pod_name") or alert.get("alias") or alert.get("entity") or "opsgenie-target"
    )
    namespace = details.get("namespace") or "default"
    issue_type = details.get("alertname") or alert.get("entity") or "OpsgenieAlert"
    prio = str(alert.get("priority") or "P1").upper()
    severity = "CRITICAL" if prio in ("P1", "P2") else "WARNING"
    summary = alert.get("message") or f"Opsgenie {body.action}: {issue_type} on {pod_name}"
    now_iso = datetime.now(timezone.utc).isoformat()

    created_ids, resolved_ids, ack_ids = sync_external_alert_incident(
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
        ip_address=client_ip,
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
        logger.warning("Failed to broadcast Opsgenie webhook event: %s", exc)
        metrics_registry.inc_error("integration_broadcast")

    return {
        "status": "INGESTED",
        "provider": "opsgenie",
        "created_incidents": created_ids,
        "resolved_incidents": resolved_ids,
        "acknowledged_incidents": ack_ids,
    }
