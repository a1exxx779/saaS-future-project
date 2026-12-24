"""Domain service for tenant-scoped backup export and restore/import."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.rbac import scoped_query
from app.core.time_utils import format_utc_iso, parse_utc_datetime, utc_now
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
from app.services.plans import require_room_for_clusters
from app.services.secret_masking import mask_text
from app.services.workload_owner import owner_of

_VALID_POLICY_ACTIONS = ("restart", "scale_memory", "rollback", "delete", "clear_finalizers", "coredns_reload")


def _safe_json_list(raw: Any, default: list[str]) -> list[str]:
    if isinstance(raw, list):
        return [str(x) for x in raw if isinstance(x, (str, int))]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x) for x in parsed if isinstance(x, (str, int))]
        except (ValueError, TypeError):
            return list(default)
    return list(default)


def _memory_scope_query(db: Session, org_id: str, cluster_ids: set[str]):
    q = db.query(IncidentMemoryDB)
    if cluster_ids:
        return q.filter((IncidentMemoryDB.org_id == org_id) | (IncidentMemoryDB.cluster_id.in_(cluster_ids)))
    return q.filter(IncidentMemoryDB.org_id == org_id)


def export_tenant_backup_bundle_service(
    db: Session,
    *,
    user: UserDB,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    """Exports an org-scoped JSON backup bundle of clusters, policies, incidents, actions, memories, and hash-chained audit logs."""
    org_id = user.org_id
    clusters = scoped_query(db, ClusterDB, user).all()
    cluster_ids = {c.id for c in clusters}
    policies = scoped_query(db, RemediationPolicyDB, user).all()
    incidents = scoped_query(db, IncidentDB, user).all()
    actions = scoped_query(db, RemediationActionDB, user).all()
    memories = [
        m
        for m in _memory_scope_query(db, org_id, cluster_ids).all()
        if m.org_id == org_id or (m.cluster_id in cluster_ids)
    ]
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
                "allowed_actions": _safe_json_list(p.allowed_actions_json, list(_VALID_POLICY_ACTIONS)),
                "allowed_namespaces": _safe_json_list(p.allowed_namespaces_json, ["*"]),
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
                "owner_kind": i.owner_kind,
                "owner_name": i.owner_name,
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
                "owner_kind": a.owner_kind,
                "owner_name": a.owner_name,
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
                "pod_name": m.pod_name,
                "namespace": m.namespace,
                "root_cause": m.root_cause,
                "suggested_action": m.suggested_action,
                "kubectl_fix_cmd": m.kubectl_fix_cmd,
                "success_count": m.success_count,
                "fail_count": m.fail_count,
                "confidence_score": m.confidence_score,
                "learned_insights": m.learned_insights,
                "last_applied_at": m.last_applied_at,
            }
            for m in memories
        ],
        "audit_logs": [
            {
                "id": log.id,
                "org_id": log.org_id or org_id,
                "action": log.action,
                "actor_id": log.actor_id,
                "actor_email": log.actor_email,
                "target": log.target,
                "result": log.result,
                "ip_address": log.ip_address,
                "details": log.details,
                "prev_hash": log.prev_hash,
                "entry_hash": log.entry_hash,
                "created_at": format_utc_iso(log.created_at),
            }
            for log in audit_logs
        ],
    }


def _assert_not_owned_by_other_org(existing_row: Any, caller_org_id: str, entity_label: str, entity_id: str) -> None:
    if existing_row is None:
        return
    row_org = existing_row.org_id
    if row_org != caller_org_id:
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


def _normalize_confidence_score(val: Any, default: int = 90) -> int:
    """Coerces legacy float (0.0-1.0) or integer (0-100) confidence values into an int clamped to 0-100."""
    f = _safe_float(val, float(default))
    if 0.0 < f <= 1.0 and not (isinstance(val, int) and not isinstance(val, bool)):
        f = f * 100.0
    return int(round(min(100.0, max(0.0, f))))


def _dedupe_by_key(items: list[Any], key_fn) -> list[dict[str, Any]]:
    """Keeps only the LAST occurrence of each key so duplicate IDs inside one bundle never trigger IntegrityError."""
    seen: dict[Any, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        k = key_fn(item)
        if k is None or k == "":
            continue
        seen.pop(k, None)
        seen[k] = item
    return list(seen.values())


def _is_demo_item(item: dict[str, Any]) -> bool:
    return item.get("connection_mode") == "mock" and not item.get("last_telemetry_pushed_at")


def _count_new_real_clusters(db: Session, clusters_in: list[dict[str, Any]]) -> int:
    ids = {str(c["id"]).strip() for c in clusters_in if c.get("id") and c.get("name") and not _is_demo_item(c)}
    return sum(1 for c_id in ids if db.query(ClusterDB.id).filter(ClusterDB.id == c_id).first() is None)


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

    org_id = user.org_id
    clusters_in = bundle.get("clusters") or []
    policies_in = bundle.get("policies") or []
    incidents_in = bundle.get("incidents") or []
    actions_in = bundle.get("remediation_actions") or []
    memories_in = bundle.get("learned_memories") or []

    if not all(isinstance(lst, list) for lst in (clusters_in, policies_in, incidents_in, actions_in, memories_in)):
        raise HTTPException(status_code=400, detail="Invalid backup bundle structure: entity collections must be lists.")

    clusters_in = _dedupe_by_key(clusters_in, lambda i: str(i.get("id") or "").strip())
    policies_in = _dedupe_by_key(policies_in, lambda i: str(i.get("cluster_id") or "").strip())
    incidents_in = _dedupe_by_key(incidents_in, lambda i: str(i.get("id") or "").strip())
    actions_in = _dedupe_by_key(actions_in, lambda i: str(i.get("id") or "").strip())
    memories_in = _dedupe_by_key(
        memories_in,
        lambda i: (str(i.get("cluster_id") or "").strip(), str(i.get("error_signature") or "").strip())
        if i.get("cluster_id") and i.get("error_signature")
        else None,
    )

    restored_counts = {
        "clusters": 0,
        "policies": 0,
        "incidents": 0,
        "remediation_actions": 0,
        "learned_memories": 0,
    }
    # All or nothing: a bundle with more clusters than the plan has room for is refused before anything is restored.
    require_room_for_clusters(db, org_id, adding=_count_new_real_clusters(db, clusters_in))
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
                is_mock=_is_demo_item(c_item),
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
        actions_raw = _safe_json_list(p_item.get("allowed_actions"), [])
        allowed_actions = [a for a in actions_raw if a in _VALID_POLICY_ACTIONS]
        namespaces_raw = _safe_json_list(p_item.get("allowed_namespaces"), [])
        allowed_namespaces = [n.strip() for n in namespaces_raw if n and n.strip()][:100]
        has_actions = "allowed_actions" in p_item
        has_namespaces = "allowed_namespaces" in p_item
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
                allowed_actions_json=json.dumps(allowed_actions or list(_VALID_POLICY_ACTIONS)),
                allowed_namespaces_json=json.dumps(allowed_namespaces or ["*"]),
                max_actions_per_hour=max_hr,
                updated_at=parse_utc_datetime(p_item.get("updated_at")) or utc_now(),
            )
            db.add(existing_pol)
        else:
            existing_pol.mode = mode_val
            existing_pol.max_actions_per_hour = max_hr
            if has_actions:
                existing_pol.allowed_actions_json = json.dumps(allowed_actions or ["restart"])
            if has_namespaces:
                existing_pol.allowed_namespaces_json = json.dumps(allowed_namespaces or ["*"])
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
            owner = owner_of(i_item)
            db.add(
                IncidentDB(
                    id=i_id,
                    owner_kind=owner[0] if owner else None,
                    owner_name=owner[1] if owner else None,
                    org_id=org_id,
                    cluster_id=c_id,
                    cluster_name=str(i_item.get("cluster_name") or c_id),
                    issue_type=str(i_item.get("issue_type") or "CrashLoopBackOff"),
                    namespace=str(i_item.get("namespace") or "default"),
                    pod_name=str(i_item.get("pod_name") or "workload"),
                    severity=str(i_item.get("severity") or "CRITICAL"),
                    message=mask_text(str(i_item.get("message") or "")),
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
            owner = owner_of(a_item)
            db.add(
                RemediationActionDB(
                    id=a_id,
                    owner_kind=owner[0] if owner else None,
                    owner_name=owner[1] if owner else None,
                    org_id=org_id,
                    cluster_id=c_id,
                    action_type=str(a_item.get("action_type") or "ROLLING_RESTART"),
                    pod_name=str(a_item.get("pod_name") or "workload"),
                    namespace=str(a_item.get("namespace") or "default"),
                    status=str(a_item.get("status") or "COMPLETED"),
                    rolled_back=bool(a_item.get("rolled_back", False)),
                    verification_details=mask_text(a_item.get("verification_details")),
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
        if existing_mem is not None:
            _assert_not_owned_by_other_org(existing_mem, org_id, "learned_memory", sig)
        suggested = str(
            m_item.get("suggested_action") or m_item.get("recommended_action") or "restart"
        )
        fix_cmd = str(
            m_item.get("kubectl_fix_cmd") or m_item.get("kubectl_cmd") or "kubectl rollout restart"
        )
        if existing_mem is None:
            m_id = str(m_item.get("id") or "").strip() or None
            if m_id and db.query(IncidentMemoryDB).filter(IncidentMemoryDB.id == m_id).first() is not None:
                m_id = None
            db.add(
                IncidentMemoryDB(
                    **({"id": m_id} if m_id else {}),
                    org_id=org_id,
                    cluster_id=c_id,
                    error_signature=sig,
                    pod_name=(str(m_item["pod_name"]) if m_item.get("pod_name") else None),
                    namespace=str(m_item.get("namespace") or "default"),
                    root_cause=str(m_item.get("root_cause") or "Restored learned memory"),
                    suggested_action=suggested,
                    kubectl_fix_cmd=fix_cmd,
                    success_count=max(0, _safe_int(m_item.get("success_count"), 1)),
                    fail_count=max(0, _safe_int(m_item.get("fail_count"), 0)),
                    confidence_score=_normalize_confidence_score(m_item.get("confidence_score")),
                    learned_insights=(str(m_item["learned_insights"]) if m_item.get("learned_insights") else None),
                    last_applied_at=parse_utc_datetime(m_item.get("last_applied_at")) or utc_now(),
                )
            )
        else:
            existing_mem.root_cause = str(m_item.get("root_cause") or existing_mem.root_cause)
            existing_mem.suggested_action = suggested
            existing_mem.kubectl_fix_cmd = fix_cmd
            existing_mem.success_count = max(0, _safe_int(m_item.get("success_count"), existing_mem.success_count or 1))
            existing_mem.fail_count = max(0, _safe_int(m_item.get("fail_count"), existing_mem.fail_count or 0))
            existing_mem.confidence_score = _normalize_confidence_score(
                m_item.get("confidence_score"), existing_mem.confidence_score or 90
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
            f"incidents={restored_counts['incidents']}, "
            f"actions={restored_counts['remediation_actions']}, "
            f"memories={restored_counts['learned_memories']}"
        ),
    )

    return {
        "status": "RESTORED",
        "org_id": org_id,
        "restored_counts": restored_counts,
        "restored_at": datetime.now(timezone.utc).isoformat(),
    }
