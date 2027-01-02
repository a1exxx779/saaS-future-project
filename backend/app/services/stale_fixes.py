"""Fixes that waited too long, or whose reason went away, are not run (roadmap item 26, part B).

A proposed fix waits for approval (PENDING_APPROVAL) and then for the agent (PENDING). By the time it would run,
it can be wrong:

- the error it was for went away (its incident resolved), so it would change a healthy workload;
- its workload (a Deployment, or with agent 1.14.0+ a StatefulSet or DaemonSet) moved to another version: a rollback
  would then undo the newer release, not the failing one;
- it waited longer than APPROVAL_EXPIRY_HOURS (default 24) for approval, or since its approval;
- it was proposed to lower costs, and the app has a problem since (Growth item 2);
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
from app.services.remediation_policy import RUNBOOK_ACTION, claim_fix_status, normalize_action_name, record_incident_event, same_target
from app.services.workload_owner import make_owner, owner_of, workload_of, workload_revisions

logger = logging.getLogger(__name__)

APPROVAL_EXPIRY_HOURS = 24
# Fixes that act on a workload's current version: they must not run on a later one.
REVISION_BOUND_ACTIONS = frozenset({"restart", "rollback", "scale_memory", "lower_requests"})
WAITING_STATUSES = ("PENDING_APPROVAL", "PENDING")
KUBECONFIG_REASON = (
    "Not run: this cluster is connected with a kubeconfig, so ZELQORA can't run fixes on it. Run the command "
    "yourself, or install the agent to fix it from here."
)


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
    revisions: Any = None,
    owner_kind: Optional[str] = None,
    owner_name: Optional[str] = None,
) -> Optional[str]:
    """The version to record on a new fix: a Deployment's revision (the failing issue's, else the reported one), or
    the reported version of a StatefulSet or DaemonSet.

    owner_kind/owner_name are the pod's controller as the agent reports it (None from agents before 1.3.0). Agents
    before 1.14.0 report no versions of StatefulSets and DaemonSets: a fix on one of those then records none, never
    that of an unrelated Deployment with the name guessed from the pod (db-0 -> db).

    A runbook runs on a later version too: its version only says which one somebody rejected it for.
    """
    if normalize_action_name(action or "") not in REVISION_BOUND_ACTIONS | {RUNBOOK_ACTION}:
        return None
    if owner_kind in (None, "Deployment") and issue_revision not in (None, ""):
        return str(issue_revision)
    workload = workload_of(pod_name or "", make_owner(owner_kind, owner_name))
    if workload is None or not revisions:
        return None
    return workload_revisions(revisions).get((workload[0], namespace or "default", workload[1]))


def stored_revisions(cluster: Optional[ClusterDB]) -> Optional[list]:
    """The workload versions in the cluster's last telemetry, or None when none were reported."""
    if cluster is None or not cluster.raw_telemetry_json:
        return None
    try:
        telemetry = json.loads(cluster.raw_telemetry_json)
    except (ValueError, TypeError):
        return None
    if not isinstance(telemetry, dict):
        return None
    return reported_revisions(telemetry.get("deployments"), telemetry.get("workload_revisions")) or None


def reported_revisions(deployments: Any, others: Any) -> list:
    """The Deployments of a report and its `workload_revisions` (StatefulSets and DaemonSets, agent 1.14.0+)."""
    return [entry for listed in (deployments, others) if isinstance(listed, list) for entry in listed]


