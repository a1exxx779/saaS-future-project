"""Per-cluster remediation policy engine, dynamic memory scaling, and approval workflow helpers."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.core.time_utils import parse_utc_datetime
from app.db.locks import advisory_xact_lock
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB, RemediationPolicyDB
from app.services.ai_gateway import _resolve_ai_config
from app.services.fix_names import fix_name
from app.services.incidents import same_pod
from app.services.organizations import require_org_id
from app.services.restart_impact import find_deployment
from app.services.self_healing import compute_scaled_memory_limit, execute_self_healing
from app.services.version_history import rollback_change as change_of_rollback
from app.services.version_history import rollback_target
from app.services.workload_owner import Owner, owner_of, remember_owner, reported_owner, same_workload

# Every action the server and agent know how to execute. Anything else (e.g. free text from an LLM) is rejected,
# because both `execute_self_healing` and the agent fall through to a rolling restart for unknown names.
SUPPORTED_ACTIONS = frozenset(
    {
        "restart",
        "scale_memory",
        "rollback",
        "delete",
        "clear_finalizers",
        "coredns_reload",
        "rerun_job",
        "grow_volume",
        "lower_requests",
    }
)

# Fixes that can't be taken back: some jobs must not run twice, and a volume can't be made smaller (v5 item 27). They always
# wait for a person's approval, whoever starts them and whatever the cluster's mode, and only run for a problem the agent
# reports as one they solve.
ALWAYS_APPROVED_ACTIONS = frozenset({"rerun_job", "grow_volume"})

# Fixes that need what the cluster's last report says (a size, a number): never started on a guess.
REPORTED_ONLY_ACTIONS = ALWAYS_APPROVED_ACTIONS | {"lower_requests"}
_SIZED_ACTIONS = frozenset({"grow_volume", "lower_requests"})

# Actions only a runbook step makes (v4 item 20, app.services.runbooks): a policy may allow them, but no single fix
# proposes them. Not allowed by default.
RUNBOOK_ONLY_ACTIONS = frozenset({"scale_replicas"})
# The action of a runbook run: its steps are checked against the allowed actions one by one.
RUNBOOK_ACTION = "runbook"

# Safe default for clusters without a saved policy: cluster-wide DNS restarts are opt-in.
DEFAULT_ALLOWED_ACTIONS = [
    "restart",
    "scale_memory",
    "rollback",
    "delete",
    "clear_finalizers",
    "rerun_job",
    "grow_volume",
    "lower_requests",
]

DEFAULT_POLICY_MODE = "approve"

# Actions on a single pod, job or volume; every other action changes the whole workload.
_POD_LEVEL_ACTIONS = frozenset({"clear_finalizers", "delete"}) | ALWAYS_APPROVED_ACTIONS

# System namespaces a "*" namespace allowlist does not cover; they must be listed explicitly to be remediated.
PROTECTED_NAMESPACES = frozenset({"kube-system", "kube-public", "kube-node-lease"})

# Actions that change a fixed namespace regardless of which pod triggered them.
_ACTION_TARGET_NAMESPACE = {"coredns_reload": "kube-system"}

_ACTION_ALIASES = {
    "rolling_restart": "restart",
    "oom_remediate": "scale_memory",
    "scale_and_restart": "scale_memory",
    "undo": "rollback",
    "image_pull_fix": "rollback",
    "delete_pod": "delete",
    "stuck_terminating_fix": "clear_finalizers",
    "purge_finalizers": "clear_finalizers",
    "dns_reload": "coredns_reload",
    "dns_fix": "coredns_reload",
}


def normalize_action_name(action: str) -> str:
    clean = (action or "restart").strip().lower()
    return _ACTION_ALIASES.get(clean, clean)


def same_target(
    action: str, pod_a: Optional[str], pod_b: Optional[str], owner_a: Optional[Owner] = None, owner_b: Optional[Owner] = None
) -> bool:
    """True when a fix of `action` on pod_a and on pod_b acts on the same thing: the same pod for clearing
    finalizers or deleting a pod, the same workload for every other fix (it replaces every pod of the workload)."""
    if normalize_action_name(action or "") in _POD_LEVEL_ACTIONS:
        return bool(pod_a) and pod_a == pod_b
    return same_workload(pod_a, pod_b, owner_a, owner_b)


def canonicalize_action(action: Any) -> Optional[str]:
    """Returns the canonical supported action for `action`, or None when it is missing or not a known action."""
    if not isinstance(action, str) or not action.strip():
        return None
    canonical = normalize_action_name(action)
    return canonical if canonical in SUPPORTED_ACTIONS else None


def namespace_allowed(namespace: str, allowed_namespaces: list[str]) -> bool:
    """A namespace passes when listed explicitly, or via "*" unless it is a protected system namespace."""
    if namespace in allowed_namespaces:
        return True
    return "*" in allowed_namespaces and namespace not in PROTECTED_NAMESPACES


def _parse_iso_or_utc(ts_str: Optional[str]) -> Optional[datetime]:
    if not ts_str or not isinstance(ts_str, str):
        return None
    s = ts_str.strip().replace("Z", "+00:00")
    try:
        if s.endswith(" UTC"):
            return datetime.strptime(s[:-4].strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def get_cluster_policy(db: Session, cluster_id: str, org_id: Optional[str] = None) -> dict[str, Any]:
    """Returns the effective remediation policy for a cluster, falling back to safe defaults."""
    row = db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == cluster_id).first()
    if not row:
        return {
            "cluster_id": cluster_id,
            "org_id": org_id,
            "mode": DEFAULT_POLICY_MODE,
            "allowed_actions": list(DEFAULT_ALLOWED_ACTIONS),
            "allowed_namespaces": ["*"],
            "max_actions_per_hour": 6,
            "updated_at": None,
            "configured": False,
        }

    try:
        allowed_actions = json.loads(row.allowed_actions_json)
    except Exception:
        allowed_actions = list(DEFAULT_ALLOWED_ACTIONS)
    try:
        allowed_namespaces = json.loads(row.allowed_namespaces_json)
    except Exception:
        allowed_namespaces = ["*"]

    return {
        "cluster_id": row.cluster_id,
        "org_id": row.org_id,
        "mode": row.mode if row.mode in ("auto", "approve", "off") else DEFAULT_POLICY_MODE,
        "allowed_actions": allowed_actions if isinstance(allowed_actions, list) else list(DEFAULT_ALLOWED_ACTIONS),
        "allowed_namespaces": allowed_namespaces if isinstance(allowed_namespaces, list) else ["*"],
        "max_actions_per_hour": max(1, int(row.max_actions_per_hour or 6)),
        "updated_at": row.updated_at,
        "configured": True,
    }


def upsert_cluster_policy(
    db: Session,
    cluster_id: str,
    org_id: str,
    mode: str,
    allowed_actions: list[str],
    allowed_namespaces: list[str],
    max_actions_per_hour: int,
) -> dict[str, Any]:
    """Creates or updates a cluster's remediation policy."""
    if mode not in ("auto", "approve", "off"):
        raise ValueError("Policy mode must be one of: 'auto', 'approve', 'off'.")

    requested = [str(a).strip() for a in allowed_actions if str(a).strip()]
    unknown = sorted(
        {a for a in requested if a != "*" and canonicalize_action(a) is None and normalize_action_name(a) not in RUNBOOK_ONLY_ACTIONS}
    )
    if unknown:
        supported = ", ".join(sorted(SUPPORTED_ACTIONS | RUNBOOK_ONLY_ACTIONS))
        raise ValueError(f"Unsupported remediation action(s): {', '.join(unknown)}. Supported: {supported}.")
    clean_actions = list(dict.fromkeys("*" if a == "*" else normalize_action_name(a) for a in requested)) or list(DEFAULT_ALLOWED_ACTIONS)
    clean_namespaces = [str(ns).strip() for ns in allowed_namespaces if str(ns).strip()] or ["*"]
    capped_rate = max(1, min(100, int(max_actions_per_hour)))

    row = db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == cluster_id).first()
    now_iso = datetime.now(timezone.utc).isoformat()
    if not row:
        row = RemediationPolicyDB(
            cluster_id=cluster_id,
            org_id=org_id,
            mode=mode,
            allowed_actions_json=json.dumps(clean_actions),
            allowed_namespaces_json=json.dumps(clean_namespaces),
            max_actions_per_hour=capped_rate,
            updated_at=now_iso,
        )
        db.add(row)
    else:
        row.org_id = org_id
        row.mode = mode
        row.allowed_actions_json = json.dumps(clean_actions)
        row.allowed_namespaces_json = json.dumps(clean_namespaces)
        row.max_actions_per_hour = capped_rate
        row.updated_at = now_iso
    db.commit()
    return get_cluster_policy(db, cluster_id, org_id)


