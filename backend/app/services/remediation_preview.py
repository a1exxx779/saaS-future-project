"""What a fix waiting for approval would do, shown to the person approving it (roadmap item 19, part A).

Two parts:
- the preview, from the agent's last report: the workload, what changes, how many pods are replaced and what users
  would notice (app.services.restart_impact). It needs nothing from the agent and is computed when the list is read.
- the dry run: the agent (1.10.0+) sends the fix's changes to the Kubernetes API with --dry-run=server, which checks
  the agent's permissions, validation, quotas and admission webhooks and keeps nothing. The server asks for one when a
  fix starts waiting for approval on a cluster with an agent, and again when someone asks. Dry runs are signed under
  their own prefix (app.core.action_signing), so their signature can never make an agent change anything.

States of `remediation_actions.dry_run_status`: REQUESTED (waiting for the agent's next push), SENT (in a push
answer), then PASSED or FAILED with the agent's report. A dry run sent but not answered within
DRY_RUN_ANSWER_SECONDS shows as NO_ANSWER and can be asked for again.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.action_signing import ed25519_signature_fields
from app.core.time_utils import parse_utc_datetime
from app.db.models import ClusterDB, RemediationActionDB, UserDB
from app.services.agent_versions import MIN_DRY_RUN_VERSION, version_at_least
from app.services.audit import record_audit_event
from app.services.direct_collection import is_direct_cluster
from app.services.remediation_policy import normalize_action_name
from app.services.restart_impact import assess_restart_impact, find_deployment

DRY_RUN_REQUESTED = "REQUESTED"
DRY_RUN_SENT = "SENT"
DRY_RUN_PASSED = "PASSED"
DRY_RUN_FAILED = "FAILED"
# After this long without the agent's answer, a dry run shows as NO_ANSWER and can be asked for again.
DRY_RUN_ANSWER_SECONDS = 180
# At most this many dry runs go out in one push answer; the rest go with the next pushes.
MAX_DRY_RUNS_PER_PUSH = 10

# The fields of the agent's report kept on the fix (app.api.telemetry_routes.DryRunResultPayload).
_RESULT_FIELDS = ("workload", "container", "memory_limit", "commands", "details", "stderr")


def _iso(value: Any) -> Optional[str]:
    parsed = parse_utc_datetime(value)
    return parsed.isoformat() if parsed else None


def _telemetry(cluster: Optional[ClusterDB]) -> dict[str, Any]:
    if cluster is None or not cluster.raw_telemetry_json:
        return {}
    try:
        data = json.loads(cluster.raw_telemetry_json)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def agent_version_of(cluster: Optional[ClusterDB]) -> Optional[str]:
    """The agent version in the cluster's last report, or None."""
    version = _telemetry(cluster).get("agent_version")
    return str(version) if version else None


def dry_run_unavailable_reason(cluster: Optional[ClusterDB]) -> Optional[str]:
    """Why no dry run can be made on this cluster's fixes, or None."""
    if cluster is None:
        return "The cluster no longer exists."
    if not cluster.last_telemetry_pushed_at or is_direct_cluster(cluster):
        return "No agent runs in this cluster, so there is nothing to check the fix against."
    version = agent_version_of(cluster)
    if not version_at_least(version, MIN_DRY_RUN_VERSION):
        return f"The cluster's agent ({version or 'unknown version'}) can't do dry runs: update it to {MIN_DRY_RUN_VERSION} or later."
    return None


def mark_dry_run_requested(act: RemediationActionDB, now: Optional[datetime] = None) -> None:
    """Asks for a new dry run of `act` (sent with the agent's next push). The caller commits."""
    act.dry_run_status = DRY_RUN_REQUESTED
    act.dry_run_requested_at = (now or datetime.now(timezone.utc)).isoformat()
    act.dry_run_completed_at = None
    act.dry_run_result = None