def stale_reason(
    db: Session,
    act: RemediationActionDB,
    revisions: Optional[Iterable[Any]],
    now: Optional[datetime] = None,
    cluster: Optional[ClusterDB] = None,
) -> Optional[str]:
    """Why this waiting fix must not run any more, or None. `revisions` is what the agent reported last (None or an
    empty list when unknown: the version is then not checked). `cluster` is the fix's cluster, when loaded."""
    if cluster is not None and is_direct_cluster(cluster):
        return KUBECONFIG_REASON
    now = now or datetime.now(timezone.utc)
    action = normalize_action_name(act.action_type or "")
    namespace = act.namespace or "default"
    again = "If the error is still there, a new fix is proposed"
    if act.cost_facts:
        if has_a_problem(db, act.cluster_id, namespace, act.pod_name, owner_of(act)):
            return "Not run: the app has a problem now, which must be solved before it gets less. Propose it again on the Costs page afterwards."
        again = "If the app still asks for too much, propose it again on the Costs page"

    since = parse_utc_datetime(act.approved_at) if act.status == "PENDING" and act.approved_at else None
    since = since or parse_utc_datetime(act.queued_at)
    hours = approval_expiry_hours()
    # One in a pull request waits for the people who review it, as long as they need.
    if act.status != "PULL_REQUEST" and since is not None and (now - since).total_seconds() > hours * 3600:
        waited = "since it was approved" if act.status == "PENDING" and act.approved_at else "for approval"
        return f"Not run: it waited more than {hours:g} hours {waited}. {again}."

    workload = workload_of(act.pod_name or "", owner_of(act))
    if act.target_revision and action in REVISION_BOUND_ACTIONS and revisions and workload:
        kind, name = workload
        current = workload_revisions(revisions).get((kind, namespace, name))
        if current is not None and current != act.target_revision:
            undo = " (a rollback would have undone the newer release)" if action == "rollback" else ""
            # A StatefulSet's version is a generated name, which would tell a reader nothing.
            moved = f"from revision {act.target_revision} to {current}" if kind == "Deployment" else "to another version"
            return (
                f"Not run: {kind.lower()} {name} moved {moved} since this fix "
                f"was proposed{undo}. {again}{'' if act.cost_facts else ' for the current version'}."
            )

    if not act.cost_facts and error_is_gone(db, act):
        return "Not run: the error it was for went away before it ran."
    return None


def has_a_problem(db: Session, cluster_id: str, namespace: str, pod_name: Optional[str], owner: Any) -> bool:
    """Whether this app has an open incident."""
    return any(
        same_target("lower_requests", inc.pod_name, pod_name, owner_of(inc), owner)
        for inc in db.query(IncidentDB).filter(
            IncidentDB.cluster_id == cluster_id, IncidentDB.status == "ACTIVE", or_(IncidentDB.namespace == namespace, IncidentDB.namespace.is_(None))
        )
    )


def error_is_gone(db: Session, act: RemediationActionDB) -> bool:
    """Whether the error went away: its incident resolved after the fix was proposed and nothing on the target fails now.
    False for a fix someone asked for on a workload without an incident."""
    queued = parse_utc_datetime(act.queued_at)
    if queued is None:
        return False
    namespace, action = act.namespace or "default", normalize_action_name(act.action_type or "")
    incidents = [
        inc
        for inc in db.query(IncidentDB).filter(
            IncidentDB.cluster_id == act.cluster_id,
            or_(IncidentDB.namespace == namespace, IncidentDB.namespace.is_(None)),
            or_(IncidentDB.status == "ACTIVE", and_(IncidentDB.status == "RESOLVED", IncidentDB.resolved_at >= queued)),
        )
        if same_target(action, inc.pod_name, act.pod_name, owner_of(inc), owner_of(act))
    ]
    return bool(incidents) and all(inc.status == "RESOLVED" for inc in incidents)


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
    revisions: Optional[Iterable[Any]],
    now_iso: str,
    cluster: Optional[ClusterDB] = None,
) -> list[RemediationActionDB]:
    """Expires the cluster's waiting fixes that must not run any more. Returns them (the caller commits)."""
    now = parse_utc_datetime(now_iso) or datetime.now(timezone.utc)
    revisions = list(revisions) if revisions else None
    expired = []
    waiting = db.query(RemediationActionDB).filter(
        RemediationActionDB.cluster_id == cluster_id, RemediationActionDB.status.in_(WAITING_STATUSES)
    )
    for act in waiting.all():
        reason = stale_reason(db, act, revisions, now, cluster)
        if reason and expire(db, act, reason, now_iso):
            expired.append(act)
    return expired


def expire_if_stale(db: Session, act: RemediationActionDB) -> Optional[str]:
    """For someone approving `act`: expires and commits it when it must not run any more, and returns why."""
    cluster = db.query(ClusterDB).filter(ClusterDB.id == act.cluster_id).first()
    reason = stale_reason(db, act, stored_revisions(cluster), cluster=cluster)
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