def is_action_throttled(
    db: Session,
    cluster_id: str,
    pod_name: str,
    namespace: str,
    max_actions_per_hour: int = 6,
    max_pod_attempts_10m: int = 2,
    action: Optional[str] = None,
    owner: Optional[Owner] = None,
) -> tuple[bool, str]:
    """Checks both cluster-wide hourly quota and the 10-minute loop guard.

    The loop guard counts the fixes on the same target as `action`: the workload, or the pod for a per-pod fix
    (clearing finalizers, deleting a pod). By pod name alone it never tripped for a workload fix: a restart or
    rollback replaces the pod, so the next attempt is on a pod with a new name."""
    now = datetime.now(timezone.utc)
    this_action = normalize_action_name(action) if action else None

    def _same_target(other: RemediationActionDB) -> bool:
        if this_action in _POD_LEVEL_ACTIONS or normalize_action_name(other.action_type or "") in _POD_LEVEL_ACTIONS:
            return other.pod_name == pod_name
        return same_workload(other.pod_name, pod_name, owner_of(other), owner)

    recent_cluster_actions = (
        db.query(RemediationActionDB)
        .filter(
            RemediationActionDB.cluster_id == cluster_id,
            RemediationActionDB.status.in_(["COMPLETED", "FAILED", "DISPATCHED", "PENDING", "UNVERIFIED", "REGRESSED"]),
        )
        .order_by(RemediationActionDB.queued_at.desc())
        .limit(max(max_actions_per_hour + 5, 25))
        .all()
    )

    cluster_last_hour = 0
    pod_last_10m = 0
    for act in recent_cluster_actions:
        from app.core.time_utils import parse_utc_datetime

        try:
            dt = parse_utc_datetime(act.queued_at)
        except Exception:
            dt = None
        if not dt:
            continue
        age_sec = (now - dt).total_seconds()
        if 0 <= age_sec <= 3600:
            cluster_last_hour += 1
            if age_sec <= 600 and (act.namespace or "default") == (namespace or "default") and _same_target(act):
                pod_last_10m += 1

    if pod_last_10m >= max_pod_attempts_10m:
        return True, f"Cooldown Active: Escalated to SRE after {max_pod_attempts_10m} attempts in 10m"
    if cluster_last_hour >= max_actions_per_hour:
        return True, f"Cluster hourly policy limit reached ({max_actions_per_hour} actions/hour)"
    return False, ""