def _unanswered(act: RemediationActionDB, now: datetime) -> bool:
    requested = parse_utc_datetime(act.dry_run_requested_at)
    return requested is None or (now - requested).total_seconds() > DRY_RUN_ANSWER_SECONDS


def dry_run_view(act: RemediationActionDB, cluster: Optional[ClusterDB], now: Optional[datetime] = None) -> dict[str, Any]:
    """The dry run of `act` as the Approvals page shows it."""
    now = now or datetime.now(timezone.utc)
    state = act.dry_run_status
    unavailable = None
    if state in (DRY_RUN_REQUESTED, DRY_RUN_SENT) and _unanswered(act, now):
        state = "NO_ANSWER"
    if state is None:
        unavailable = dry_run_unavailable_reason(cluster)
        state = "UNAVAILABLE" if unavailable else "NOT_RUN"
    try:
        result = json.loads(act.dry_run_result) if act.dry_run_result else {}
    except (ValueError, TypeError):
        result = {}
    view: dict[str, Any] = {
        "state": state,
        "requested_at": _iso(act.dry_run_requested_at),
        "completed_at": _iso(act.dry_run_completed_at),
        "unavailable_reason": unavailable,
    }
    view.update({field: result.get(field) for field in _RESULT_FIELDS})
    return view


def _change_text(action: str, workload: str, namespace: str, pod: str, act: RemediationActionDB, revision: Optional[str]) -> str:
    if action == "restart":
        return f"Restarts every pod of {workload} in {namespace}: each is replaced by a new copy of the same version."
    if action == "scale_memory":
        target = act.target_memory_limit
        raised = f"to {target}" if target else "by 50% of its current value (at least 256Mi)"
        return (
            f"Raises the memory limit of {workload}'s crashing container {raised}, never above the largest node's "
            "memory, then replaces its pods one at a time."
        )
    if action == "rollback":
        current = f" from revision {revision}" if revision else ""
        return f"Rolls {workload} back{current} to its previous revision, replacing its pods one at a time."
    if action == "delete":
        return f"Deletes pod {pod}; its controller starts a replacement."
    if action == "clear_finalizers":
        return (
            f"Removes the finalizers of pod {pod} so Kubernetes can finish deleting it. Whatever they were waiting for "
            "(often a volume detach or an external cleanup) is skipped."
        )
    if action == "coredns_reload":
        return "Restarts CoreDNS, the cluster's DNS: lookups from every namespace can slow down while it restarts."
    return f"Runs '{action}' on {pod}."


def build_preview(act: RemediationActionDB, cluster: Optional[ClusterDB], now: Optional[datetime] = None) -> dict[str, Any]:
    """What `act` would change and who would notice, from the cluster's last report (nothing asked of the agent)."""
    now = now or datetime.now(timezone.utc)
    action = normalize_action_name(act.action_type or "")
    namespace = act.namespace or "default"
    pod = act.pod_name or ""
    deployments = _telemetry(cluster).get("deployments") or []
    target_ns, target = ("kube-system", "coredns") if action == "coredns_reload" else (namespace, pod)
    dep = find_deployment(deployments, target_ns, target) if isinstance(deployments, list) else None
    impact = assess_restart_impact(deployments if isinstance(deployments, list) else [], namespace, pod, action)

    replicas = dep.get("replicas") if dep else None
    if action == "delete":
        pods_replaced: Optional[int] = 1
    elif action == "clear_finalizers":
        pods_replaced = 0
    else:
        pods_replaced = replicas if isinstance(replicas, int) else None
    workload = (dep or {}).get("name") or (impact or {}).get("deployment") or target
    revision = (dep or {}).get("revision")

    pushed = parse_utc_datetime(cluster.last_telemetry_pushed_at) if cluster is not None else None
    return {
        "action": action,
        "workload": workload,
        "namespace": target_ns,
        "change": _change_text(action, workload, target_ns, pod, act, revision),
        "pods_replaced": pods_replaced,
        "replicas": replicas,
        "ready_replicas": (dep or {}).get("ready_replicas"),
        "strategy": (dep or {}).get("strategy"),
        "image": (dep or {}).get("image") or None,
        "revision": revision,
        "cluster_wide": action == "coredns_reload",
        "impact": {"level": impact["level"], "summary": impact["summary"]} if impact else None,
        "data_age_seconds": int((now - pushed).total_seconds()) if pushed else None,
    }


