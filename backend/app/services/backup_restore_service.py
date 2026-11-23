"""Domain service for tenant-scoped backup export and restore/import."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.rbac import scoped_query
from app.core.time_utils import parse_utc_datetime, utc_now
from app.db.models import (
    AuditLogDB,
    ClusterDB,
    IncidentDB,
    IncidentMemoryDB,
    RemediationActionDB,
    RemediationPolicyDB,
    UserDB,
)
from app.services.audit import record_audit_event


def export_tenant_backup_bundle_service(
    db: Session,
    *,
    user: UserDB,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    """Exports an org-scoped JSON backup bundle of clusters, policies, incidents, actions, memories, and hash-chained audit logs."""
    org_id = getattr(user, "org_id", None) or "org-default"
    clusters = scoped_query(db, ClusterDB, user).all()
    cluster_ids = {c.id for c in clusters}
    policies = scoped_query(db, RemediationPolicyDB, user).all()
    incidents = scoped_query(db, IncidentDB, user).all()
    actions = scoped_query(db, RemediationActionDB, user).all()
    memories = (
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.cluster_id.in_(cluster_ids)).all()
        if cluster_ids
        else []
    )
    audit_logs = (
        scoped_query(db, AuditLogDB, user).order_by(AuditLogDB.created_at.desc()).limit(500).all()
    )

    exported_at = datetime.now(timezone.utc).isoformat()
    record_audit_event(
        db,
        action="SYSTEM_DATA_EXPORT",
        org_id=org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"org:{org_id}",
        result="SUCCESS",
        ip_address=client_ip,
        details=f"clusters={len(clusters)}, incidents={len(incidents)}, actions={len(actions)}",
    )

    return {
        "org_id": org_id,
        "exported_at": exported_at,
        "counts": {
            "clusters": len(clusters),
            "policies": len(policies),
            "incidents": len(incidents),
            "remediation_actions": len(actions),
            "learned_memories": len(memories),
            "audit_logs": len(audit_logs),
        },
        "clusters": [
            {
                "id": c.id,
                "name": c.name,
                "provider": c.provider,
                "connection_mode": c.connection_mode,
                "overall_status": c.overall_status,
                "total_nodes": c.total_nodes,
                "total_pods": c.total_pods,
                "last_telemetry_pushed_at": c.last_telemetry_pushed_at,
            }
            for c in clusters
        ],
        "policies": [
            {
                "id": p.id,
                "cluster_id": p.cluster_id,
                "mode": p.mode,
                "max_actions_per_hour": p.max_actions_per_hour,
                "updated_at": p.updated_at,
            }
            for p in policies
        ],
        "incidents": [
            {
                "id": i.id,
                "cluster_id": i.cluster_id,
                "cluster_name": i.cluster_name,
                "issue_type": i.issue_type,
                "namespace": i.namespace,
                "pod_name": i.pod_name,
                "severity": i.severity,
                "message": i.message,
                "status": i.status,
                "created_at": i.created_at,
                "resolved_at": i.resolved_at,
            }
            for i in incidents
        ],
        "remediation_actions": [
            {
                "id": a.id,
                "cluster_id": a.cluster_id,
                "action_type": a.action_type,
                "pod_name": a.pod_name,
                "namespace": a.namespace,
                "status": a.status,
                "rolled_back": a.rolled_back,
                "verification_details": a.verification_details,
                "queued_at": a.queued_at,
                "completed_at": a.completed_at,
            }
            for a in actions
        ],
        "learned_memories": [
            {
                "id": m.id,
                "cluster_id": m.cluster_id,
                "error_signature": m.error_signature,
                "root_cause": m.root_cause,
                "recommended_action": m.recommended_action,
                "kubectl_cmd": m.kubectl_cmd,
                "success_count": m.success_count,
                "fail_count": m.fail_count,
                "confidence_score": m.confidence_score,
                "last_applied_at": m.last_applied_at,
            }
            for m in memories
        ],
        "audit_logs": [
            {
                "id": log.id,
                "action": log.action,
                "actor_id": log.actor_id,
                "actor_email": log.actor_email,
                "target": log.target,
                "result": log.result,
                "prev_hash": log.prev_hash,
                "entry_hash": log.entry_hash,
                "created_at": log.created_at,
            }
            for log in audit_logs
        ],
    }


def _assert_not_owned_by_other_org(existing_row: Any, caller_org_id: str, entity_label: str, entity_id: str) -> None:
    if existing_row is None:
        return
    row_org = getattr(existing_row, "org_id", None) or "org-default"
    if row_org != (caller_org_id or "org-default"):
        raise HTTPException(
            status_code=409,
            detail=f"Cannot import {entity_label} '{entity_id}': ID belongs to another organization.",
        )


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def import_tenant_backup_bundle_service(
    db: Session,
    *,
    bundle: dict[str, Any],
    user: UserDB,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    """Restores clusters, policies, incidents, remediation actions, and learned memories from an exported backup bundle into the caller's organization."""
    if not isinstance(bundle, dict):
        raise HTTPException(status_code=400, detail="Backup bundle must be a JSON object.")

    org_id = getattr(user, "org_id", None) or "org-default"
    clusters_in = bundle.get("clusters") or []
    policies_in = bundle.get("policies") or []
    incidents_in = bundle.get("incidents") or []
    actions_in = bundle.get("remediation_actions") or []
    memories_in = bundle.get("learned_memories") or []

    if not all(isinstance(lst, list) for lst in (clusters_in, policies_in, incidents_in, actions_in, memories_in)):
        raise HTTPException(status_code=400, detail="Invalid backup bundle structure: entity collections must be lists.")

    restored_counts = {
        "clusters": 0,
        "policies": 0,
        "incidents": 0,
        "remediation_actions": 0,
        "learned_memories": 0,
    }
    allowed_cluster_ids: set[str] = {c.id for c in scoped_query(db, ClusterDB, user).all()}

    for c_item in clusters_in:
        if not isinstance(c_item, dict) or not c_item.get("id") or not c_item.get("name"):
            continue
        c_id = str(c_item["id"]).strip()
        existing = db.query(ClusterDB).filter(ClusterDB.id == c_id).first()
        _assert_not_owned_by_other_org(existing, org_id, "cluster", c_id)
        if existing is None:
            existing = ClusterDB(
                id=c_id,
                org_id=org_id,
                name=str(c_item["name"]),
                provider=str(c_item.get("provider") or "Kubernetes"),
                connection_mode=str(c_item.get("connection_mode") or "agent-push"),
                overall_status=str(c_item.get("overall_status") or "Healthy"),
                total_nodes=_safe_int(c_item.get("total_nodes"), 0),
                total_pods=_safe_int(c_item.get("total_pods"), 0),
                last_telemetry_pushed_at=parse_utc_datetime(c_item.get("last_telemetry_pushed_at")),
            )
            db.add(existing)
        else:
            existing.name = str(c_item["name"])
            existing.provider = str(c_item.get("provider") or existing.provider or "Kubernetes")
            existing.connection_mode = str(c_item.get("connection_mode") or existing.connection_mode or "agent-push")
            existing.overall_status = str(c_item.get("overall_status") or existing.overall_status or "Healthy")
            existing.total_nodes = _safe_int(c_item.get("total_nodes"), existing.total_nodes or 0)
            existing.total_pods = _safe_int(c_item.get("total_pods"), existing.total_pods or 0)
        allowed_cluster_ids.add(c_id)
        restored_counts["clusters"] += 1

    db.flush()

    for p_item in policies_in:
        if not isinstance(p_item, dict) or not p_item.get("cluster_id"):
            continue
        c_id = str(p_item["cluster_id"]).strip()
        if c_id not in allowed_cluster_ids:
            continue
        existing_pol = db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == c_id).first()
        _assert_not_owned_by_other_org(existing_pol, org_id, "policy", c_id)
        mode_val = str(p_item.get("mode") or "auto").lower()
        if mode_val not in ("auto", "approve", "off"):
            mode_val = "auto"
        max_hr = min(max(_safe_int(p_item.get("max_actions_per_hour"), 6), 1), 100)
        if existing_pol is None:
            p_id = str(p_item.get("id") or "").strip() or None
            if p_id:
                by_id = db.query(RemediationPolicyDB).filter(RemediationPolicyDB.id == p_id).first()
                _assert_not_owned_by_other_org(by_id, org_id, "policy", p_id)
                if by_id is not None:
                    p_id = None
            existing_pol = RemediationPolicyDB(
                **({"id": p_id} if p_id else {}),
                cluster_id=c_id,
                org_id=org_id,
                mode=mode_val,
                max_actions_per_hour=max_hr,
                updated_at=parse_utc_datetime(p_item.get("updated_at")) or utc_now(),
            )
            db.add(existing_pol)
        else:
            existing_pol.mode = mode_val
            existing_pol.max_actions_per_hour = max_hr
            existing_pol.updated_at = utc_now()
        restored_counts["policies"] += 1

    for i_item in incidents_in:
        if not isinstance(i_item, dict) or not i_item.get("id") or not i_item.get("cluster_id"):
            continue
        i_id = str(i_item["id"]).strip()
        c_id = str(i_item["cluster_id"]).strip()
        if c_id not in allowed_cluster_ids:
            continue
        existing_inc = db.query(IncidentDB).filter(IncidentDB.id == i_id).first()
        _assert_not_owned_by_other_org(existing_inc, org_id, "incident", i_id)
        if existing_inc is None:
            db.add(
                IncidentDB(
                    id=i_id,
                    org_id=org_id,
                    cluster_id=c_id,
                    cluster_name=str(i_item.get("cluster_name") or c_id),
                    issue_type=str(i_item.get("issue_type") or "CrashLoopBackOff"),
                    namespace=str(i_item.get("namespace") or "default"),
                    pod_name=str(i_item.get("pod_name") or "workload"),
                    severity=str(i_item.get("severity") or "CRITICAL"),
                    message=str(i_item.get("message") or ""),
                    status=str(i_item.get("status") or "ACTIVE"),
                    created_at=parse_utc_datetime(i_item.get("created_at")) or utc_now(),
                    resolved_at=parse_utc_datetime(i_item.get("resolved_at")),
                )
            )
        else:
            existing_inc.status = str(i_item.get("status") or existing_inc.status)
            existing_inc.resolved_at = parse_utc_datetime(i_item.get("resolved_at")) or existing_inc.resolved_at
        restored_counts["incidents"] += 1

    for a_item in actions_in:
        if not isinstance(a_item, dict) or not a_item.get("id") or not a_item.get("cluster_id"):
            continue
        a_id = str(a_item["id"]).strip()
        c_id = str(a_item["cluster_id"]).strip()
        if c_id not in allowed_cluster_ids:
            continue
        existing_act = db.query(RemediationActionDB).filter(RemediationActionDB.id == a_id).first()
        _assert_not_owned_by_other_org(existing_act, org_id, "remediation_action", a_id)
        if existing_act is None:
            db.add(
                RemediationActionDB(
                    id=a_id,
                    org_id=org_id,
                    cluster_id=c_id,
                    action_type=str(a_item.get("action_type") or "ROLLING_RESTART"),
                    pod_name=str(a_item.get("pod_name") or "workload"),
                    namespace=str(a_item.get("namespace") or "default"),
                    status=str(a_item.get("status") or "COMPLETED"),
                    rolled_back=bool(a_item.get("rolled_back", False)),
                    verification_details=a_item.get("verification_details"),
                    queued_at=parse_utc_datetime(a_item.get("queued_at")) or utc_now(),
                    completed_at=parse_utc_datetime(a_item.get("completed_at")),
                )
            )
        restored_counts["remediation_actions"] += 1

    for m_item in memories_in:
        if not isinstance(m_item, dict) or not m_item.get("cluster_id") or not m_item.get("error_signature"):
            continue
        c_id = str(m_item["cluster_id"]).strip()
        if c_id not in allowed_cluster_ids:
            continue
        sig = str(m_item["error_signature"]).strip()
        existing_mem = (
            db.query(IncidentMemoryDB)
            .filter(IncidentMemoryDB.cluster_id == c_id, IncidentMemoryDB.error_signature == sig)
            .first()
        )
        if existing_mem is None:
            db.add(
                IncidentMemoryDB(
                    cluster_id=c_id,
                    error_signature=sig,
                    root_cause=str(m_item.get("root_cause") or "Restored learned memory"),
                    recommended_action=str(m_item.get("recommended_action") or "restart"),
                    kubectl_cmd=str(m_item.get("kubectl_cmd") or "kubectl rollout restart"),
                    success_count=_safe_int(m_item.get("success_count"), 1),
                    fail_count=_safe_int(m_item.get("fail_count"), 0),
                    confidence_score=_safe_float(m_item.get("confidence_score"), 0.9),
                    last_applied_at=parse_utc_datetime(m_item.get("last_applied_at")) or utc_now(),
                )
            )
        restored_counts["learned_memories"] += 1

    db.commit()

    record_audit_event(
        db,
        action="SYSTEM_DATA_IMPORT",
        org_id=org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"org:{org_id}",
        result="SUCCESS",
        ip_address=client_ip,
        details=(
            f"clusters={restored_counts['clusters']}, "
            f"policies={restored_counts['policies']}, "
            f"incidents={restored_counts['incidents']}"
        ),
    )

    return {
        "status": "RESTORED",
        "org_id": org_id,
        "restored_counts": restored_counts,
        "restored_at": datetime.now(timezone.utc).isoformat(),
    }