def parse_assigned_to_detail(details: Optional[str]) -> Optional[str]:
    """Extracts the assignee identifier from an ASSIGNED incident event's details string."""
    if not details or "assigned_to=" not in details:
        return None
    val = details.split("assigned_to=", 1)[1].split(" (by ", 1)[0].strip()
    return val or None


def derive_incident_assignee(timeline: list[IncidentEventDB]) -> str:
    """Derives the latest incident owner from chronological IncidentEventDB records."""
    assignee = "unassigned"
    for ev in timeline:
        if ev.event_type == "ASSIGNED":
            parsed = parse_assigned_to_detail(ev.details)
            if parsed:
                assignee = parsed
    return assignee


def lock_cluster(db: Session, cluster_id: str) -> None:
    """On PostgreSQL, makes the caller the only one queueing fixes or opening incidents on this cluster until its
    transaction ends.

    Both read, then insert: queueing reads the open fixes and recent ones (one open fix per workload, the hourly limit),
    opening an incident reads the pod's active incident. Two requests for the same cluster (overlapping pushes, the
    analysis worker, a person starting a fix, an alert webhook) could both read before either inserted, and both
    insert: two fixes on one workload, more than the hourly limit, two incidents (and two alerts) for one pod. The
    advisory lock is held until commit or rollback, so the second request reads after the first one's row is committed.
    One lock for both, so no two callers can take them in opposite orders. A caller locking several clusters takes them
    in sorted order for the same reason. SQLite (development and tests only) is not serialized this way.
    """
    # The name from before the lock also covered incidents: processes of both versions still exclude each other.
    advisory_xact_lock(db, f"zelqora:remediation-queue:{cluster_id}")


def claim_fix_status(db: Session, act: RemediationActionDB, from_statuses: Iterable[str], values: dict[str, Any]) -> bool:
    """Writes `values` on the fix only if its status is still one of `from_statuses` when the write happens. True when it
    was written (the change is in the session, the caller commits); False when someone else moved the fix first.

    Pushes, the poller, agent results and people's decisions all move fixes between statuses, each from what it read
    a moment earlier. The UPDATE re-checks the status itself (PostgreSQL re-reads the row after waiting for its lock;
    SQLite allows one writer at a time), so of two writers that read the same status only the first changes the fix.
    Without it, two overlapping pushes both sent the same fix to the agent, and an expiry or a late UNVERIFIED could
    overwrite a fix that had just been sent or reported on.
    """
    changed = (
        db.query(RemediationActionDB)
        .filter(RemediationActionDB.id == act.id, RemediationActionDB.status.in_(tuple(from_statuses)))
        .update(values, synchronize_session=False)
    )
    if changed != 1:
        return False
    for key, value in values.items():
        set_committed_value(act, key, value)
    return True