def request_dry_run_service(
    db: Session,
    *,
    action_id: str,
    user: UserDB,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    """Asks the agent for a new dry run of a fix waiting for approval in the caller's organization."""
    act = db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).first()
    if not act or act.org_id != user.org_id:
        raise HTTPException(status_code=404, detail=f"Remediation action '{action_id}' not found.")
    if act.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail="Only a fix waiting for approval can be dry-run.")
    cluster = db.query(ClusterDB).filter(ClusterDB.id == act.cluster_id).first()
    unavailable = dry_run_unavailable_reason(cluster)
    if unavailable:
        raise HTTPException(status_code=409, detail=unavailable)
    now = datetime.now(timezone.utc)
    if act.dry_run_status in (DRY_RUN_REQUESTED, DRY_RUN_SENT) and not _unanswered(act, now):
        raise HTTPException(status_code=409, detail="A dry run of this fix is already waiting for the agent.")

    mark_dry_run_requested(act, now)
    db.commit()
    record_audit_event(
        db,
        action="REMEDIATION_DRY_RUN",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{act.cluster_id}/{act.pod_name}",
        result="REQUESTED",
        ip_address=client_ip,
        details=f"action_id={act.id}, action_type={act.action_type}",
    )
    return {"action_id": act.id, "dry_run": dry_run_view(act, cluster, now)}


def dry_run_tasks(db: Session, cluster_id: str, token_hash: str, agent_version: Optional[str]) -> list[dict[str, Any]]:
    """The dry runs to send in this push answer, signed for the pushing agent, marked SENT. The caller commits.

    An agent too old for dry runs gets none: it would ignore them and they would never be answered.
    """
    if not version_at_least(agent_version, MIN_DRY_RUN_VERSION):
        return []
    waiting = (
        db.query(RemediationActionDB)
        .filter(
            RemediationActionDB.cluster_id == cluster_id,
            RemediationActionDB.status == "PENDING_APPROVAL",
            RemediationActionDB.dry_run_status == DRY_RUN_REQUESTED,
        )
        .order_by(RemediationActionDB.dry_run_requested_at)
        .limit(MAX_DRY_RUNS_PER_PUSH)
        .all()
    )
    tasks = []
    for act in waiting:
        task = {
            "action_id": act.id,
            "cluster_id": cluster_id,
            "action_type": act.action_type,
            "pod_name": act.pod_name,
            "namespace": act.namespace,
            "target_memory_limit": act.target_memory_limit,
            "requested_at": _iso(act.dry_run_requested_at),
        }
        task.update(ed25519_signature_fields(task, token_hash, dry_run=True))
        tasks.append(task)
        act.dry_run_status = DRY_RUN_SENT
    return tasks


def record_dry_run_result(act: RemediationActionDB, report: dict[str, Any], now: Optional[datetime] = None) -> bool:
    """Keeps the agent's report on `act`. False (nothing kept) for a fix no longer waiting for approval, or a report
    on an older dry run than the one asked for last. The caller commits."""
    if act.status != "PENDING_APPROVAL" or act.dry_run_status != DRY_RUN_SENT:
        return False
    if parse_utc_datetime(report.get("requested_at")) != parse_utc_datetime(act.dry_run_requested_at):
        return False
    act.dry_run_status = DRY_RUN_PASSED if report.get("status") == DRY_RUN_PASSED else DRY_RUN_FAILED
    act.dry_run_completed_at = (now or datetime.now(timezone.utc)).isoformat()
    act.dry_run_result = json.dumps({field: report.get(field) for field in _RESULT_FIELDS})
    return True
