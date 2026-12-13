"""Fixes that waited too long, or whose reason went away, are not run (roadmap item 26, part B).

A proposed fix waits for approval (PENDING_APPROVAL) and then for the agent (PENDING). By the time it would run,
it can be wrong:

- the error it was for went away (its incident resolved), so it would change a healthy workload;
- the Deployment moved to another revision: a rollback would then undo the newer release, not the failing one;
- it waited longer than APPROVAL_EXPIRY_HOURS (default 24) for approval, or since its approval;
- its cluster is connected with a kubeconfig (item 26, part C): nothing runs fixes there, so it would wait forever
  and, as the workload's one open fix, block any other.

Such a fix becomes EXPIRED and is never dispatched. If the error is still there, the next telemetry proposes a
fix for what is failing now. Checked on every agent push before pending fixes are handed to the agent, on every
poll for the other clusters (app.services.poller), and when someone approves a fix.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.core.time_utils import parse_utc_datetime
from app.db.models import ClusterDB, IncidentDB, RemediationActionDB
from app.services.direct_collection import is_direct_cluster
from app.services.remediation_policy import claim_fix_status, normalize_action_name, record_incident_event, same_target

logger = logging.getLogger(__name__)

APPROVAL_EXPIRY_HOURS = 24
# Fixes that act on a Deployment's current version: they must not run on a later one.
REVISION_BOUND_ACTIONS = frozenset({"restart", "rollback", "scale_memory"})
WAITING_STATUSES = ("PENDING_APPROVAL", "PENDING")
KUBECONFIG_REASON = (
    "Not run: this cluster is connected with a kubeconfig, so ZELQORA can't run fixes on it. Run the command "
    "yourself, or install the agent to fix it from here."
)


def infer_deployment_name(pod_name: str) -> str:
    """The Deployment name the agent reports a pod's revision under (imported lazily, as fix_planner does)."""
    from app.agent.push_agent import infer_deployment_name as infer

    return infer(pod_name) if pod_name else ""


def approval_expiry_hours() -> float:
    """APPROVAL_EXPIRY_HOURS from the environment (at least 1), else 24."""
    raw = os.getenv("APPROVAL_EXPIRY_HOURS", "").strip()
    if not raw:
        return APPROVAL_EXPIRY_HOURS
    try:
        return max(1.0, float(raw))
    except ValueError:
        logger.warning("Ignoring APPROVAL_EXPIRY_HOURS=%r: not a number of hours.", raw)
        return APPROVAL_EXPIRY_HOURS


def target_revision_for(
    action: str,
    namespace: str,
    pod_name: str,
    issue_revision: Any = None,
    deployments: Any = None,
    owner_kind: Optional[str] = None,
    owner_name: Optional[str] = None,
) -> Optional[str]:
    """The Deployment revision to record on a new fix: the failing issue's, else the reported Deployment's.

    owner_kind/owner_name are the pod's controller as the agent reports it (None from agents before 1.3.0). Only a
    Deployment's pods have a revision here: the agent reports Deployment revisions only. A StatefulSet's or
    DaemonSet's pod records none (item 28): its revision isn't known, and the name guessed from the pod (db-0 -> db)
    could belong to an unrelated Deployment, whose next rollout would then expire this fix.
    """
    if normalize_action_name(action or "") not in REVISION_BOUND_ACTIONS:
        return None
    if owner_kind is not None and owner_kind != "Deployment":
        return None
    if issue_revision not in (None, ""):
        return str(issue_revision)
    workload = owner_name if owner_kind == "Deployment" and owner_name else infer_deployment_name(pod_name or "")
    return deployment_revisions(deployments).get((namespace or "default", workload)) if deployments else None


def deployment_revisions(deployments: Any) -> dict[tuple[str, str], str]:
    """(namespace, name) -> revision from the agent's reported Deployments."""
    out: dict[tuple[str, str], str] = {}
    for dep in deployments or []:
        if not isinstance(dep, dict):
            continue
        name, revision = dep.get("name"), dep.get("revision")
        if name and revision not in (None, ""):
            out[(str(dep.get("namespace") or "default"), str(name))] = str(revision)
    return out


def stored_deployments(cluster: Optional[ClusterDB]) -> Optional[list]:
    """The Deployments of the cluster's last telemetry, or None when none were reported."""
    if cluster is None or not cluster.raw_telemetry_json:
        return None
    try:
        deployments = (json.loads(cluster.raw_telemetry_json) or {}).get("deployments")
    except (ValueError, TypeError, AttributeError):
        return None
    return deployments if isinstance(deployments, list) and deployments else None