def record_incident_event(
    db: Session,
    cluster_id: str,
    event_type: str,
    pod_name: Optional[str] = None,
    namespace: str = "default",
    details: Optional[str] = None,
    incident_id: Optional[str] = None,
    org_id: Optional[str] = None,
    ts: Optional[str] = None,
):
    db.add(
        IncidentEventDB(
            incident_id=incident_id,
            cluster_id=cluster_id,
            org_id=require_org_id(org_id),
            pod_name=pod_name,
            namespace=namespace,
            event_type=event_type,
            details=details,
            ts=ts or datetime.now(timezone.utc).isoformat(),
        )
    )


DEMO_SIMULATED = "Demo cluster: the fix was simulated; nothing ran in a real cluster."


def runs_no_agent_demo(cluster: Optional[ClusterDB]) -> bool:
    """A demo cluster no agent pushes to: its fixes are simulated. (A demo cluster an agent pushes to gets them
    dispatched like any agent cluster.)"""
    return bool(cluster is not None and cluster.is_mock and not cluster.last_telemetry_pushed_at)


def simulate_demo_fix(db: Session, cluster_id: str, pod_name: str, act: Optional[RemediationActionDB], now: str) -> None:
    """On a demo cluster a fix 'runs' at once: the workload's open incidents resolve and a PENDING fix becomes
    SIMULATED. No agent runs there, so without this an approved fix would wait forever. The caller commits."""
    open_incs = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster_id, IncidentDB.status == "ACTIVE").all()
    for inc in open_incs:
        if pod_name in ("target-workload", "all") or same_workload(inc.pod_name, pod_name, owner_of(inc), owner_of(act)):
            inc.status = "RESOLVED"
            inc.resolved_at = now
    if act is not None and act.status == "PENDING":
        act.status = "SIMULATED"
        act.completed_at = now
        act.verification_details = DEMO_SIMULATED


# Raising memory again and again usually means a leak: the limit only buys time, and each raise takes more of the node.
MAX_MEMORY_RAISES_PER_DAY = 2
# Each time costs more, for good.
MAX_VOLUME_GROWTHS_PER_DAY = 2


# How a fix that isn't proposed again for the same incident ended; any other fix is only held back once it was rejected. A
# run that wasn't confirmed failed after the agent stopped waiting for it, or the incident would be over; a volume that
# wasn't confirmed can have grown and need more.
_NOT_PROPOSED_AGAIN = {
    "rerun_job": ("REJECTED", "FAILED", "UNVERIFIED"), "grow_volume": ("REJECTED", "FAILED"), "lower_requests": ("REJECTED", "FAILED", "UNVERIFIED"),
}
# Somebody decided on the fix. One that expired was decided by nobody.
_DECIDED = ("REJECTED", "COMPLETED", "FAILED", "UNVERIFIED", "REGRESSED", "SIMULATED")


def _decided_already(
    db: Session,
    cluster_id: str,
    namespace: str,
    name: str,
    action: str,
    owner: Optional[Owner],
    target_revision: Optional[str] = None,
    runbook: Optional[dict[str, Any]] = None,
) -> Optional[str]:
    """How this fix ended, if somebody rejected it or it didn't help since the open incident began. The app keeps failing
    until its cause is gone: without this, a rejected fix would be back in the queue with the next report.

    An app's pods get new names, and each its own incident: for a fix of an app the last 24 hours count as well. The last
    decision counts: somebody who rejected a fix can have started it later. A rejection is about the app's version at that
    time (`target_revision`; it counts when either isn't known), and one of a runbook about its steps at that time. A fix
    that failed can have changed the version itself."""
    incident = (
        db.query(IncidentDB)
        .filter(IncidentDB.cluster_id == cluster_id, same_pod(namespace, name), IncidentDB.status == "ACTIVE")
        .order_by(IncidentDB.created_at.desc())
        .first()
    )
    since = parse_utc_datetime(incident.created_at) if incident else None
    if action not in ALWAYS_APPROVED_ACTIONS:
        since = min(since or datetime.now(timezone.utc), datetime.now(timezone.utc) - timedelta(hours=24))
    if since is None:
        return None
    decided = db.query(RemediationActionDB).filter(
        RemediationActionDB.cluster_id == cluster_id,
        RemediationActionDB.namespace == namespace,
        RemediationActionDB.action_type == action,
        RemediationActionDB.status.in_(_DECIDED),
        RemediationActionDB.cost_facts.is_(None),  # a decision about costs says nothing about an app that fails
        RemediationActionDB.queued_at >= since.replace(microsecond=0),
    ).order_by(RemediationActionDB.queued_at.desc())
    if runbook is not None:
        decided = decided.filter(RemediationActionDB.runbook_id == runbook["id"], RemediationActionDB.runbook_version == runbook["version"])

    def _counts(act: RemediationActionDB) -> bool:
        if not target_revision or not act.target_revision or act.target_revision == target_revision:
            return True
        return action in _NOT_PROPOSED_AGAIN and act.status != "REJECTED"

    last = next((a.status for a in decided if _counts(a) and same_target(action, a.pod_name, name, owner_of(a), owner)), None)
    return last if last in _NOT_PROPOSED_AGAIN.get(action, ("REJECTED",)) else None


def _repeat_block_reason(
    db: Session,
    cluster_id: str,
    namespace: str,
    pod_name: str,
    action: str,
    initiated_by: str,
    owner: Optional[Owner] = None,
    target_revision: Optional[str] = None,
    runbook: Optional[dict[str, Any]] = None,
) -> Optional[str]:
    """Why this fix must not run again on this workload (this pod, for a per-pod fix) now, or None."""
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    history = [
        a
        for a in db.query(RemediationActionDB).filter(
            RemediationActionDB.cluster_id == cluster_id,
            RemediationActionDB.namespace == namespace,
            RemediationActionDB.queued_at >= since,
            RemediationActionDB.status.in_(["COMPLETED", "UNVERIFIED", "REGRESSED"]),
        )
        if normalize_action_name(a.action_type or "") == action
        and same_target(action, a.pod_name, pod_name, owner_of(a), owner)
    ]
    if action == "scale_memory" and len(history) >= MAX_MEMORY_RAISES_PER_DAY:
        return (
            f"Memory of this workload was already raised {len(history)} times in 24 hours: that usually means a "
            "memory leak, which a higher limit only postpones. Find the leak or set the limit in the manifest."
        )
    if action == "grow_volume" and len(history) >= MAX_VOLUME_GROWTHS_PER_DAY:
        return (
            f"This volume was already made bigger {len(history)} times in 24 hours. Find out what fills it, or it will be full again."
        )
    if initiated_by == "ai":
        ended = _decided_already(db, cluster_id, namespace, pod_name, action, owner, target_revision, runbook)
        if ended:
            why = "Somebody rejected this fix" if ended == "REJECTED" else "This fix was already tried for this incident and didn't solve it"
            return f"{why}, so it isn't proposed again. An operator can still start it."
    if initiated_by == "ai" and any(a.status == "REGRESSED" for a in history):
        return f"This fix ({fix_name(action)}) already ran on this workload and the error came back, so it isn't repeated automatically."
    return None


def reported_agent_permissions(db: Session, cluster_id: str) -> Optional[dict]:
    """The RBAC profile the cluster's agent last reported (agent 1.4.0+, Helm chart), or None if unknown."""
    cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
    if not cluster or not cluster.raw_telemetry_json:
        return None
    try:
        permissions = json.loads(cluster.raw_telemetry_json).get("permissions")
    except (ValueError, AttributeError):
        return None
    return permissions if isinstance(permissions, dict) else None


def agent_permission_block_reason(permissions: Optional[dict], target_namespaces: list[str]) -> Optional[str]:
    """Why the agent can't apply a fix in these namespaces, judged by its reported RBAC profile, or None.

    An agent that reports nothing (older agents, or agent.py run by hand) is not judged: if it lacks a
    permission, kubectl's "forbidden" error is reported back when the fix runs.
    """
    if not isinstance(permissions, dict):
        return None
    profile = permissions.get("profile")
    if profile == "readonly":
        return (
            "The agent in this cluster is installed read-only (rbac.profile=readonly), so it can't apply fixes. "
            "To allow them, upgrade the agent with --set rbac.profile=remediation, or with "
            "rbac.profile=remediation-namespaced and the namespaces it may change in rbac.remediationNamespaces."
        )
    if profile == "remediation-namespaced":
        allowed = {str(n) for n in (permissions.get("namespaces") or []) if n}
        for target_ns in target_namespaces:
            if target_ns not in allowed:
                listed = ", ".join(sorted(allowed)) or "none"
                return (
                    f"The agent in this cluster may only change the namespaces {listed} "
                    f"(rbac.profile=remediation-namespaced), not '{target_ns}'. "
                    f"Add {target_ns} to rbac.remediationNamespaces and upgrade the agent to allow fixes there."
                )
    return None


def _reported_rollback_target(
    db: Session, cluster_id: str, namespace: str, pod_name: str, owner: Optional[Owner]
) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    """The revision to go back to by the cluster's last report, and what that changes. None (older agents; the app isn't
    failing) for what isn't known."""
    cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
    try:
        deployments = json.loads((cluster.raw_telemetry_json if cluster else None) or "{}").get("deployments")
    except (ValueError, AttributeError):
        return None, None
    dep = find_deployment(deployments if isinstance(deployments, list) else [], namespace, pod_name, owner)
    target = rollback_target(dep)
    return (target["revision"], change_of_rollback(dep, target)) if target else (None, None)