def stale_reason(
    db: Session,
    act: RemediationActionDB,
    deployments: Optional[Iterable[Any]],
    now: Optional[datetime] = None,
    cluster: Optional[ClusterDB] = None,
) -> Optional[str]:
    """Why this waiting fix must not run any more, or None. `deployments` is what the agent reported last (None or
    an empty list when unknown: the revision is then not checked). `cluster` is the fix's cluster, when loaded."""
    if cluster is not None and is_direct_cluster(cluster):
        return KUBECONFIG_REASON
    now = now or datetime.now(timezone.utc)
    action = normalize_action_name(act.action_type or "")
    namespace = act.namespace or "default"

    since = parse_utc_datetime(act.approved_at) if act.status == "PENDING" and act.approved_at else None
    since = since or parse_utc_datetime(act.queued_at)
    hours = approval_expiry_hours()
    if since is not None and (now - since).total_seconds() > hours * 3600:
        waited = "since it was approved" if act.status == "PENDING" and act.approved_at else "for approval"
        return f"Not run: it waited more than {hours:g} hours {waited}. If the error is still there, a new fix is proposed."

    if act.target_revision and action in REVISION_BOUND_ACTIONS and deployments:
        workload = infer_deployment_name(act.pod_name or "")
        current = deployment_revisions(deployments).get((namespace, workload))
        if current is not None and current != act.target_revision:
            undo = " (a rollback would have undone the newer release)" if action == "rollback" else ""
            return (
                f"Not run: deployment {workload} moved from revision {act.target_revision} to {current} since this fix "
                f"was proposed{undo}. If the error is still there, a new fix is proposed for the current version."
            )

    # The error went away: its incident resolved after the fix was proposed and nothing on the target fails now. A fix
    # someone asked for on a workload without an incident is never expired this way.
    queued = parse_utc_datetime(act.queued_at)
    if queued is None:
        return None
    incidents = [
        inc
        for inc in db.query(IncidentDB).filter(
            IncidentDB.cluster_id == act.cluster_id,
            or_(IncidentDB.namespace == namespace, IncidentDB.namespace.is_(None)),
            or_(IncidentDB.status == "ACTIVE", and_(IncidentDB.status == "RESOLVED", IncidentDB.resolved_at >= queued)),
        )
        if same_target(action, inc.pod_name, act.pod_name)
    ]
    if incidents and all(inc.status == "RESOLVED" for inc in incidents):
        return "Not run: the error it was for went away before it ran."
    return None


def expire(db: Session, act: RemediationActionDB, reason: str, now_iso: str) -> bool:
    """Expires the fix if it still waits (False when a push sent it, or someone decided it, since it was read)."""
    if not claim_fix_status(
        db, act, WAITING_STATUSES, {"status": "EXPIRED", "completed_at": now_iso, "verification_details": reason}
    ):
        return False
    record_incident_event(
        db,
        cluster_id=act.cluster_id,
        org_id=act.org_id,
        pod_name=act.pod_name,
        namespace=act.namespace or "default",
        event_type="EXPIRED",
        details=f"action_id={act.id}, action={act.action_type}. {reason}",
        ts=now_iso,
    )
    return True


def expire_stale_fixes(
    db: Session,
    cluster_id: str,
    deployments: Optional[Iterable[Any]],
    now_iso: str,
    cluster: Optional[ClusterDB] = None,
) -> list[RemediationActionDB]:
    """Expires the cluster's waiting fixes that must not run any more. Returns them (the caller commits)."""
    now = parse_utc_datetime(now_iso) or datetime.now(timezone.utc)
    deployments = list(deployments) if deployments else None
    expired = []
    waiting = db.query(RemediationActionDB).filter(
        RemediationActionDB.cluster_id == cluster_id, RemediationActionDB.status.in_(WAITING_STATUSES)
    )
    for act in waiting.all():
        reason = stale_reason(db, act, deployments, now, cluster)
        if reason and expire(db, act, reason, now_iso):
            expired.append(act)
    return expired


def expire_if_stale(db: Session, act: RemediationActionDB) -> Optional[str]:
    """For someone approving `act`: expires and commits it when it must not run any more, and returns why."""
    cluster = db.query(ClusterDB).filter(ClusterDB.id == act.cluster_id).first()
    reason = stale_reason(db, act, stored_deployments(cluster), cluster=cluster)
    if reason and expire(db, act, reason, datetime.now(timezone.utc).isoformat()):
        db.commit()
        return reason
    return None


def expired_event(act: RemediationActionDB, cluster_name: Optional[str]) -> dict[str, Any]:
    """The live event for an expired fix (the open cluster view and Approvals page drop it)."""
    return {
        "event": "REMEDIATION_EXPIRED",
        "org_id": act.org_id,
        "action_id": act.id,
        "cluster_id": act.cluster_id,
        "cluster_name": cluster_name,
        "pod_name": act.pod_name,
        "namespace": act.namespace,
        "action_type": act.action_type,
        "status": "EXPIRED",
        "verification_details": act.verification_details,
    }