# Every recorded agent report on a fix starts with this; the UNVERIFIED written when no report came doesn't.
REPORT_PREFIX = "[Before -> After:"
# A restart that didn't help isn't suggested again for this long.
RESTART_FAILED_MEMORY = timedelta(hours=1)


def restarts_that_failed(db: Session, cluster_id: str) -> list[RemediationActionDB]:
    """The cluster's restarts of the last hour after which the app still failed, by the agent's own check. Not those
    that never ran (a refused permission) or whose result never came."""
    recent = (
        db.query(RemediationActionDB)
        .filter(
            RemediationActionDB.cluster_id == cluster_id,
            RemediationActionDB.status.in_(["FAILED", "UNVERIFIED", "REGRESSED"]),
            RemediationActionDB.completed_at >= datetime.now(timezone.utc) - RESTART_FAILED_MEMORY,
        )
        .all()
    )
    return [
        a for a in recent
        if normalize_action_name(a.action_type or "") == "restart"
        and (a.rolled_back or a.status == "REGRESSED" or (a.status == "UNVERIFIED" and (a.verification_details or "").startswith(REPORT_PREFIX)))
    ]


def restart_failed_at(restarts: list[RemediationActionDB], issue: dict, deployments: Any) -> Optional[str]:
    """When a restart of this issue's workload last didn't help, or None. One from before the app's current version
    says nothing about that version."""
    namespace, pod, owner = issue.get("namespace") or "default", issue.get("pod_name"), owner_of(issue)
    dep = find_deployment(deployments if isinstance(deployments, list) else [], namespace, pod or "", owner)
    since = parse_utc_datetime(((dep or {}).get("version_log") or {}).get("since"))
    failed = [
        done for a in restarts
        if (a.namespace or "default") == namespace and same_workload(a.pod_name, pod, owner_of(a), owner)
        and (done := parse_utc_datetime(a.completed_at)) is not None and (since is None or done >= since)
    ]
    return max(failed).isoformat() if failed else None


def evaluate_and_queue_remediation(
    db: Session,
    cluster_id: str,
    org_id: str,
    pod_name: str,
    namespace: str,
    action_type: str,
    reason: str = "",
    current_memory_mb: Optional[float] = None,
    respect_ai_toggle: bool = True,
    initiated_by: str = "ai",
    agent_permissions: Optional[dict] = None,
    target_revision: Optional[str] = None,
    runbook: Optional[dict[str, Any]] = None,
    owner: Optional[Owner] = None,
    rollback_to: Optional[str] = None,
    rollback_change: Optional[dict[str, Any]] = None,
    needs_approval: bool = False,
    target_size: Optional[str] = None,
    planned_command: Optional[str] = None,
    instead_of: Optional[str] = None,
    cost_facts: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Evaluates per-cluster policy and queues either PENDING (auto) or PENDING_APPROVAL (approve).

    `initiated_by` is "ai" for autonomous actions or "human" for an operator's explicit request. Without a saved
    policy, AI actions wait for approval while human requests run directly (both still subject to the action and
    namespace allowlists and throttling). A saved "approve" policy holds both for approval.

    `agent_permissions` is what the agent reports in the telemetry being processed; without it, the permissions the
    agent last reported are read from the cluster. A fix the agent isn't allowed to apply is refused.

    `target_revision` is the version of the failing pod's workload (app.services.stale_fixes.target_revision_for):
    the fix is not run once the workload moved on, and one somebody rejected can be proposed again for another version.

    `rollback_to` is the revision a rollback goes back to and `rollback_change` what that changes (the fix plan's); without
    them, what the last report gives.

    `needs_approval` (the fix plan's) keeps a fix ZELQORA proposes waiting for a person, also in "auto" mode. Those in
    ALWAYS_APPROVED_ACTIONS wait also when a person started them.

    `target_size` and `planned_command` (the fix plan's) are the size a volume is made, what a container asks for from now on
    or its new memory limit, and what such a fix or running a job again does, for the approver.

    `owner` is the pod's controller in the telemetry being processed; without it, the one the agent last reported.

    `runbook` ({"id", "name", "version", "steps"}, steps already normalized) queues a runbook run (action_type
    "runbook", app.services.runbooks): it acts on the workload, and each of its change steps must be allowed. `instead_of` is
    the built-in fix that ZELQORA proposes it in place of.

    `cost_facts` marks a fix for an app that works, proposed to lower costs (app.services.cheaper_requests): it always waits
    for approval, also when a person proposed it and the cluster's mode is "auto".
    """
    ai_cfg = _resolve_ai_config(org_id)
    if respect_ai_toggle and not (ai_cfg.get("enabled") and ai_cfg.get("auto_heal", True)):
        return {"queued": False, "status": "SKIPPED", "reason": "AI auto-heal disabled"}

    policy = get_cluster_policy(db, cluster_id, org_id)
    mode = policy["mode"]
    if initiated_by == "human" and not policy.get("configured", True):
        mode = "auto"
    if mode == "off":
        return {"queued": False, "status": "BLOCKED_BY_POLICY", "reason": "This cluster's rules allow no fixes. An admin can change them under Automation, Rules."}

    canonical_action = RUNBOOK_ACTION if runbook is not None else canonicalize_action(action_type)
    if canonical_action is None:
        return {
            "queued": False,
            "status": "BLOCKED_BY_POLICY",
            "reason": f"Action '{str(action_type)[:64]}' is not a supported remediation action",
        }
    action_type = canonical_action

    target_namespaces = list(dict.fromkeys([namespace, _ACTION_TARGET_NAMESPACE.get(canonical_action, namespace)]))
    allowed_ns = policy["allowed_namespaces"]
    for target_ns in target_namespaces:
        if not namespace_allowed(target_ns, allowed_ns):
            protected = " (protected system namespace: name it in the rules to allow it)" if target_ns in PROTECTED_NAMESPACES else ""
            return {
                "queued": False,
                "status": "BLOCKED_BY_POLICY",
                "reason": f"This cluster's rules don't allow fixes in the namespace '{target_ns}'{protected}.",
            }

    permissions = agent_permissions if agent_permissions is not None else reported_agent_permissions(db, cluster_id)
    not_permitted = agent_permission_block_reason(permissions, target_namespaces)
    if not_permitted:
        return {
            "queued": False,
            "status": "BLOCKED_BY_POLICY",
            "blocked_by": "agent_permissions",
            "reason": not_permitted,
        }

    # Removing finalizers skips the cleanup they guard (often a storage detach): never without a person's OK.
    if canonical_action == "clear_finalizers" and initiated_by == "ai" and mode == "auto":
        mode = "approve"
    if needs_approval and initiated_by == "ai" and mode == "auto":
        mode = "approve"
    if (cost_facts or canonical_action in ALWAYS_APPROVED_ACTIONS) and mode == "auto":
        mode = "approve"
    if canonical_action in _SIZED_ACTIONS and not target_size:
        what = "how big this volume should be" if canonical_action == "grow_volume" else "how much this app needs"
        return {"queued": False, "status": "BLOCKED_BY_POLICY", "reason": f"The cluster's last report doesn't say {what}."}
    # A runbook proposed for an error (v4 item 20, part B) is an organization's own fix chosen by an error type:
    # a person approves each run.
    if runbook is not None and initiated_by == "ai" and mode == "auto":
        mode = "approve"

    allowed_acts = {normalize_action_name(a) for a in policy["allowed_actions"]}
    if runbook is not None:
        from app.services.runbooks import step_policy_actions

        needed = step_policy_actions(runbook["steps"])
        missing = [a for a in needed if a not in allowed_acts]
        if "*" not in policy["allowed_actions"] and missing:
            return {
                "queued": False,
                "status": "BLOCKED_BY_POLICY",
                "reason": f"The runbook needs fixes this cluster's rules don't allow: {', '.join(map(fix_name, missing))}.",
            }
    elif "*" not in policy["allowed_actions"] and canonical_action not in allowed_acts:
        return {
            "queued": False,
            "status": "BLOCKED_BY_POLICY",
            "reason": f"This cluster's rules don't allow this kind of fix: {fix_name(canonical_action)}.",
        }

    # One open fix per workload, not per pod, for fixes that replace every pod of the workload: two at once could
    # undo each other (an automatic rollback of one reverting the other's change) or stack memory raises.
    # Clearing finalizers and deleting act on one pod, so those only collide with the same pod.
    def _collides(other: RemediationActionDB) -> bool:
        other_action = normalize_action_name(other.action_type or "")
        if canonical_action in _POD_LEVEL_ACTIONS or other_action in _POD_LEVEL_ACTIONS:
            return other.pod_name == pod_name
        return same_workload(other.pod_name, pod_name, owner_of(other), owner)

    if owner is None:
        owner = reported_owner(db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first(), namespace, pod_name)
    lock_cluster(db, cluster_id)
    open_actions = (
        db.query(RemediationActionDB)
        .filter(
            RemediationActionDB.cluster_id == cluster_id,
            RemediationActionDB.namespace == namespace,
            RemediationActionDB.status.in_(["PENDING", "PENDING_APPROVAL", "DISPATCHED", "PULL_REQUEST"]),
        )
        .order_by(RemediationActionDB.queued_at.asc())
        .all()
    )
    in_git = [a for a in open_actions if a.status == "PULL_REQUEST"]
    existing_rem = next((a for a in open_actions if a not in in_git and _collides(a)), None)
    if existing_rem is None and any(a.action_type in (canonical_action, instead_of) and _collides(a) for a in in_git):
        # A review can take days: only the same fix waits for it, and that one can still be run from its own card.
        return {
            "queued": False,
            "status": "BLOCKED_BY_POLICY",
            "blocked_by": "pull_request",
            "reason": "The fix for this error is in Git and waits for its pull request to be merged. To run it now as well, use the Approvals page.",
        }
    if existing_rem:
        return {"queued": False, "status": existing_rem.status, "action_id": existing_rem.id, "deduplicated": True}

    blocked = _repeat_block_reason(db, cluster_id, namespace, pod_name, canonical_action, initiated_by, owner, target_revision, runbook)
    if blocked:
        return {"queued": False, "status": "BLOCKED_BY_POLICY", "blocked_by": "earlier_fixes", "reason": blocked}

    throttled, throttle_msg = is_action_throttled(
        db,
        cluster_id=cluster_id,
        pod_name=pod_name,
        namespace=namespace,
        max_actions_per_hour=policy["max_actions_per_hour"],
        action=canonical_action,
        owner=owner,
    )
    if throttled:
        return {"queued": False, "status": "THROTTLED", "throttled": True, "reason": throttle_msg}

    target_limit = (target_size or compute_scaled_memory_limit(current_memory_mb)) if canonical_action == "scale_memory" else None
    if runbook is not None:
        from app.services.runbooks import steps_summary

        proposed_cmd = f"Runbook '{runbook['name']}' (version {runbook['version']}): {steps_summary(runbook['steps'])}"
    else:
        preview = execute_self_healing(
            cluster_id=cluster_id,
            pod_name=pod_name,
            namespace=namespace,
            action=action_type,
            dry_run=True,
            current_memory_mb=current_memory_mb,
            planned_command=planned_command,
            target_memory_limit=target_limit,
        )
        proposed_cmd = preview.get("proposed_command") or preview.get("executed_command")
        if canonical_action != "rollback":
            rollback_to = rollback_change = None
        else:
            if not rollback_to:
                rollback_to, rollback_change = _reported_rollback_target(db, cluster_id, namespace, pod_name, owner)
            if rollback_to and proposed_cmd:
                proposed_cmd = f"{proposed_cmd} --to-revision={rollback_to}"

    now_iso = datetime.now(timezone.utc).isoformat()
    act_status = "PENDING_APPROVAL" if mode == "approve" else "PENDING"
    act_id = f"act-ai-{uuid.uuid4().hex[:8]}"

    new_act = RemediationActionDB(
        id=act_id,
        cluster_id=cluster_id,
        org_id=org_id,
        action_type=action_type,
        pod_name=pod_name,
        namespace=namespace,
        status=act_status,
        proposed_command=proposed_cmd,
        reason=reason or f"Autonomous remediation for {pod_name}",
        target_memory_limit=target_limit,
        target_revision=target_revision,
        rollback_to=rollback_to if runbook is None else None,
        rollback_change=json.dumps(rollback_change) if rollback_change and runbook is None else None,
        target_size=target_size if canonical_action in _SIZED_ACTIONS else None,
        cost_facts=json.dumps(cost_facts) if cost_facts else None,
        queued_at=now_iso,
    )
    remember_owner(new_act, owner)
    if runbook is not None:
        new_act.runbook_id = runbook["id"]
        new_act.runbook_name = runbook["name"]
        new_act.runbook_version = runbook["version"]
        new_act.runbook_steps = json.dumps(runbook["steps"])
    if act_status == "PENDING_APPROVAL":
        # The approver sees whether Kubernetes would accept the fix: the agent checks it with a dry run (v4 item 19).
        from app.services.remediation_preview import dry_run_unavailable_reason, mark_dry_run_requested

        cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
        if dry_run_unavailable_reason(cluster) is None:
            mark_dry_run_requested(new_act)
    db.add(new_act)
    # Sessions don't autoflush: without this, a second issue of the same workload in the same telemetry push
    # wouldn't see this action and would queue a duplicate.
    db.flush()
    record_incident_event(
        db,
        cluster_id=cluster_id,
        org_id=org_id,
        pod_name=pod_name,
        namespace=namespace,
        event_type="PENDING_APPROVAL" if act_status == "PENDING_APPROVAL" else "QUEUED",
        details=f"action={action_type}, mode={mode}, cmd={proposed_cmd}",
        ts=now_iso,
    )
    return {
        "queued": act_status == "PENDING",
        "pending_approval": act_status == "PENDING_APPROVAL",
        "action_id": act_id,
        "action_type": action_type,
        "status": act_status,
        "target_memory_limit": target_limit,
        "proposed_command": proposed_cmd,
    }
