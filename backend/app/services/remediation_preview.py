"""What a fix waiting for approval would do, shown to the person approving it (roadmap item 19, part A).

Two parts:
- the preview, from the agent's last report: the workload, what changes, how many pods are replaced and what users
  would notice (app.services.restart_impact). It needs nothing from the agent and is computed when the list is read.
- the dry run: the agent (1.10.0+) sends the fix's changes to the Kubernetes API with --dry-run=server, which checks
  the agent's permissions, validation, quotas and admission webhooks and keeps nothing. The server asks for one when a
  fix starts waiting for approval on a cluster with an agent, and again when someone asks. Dry runs are signed under
  their own prefix (app.core.action_signing), so their signature can never make an agent change anything.

The rollback plan (part B): what happens if the fix fails and how it would be undone afterwards. It describes what
the agent does (app.agent.push_agent.execute_and_verify_remediation) and what the server watches after
(app.api.telemetry_routes), so it is built here from the preview and the dry run, and asks nothing of the agent.

States of `remediation_actions.dry_run_status`: REQUESTED (waiting for the agent's next push), SENT (in a push
answer), then PASSED or FAILED with the agent's report. A dry run sent but not answered within
DRY_RUN_ANSWER_SECONDS shows as NO_ANSWER and can be asked for again.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.action_signing import ed25519_signature_fields
from app.core.rbac import scoped_query
from app.core.time_utils import parse_utc_datetime
from app.db.models import ClusterDB, RemediationActionDB, UserDB
from app.services.agent_versions import MIN_DRY_RUN_VERSION, MIN_ROLLBACK_TO_VERSION, MIN_RUNBOOK_VERSION, version_at_least
from app.services.audit import record_audit_event
from app.services.direct_collection import is_direct_cluster
from app.services.fix_planner import amounts_text, reported_amounts, time_text
from app.services.remediation_policy import ALWAYS_APPROVED_ACTIONS, normalize_action_name
from app.services.restart_impact import assess_restart_impact, find_deployment
from app.services.rollback_in_git import images_text
from app.services.self_healing import reported_mb
from app.services.workload_owner import owner_of, workload_of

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


def cost_facts_of(act: RemediationActionDB) -> dict[str, Any]:
    """Why a lower request was proposed on the Costs page; empty for every other fix."""
    try:
        facts = json.loads(act.cost_facts or "{}")
    except ValueError:
        return {}
    return facts if isinstance(facts, dict) else {}


def _change_text(action: str, workload: str, namespace: str, pod: str, act: RemediationActionDB, revision: Optional[str], was: str = "") -> str:
    if action == "restart":
        return f"Restarts every pod of {workload} in {namespace}: each is replaced by a new copy of the same version."
    if action == "scale_memory":
        target = act.target_memory_limit
        raised = f"to {target}" if target else "by 50%, and by at least 256Mi"
        return (
            f"Raises the memory limit of {workload}'s crashing container {raised}, never above the largest node's "
            "memory, then replaces its pods one at a time."
        )
    if action == "rollback":
        current = f" from revision {revision}" if revision else ""
        to = f"revision {act.rollback_to}" if act.rollback_to else "an earlier version"
        return f"Rolls {workload} back{current} to {to}{images_text(act.rollback_change)}, replacing its pods one at a time."
    if action == "delete":
        return f"Deletes pod {pod}; its controller starts a replacement."
    if action == "clear_finalizers":
        return (
            f"Removes the finalizers of pod {pod} so Kubernetes can finish deleting it. Whatever they were waiting for "
            "(often a volume detach or an external cleanup) is skipped."
        )
    if action == "coredns_reload":
        return "Restarts CoreDNS, the cluster's DNS: lookups from every namespace can slow down while it restarts."
    if action == "rerun_job":
        if act.owner_kind == "CronJob":
            return f"Runs scheduled job {pod} in {namespace} once now, from the start, as it is defined now. Its schedule stays as it is."
        return f"Starts a copy of job {pod} in {namespace}, which does everything the job does, from the start. The failed job stays with its log."
    if action == "grow_volume":
        return f"Makes volume {pod} in {namespace} bigger{was}, to {act.target_size}. Its data stays."
    if action == "lower_requests":
        container, _, numbers = str(act.target_size or "").partition(":")
        costs = cost_facts_of(act)
        change = f"from {amounts_text(reported_amounts(costs, 'asked'))} to {amounts_text(reported_amounts(costs, 'lower_to'))}" if costs else f"to {numbers.replace(',', ' and ')}"
        return (
            f"Lowers what container '{container}' of {workload} in {namespace} asks for, {change}, then "
            "replaces its pods one at a time. Its limits stay as they are."
        )
    if action == "runbook":
        from app.services.runbooks import parse_steps, steps_summary

        return (
            f"Runs runbook '{act.runbook_name}' (version {act.runbook_version}) on {workload} in {namespace}, "
            f"stopping at the first step that fails: {steps_summary(parse_steps(act.runbook_steps))}."
        )
    return f"Runs '{action}' on {pod}."


# Runbook steps that change the pod template, so every pod of the workload is replaced.
_TEMPLATE_STEPS = frozenset({"restart", "rollback", "scale_memory"})


def _runbook_step_types(act: RemediationActionDB) -> set[str]:
    from app.services.runbooks import parse_steps

    return {str(s.get("type")) for s in parse_steps(act.runbook_steps) if isinstance(s, dict)}


def _runbook_view(act: RemediationActionDB) -> dict[str, Any]:
    """The runbook a run was started from, and the copy of its steps it runs."""
    from app.services.runbooks import parse_steps, step_text

    steps = parse_steps(act.runbook_steps)
    return {
        "id": act.runbook_id,
        "name": act.runbook_name,
        "version": act.runbook_version,
        "steps": steps,
        "step_texts": [step_text(s) for s in steps if isinstance(s, dict)],
    }


def _volume_now(cluster: Optional[ClusterDB], namespace: str, name: str) -> str:
    """", from 10Gi (95% full)" for a volume in the cluster's last report, else ""."""
    issues = _telemetry(cluster).get("issues")
    for issue in issues if isinstance(issues, list) else []:
        if isinstance(issue, dict) and issue.get("status") == "VolumeAlmostFull" and (issue.get("namespace") or "default", issue.get("pod_name")) == (namespace, name):
            facts = issue.get("volume") if isinstance(issue.get("volume"), dict) else {}
            return f", from {facts['size']} ({facts.get('percent')}% full)" if facts.get("size") else ""
    return ""


def _memory_limit_now(cluster: Optional[ClusterDB], namespace: str, pod: str) -> Optional[str]:
    """"32Mi": the limit a memory fix would raise, from the cluster's last report (agents from 1.24), else None."""
    issues = _telemetry(cluster).get("issues")
    for issue in issues if isinstance(issues, list) else []:
        if isinstance(issue, dict) and (issue.get("namespace") or "default", issue.get("pod_name")) == (namespace, pod):
            limit = reported_mb(issue.get("memory_limit_mb"))
            return f"{round(limit)}Mi" if limit else None
    return None


def build_preview(act: RemediationActionDB, cluster: Optional[ClusterDB], now: Optional[datetime] = None) -> dict[str, Any]:
    """What `act` would change and who would notice, from the cluster's last report (nothing asked of the agent)."""
    now = now or datetime.now(timezone.utc)
    action = normalize_action_name(act.action_type or "")
    namespace = act.namespace or "default"
    pod = act.pod_name or ""
    deployments = _telemetry(cluster).get("deployments") or []
    target_ns, target = ("kube-system", "coredns") if action == "coredns_reload" else (namespace, pod)
    owner = None if action == "coredns_reload" else owner_of(act)
    dep = find_deployment(deployments, target_ns, target, owner) if isinstance(deployments, list) else None
    step_types = _runbook_step_types(act) if action == "runbook" else set()
    if action == "runbook":
        # A runbook replaces the workload's pods when a step changes the pod template, as a restart does.
        impact_action = "restart" if step_types & _TEMPLATE_STEPS else "delete" if "delete_pod" in step_types else "none"
    else:
        impact_action = action
    impact = assess_restart_impact(
        deployments if isinstance(deployments, list) else [], namespace, pod, impact_action, owner=owner
    )

    replicas = dep.get("replicas") if dep else None
    pods_replaced: Optional[int]
    if action == "runbook":
        if step_types & _TEMPLATE_STEPS:
            pods_replaced = replicas if isinstance(replicas, int) else None
        else:
            pods_replaced = 1 if "delete_pod" in step_types else 0
    elif action == "delete":
        pods_replaced = 1
    elif action == "clear_finalizers" or action in ALWAYS_APPROVED_ACTIONS:
        pods_replaced = 0
    else:
        pods_replaced = replicas if isinstance(replicas, int) else None
    owned_by = workload_of(pod, owner) if owner else None
    workload = (owned_by[1] if owned_by else None) or (dep or {}).get("name") or (impact or {}).get("deployment") or target
    revision = (dep or {}).get("revision")

    pushed = parse_utc_datetime(cluster.last_telemetry_pushed_at) if cluster is not None else None
    return {
        "action": action,
        "workload": workload,
        "namespace": target_ns,
        "change": _change_text(action, workload, target_ns, pod, act, revision, _volume_now(cluster, namespace, pod) if action == "grow_volume" else ""),
        "pods_replaced": pods_replaced,
        "replicas": replicas,
        "ready_replicas": (dep or {}).get("ready_replicas"),
        "strategy": (dep or {}).get("strategy"),
        "image": (dep or {}).get("image") or None,
        "revision": revision,
        "memory_limit_now": _memory_limit_now(cluster, namespace, pod) if action == "scale_memory" else None,
        "cluster_wide": action == "coredns_reload",
        "runbook": _runbook_view(act) if action == "runbook" else None,
        "impact": {"level": impact["level"], "summary": impact["summary"]} if impact else None,
        "data_age_seconds": int((now - pushed).total_seconds()) if pushed else None,
    }


# The agent's default wait for new pods to be ready (ROLLOUT_VERIFY_TIMEOUT), and how long the server then watches a
# verified fix for the error coming back (app.api.telemetry_routes.REGRESSION_WATCH_SECONDS).
_ROLLOUT_TIMEOUT_TEXT = "2 minutes unless the agent's ROLLOUT_VERIFY_TIMEOUT says otherwise"
_REGRESSION_WATCH_MINUTES = 15
# Used with fullmatch: `$` would also accept a name ending in a line break.
_WORKLOAD_REF = re.compile(r"(deployment|statefulset|daemonset)/([a-z0-9]([-a-z0-9.]*[a-z0-9])?)")
_K8S_NAME = re.compile(r"[a-z0-9]([-a-z0-9.]*[a-z0-9])?")


def fix_view(
    act: RemediationActionDB, cluster: Optional[ClusterDB], now: Optional[datetime] = None, to_git: bool = False
) -> dict[str, Any]:
    """A fix as the Approvals page and its incident show it. While it waits for approval it has what it would do
    (`preview`), when it expires if nobody decides, the agent's dry run and the rollback plan; a reviewed one keeps its dry run, if one was made. `to_git`:
    whether fixes for this cluster can go to a repository (app.services.fix_pull_requests)."""
    from app.services.fix_pull_requests import came_from_git, pull_request_view
    from app.services.stale_fixes import approval_expiry_hours

    preview = dry_run = rollback_plan = expires_at = None
    if act.status == "PENDING_APPROVAL":
        since = parse_utc_datetime(act.queued_at)
        expires_at = since and since + timedelta(hours=approval_expiry_hours())
        preview = build_preview(act, cluster, now)
        dry_run = dry_run_view(act, cluster, now)
        rollback_plan = build_rollback_plan(act, preview, dry_run)
    elif act.dry_run_status:
        dry_run = dry_run_view(act, cluster, now)
    return {
        "action_id": act.id,
        "cluster_id": act.cluster_id,
        "cluster_name": cluster.name if cluster is not None else act.cluster_id,
        "action_type": act.action_type,
        "pod_name": act.pod_name,
        "namespace": act.namespace,
        "status": act.status,
        "proposed_command": None if came_from_git(act) else act.proposed_command,
        "reason": act.reason,
        "for_costs": bool(act.cost_facts),
        "target_memory_limit": act.target_memory_limit,
        "approved_by": act.approved_by,
        "approved_at": act.approved_at,
        "rolled_back": bool(act.rolled_back),
        "verification_details": act.verification_details,
        "queued_at": act.queued_at,
        "expires_at": expires_at,
        "completed_at": act.completed_at,
        "preview": preview,
        "dry_run": dry_run,
        "rollback_plan": rollback_plan,
        **pull_request_view(act, cluster, to_git),
    }


def _workload_ref(preview: dict[str, Any], dry_run: Optional[dict[str, Any]]) -> Optional[str]:
    """kind/name of the workload the fix changes: the dry run's (the agent resolved it), else a reported Deployment."""
    reported = str((dry_run or {}).get("workload") or "")
    if _WORKLOAD_REF.fullmatch(reported) and len(reported) <= 270:
        return reported
    name = str(preview.get("workload") or "")
    # The preview found the Deployment in the agent's report only when it knows its replicas.
    if preview.get("replicas") is not None and _K8S_NAME.fullmatch(name) and len(name) <= 253:
        return f"deployment/{name}"
    return None


def _undo_command(ref: str, namespace: str, revision: Optional[str]) -> str:
    """`kubectl rollout undo`, to `revision` when it's a Deployment revision (other kinds number theirs apart)."""
    to = f" --to-revision={revision}" if revision and revision.isdigit() and ref.startswith("deployment/") else ""
    return f"kubectl rollout undo {ref} -n {namespace}{to}"


def build_rollback_plan(
    act: RemediationActionDB, preview: dict[str, Any], dry_run: Optional[dict[str, Any]] = None
) -> dict[str, Any]:
    """What happens if `act` fails and how it would be undone once it ran, for the person approving it.

    `reversible` is "yes", "no" or "nothing_to_undo" (a restart: the new pods run what the old ones ran).
    """
    action = preview.get("action") or normalize_action_name(act.action_type or "")
    if action == "runbook":
        return _runbook_rollback_plan(act, preview, dry_run)
    namespace = preview.get("namespace") or act.namespace or "default"
    pod = act.pod_name or ""
    ref = _workload_ref(preview, dry_run)
    target = ref or str(preview.get("workload") or pod)
    # The reported revision is that of the Deployment the preview found: only for that workload.
    revision = preview.get("revision") if ref == f"deployment/{preview.get('workload')}" else None
    revision = str(revision) if revision is not None else None
    on_delete = "OnDelete" in str((dry_run or {}).get("details") or "")
    valid_ns = bool(_K8S_NAME.fullmatch(namespace))
    caveats: list[str] = []
    commands: list[str] = []

    watch = (
        f"The agent waits for the new pods to be ready ({_ROLLOUT_TIMEOUT_TEXT}), then checks for about 15 s that "
        f"none of them fails. For {_REGRESSION_WATCH_MINUTES} minutes after, the same kind of error on {target} marks "
        "the fix as regressed; nothing is undone automatically then."
    )
    stays_open = "the fix is reported as failed or not confirmed and the incident stays open"
    costs = cost_facts_of(act)
    if costs:
        watch = (
            f"The agent waits for the new pods to be ready ({_ROLLOUT_TIMEOUT_TEXT}), then checks for about 15 s that none of them "
            f"fails. If {target} has any problem in the {_REGRESSION_WATCH_MINUTES} minutes after, it is said with this fix; nothing is undone automatically then."
        )
        stays_open = "the fix is reported as not confirmed"

    if action in ("restart", "scale_memory", "lower_requests"):
        again = f" and, as {target} uses OnDelete, replaces pod {pod} again" if on_delete else ""
        on_failure = (
            f"If the new pods aren't ready in time, the agent runs kubectl rollout undo on {target} by itself{again}, "
            "and reports the fix as rolled back. If they become ready but still fail, nothing is undone: "
            f"{stays_open}."
        )
    elif action == "rollback":
        on_failure = (
            "Not undone automatically: undoing a rollback would bring back the version that was failing. If the pods "
            f"aren't ready in time or still fail, {stays_open}."
        )
    elif action == "delete":
        on_failure = (
            f"Nothing to undo automatically: the controller has already started a replacement. If it isn't ready in "
            f"time or still fails, {stays_open}."
        )
    elif action == "clear_finalizers":
        watch = (
            f"The agent waits up to 30 s for pod {pod} to finish deleting. For {_REGRESSION_WATCH_MINUTES} minutes "
            "after, the same kind of error on it marks the fix as regressed."
        )
        on_failure = "If the pod is still there after 30 s, the fix is reported as not confirmed. Nothing is undone."
    elif action == "coredns_reload":
        on_failure = (
            "Not undone automatically: if the new CoreDNS pods aren't ready in time, the fix is reported as failed. "
            "Check deployment/coredns in kube-system."
        )
    elif action == "rerun_job":
        watch = (
            "The agent waits up to 5 minutes for the new run to end. If it takes longer, the fix shows as not confirmed, and the "
            "incident closes by itself when the run works."
        )
        on_failure = "If the new run fails too, the fix is reported as failed with how it ended, and the incident stays open. It isn't run again by itself."
    elif action == "grow_volume":
        watch = (
            "The agent waits up to 5 minutes until the volume has its new size and its node measured that it has room again. If that "
            "takes longer, the fix shows as not confirmed, and the incident closes by itself when it has."
        )
        on_failure = "If the storage refuses the new size, the volume stays as it is, the fix is reported as failed and the incident stays open."
    else:
        on_failure = "Unknown action: the agent changes nothing and reports the fix as failed."

    if action in ("restart", "coredns_reload"):
        reversible = "nothing_to_undo"
        undo = "Nothing to undo: the new pods run the same version and settings as the ones they replace."
    elif action in ("scale_memory", "lower_requests", "rollback"):
        reversible = "yes"
        if action == "scale_memory":
            old = f" ({preview['memory_limit_now']})" if preview.get("memory_limit_now") else ""
            undo = f"Put the old memory limit{old} back by rolling {target} back to the revision before the fix."
            caveats.append("With the old limit, the out-of-memory kills come back.")
        elif action == "lower_requests":
            undo = f"Put the old request back by rolling {target} back to the revision before the fix."
            if costs:
                measured = time_text(costs.get("measured_seconds"))
                caveats.append(f"It was measured for {measured}. What the app does less often, such as once a week, isn't in the number.")
                caveats.append("The bill only gets lower once the cluster needs fewer or smaller nodes.")
                caveats.append("A new pod often starts before an old one stops. If no node has room for it, the change is undone.")
            else:
                caveats.append("With the old request, no node can run it.")
            caveats.append("If the app needs more than it ever used while it was measured, it can run slower or be moved off a full node.")
            caveats.append("If a Helm chart or a Git repository sets the request, lower it there too.")
        else:
            now_running = f" (revision {revision})" if revision else ""
            undo = f"Go back to the version running now{now_running} by rolling {target} back to it."
            caveats.append("That is the version that was failing.")
        if ref and valid_ns:
            # Before the fix runs, the Deployment's current revision is the one to return to after either change.
            commands.append(_undo_command(ref, namespace, revision))
            if "--to-revision" not in commands[-1]:
                caveats.append("Run it right after the fix: once something else changes the workload, it would undo that instead.")
        else:
            caveats.append("The workload isn't known yet: a dry run names it.")
        if on_delete and _K8S_NAME.fullmatch(pod):
            caveats.append(f"{target} uses OnDelete: the undo reaches a pod only once it's recreated, so delete the fixed pod after it.")
    elif action == "delete":
        reversible = "no"
        undo = (
            f"Can't be undone: pod {pod} is gone for good and its replacement is a new pod. Anything kept only in the "
            "pod (emptyDir volumes, files written in the container) is lost."
        )
    elif action == "clear_finalizers":
        reversible = "no"
        undo = (
            f"Can't be undone: pod {pod} is deleted without the cleanup its finalizers waited for. Check by hand what "
            "they guarded, for example a volume still attached to a node or a resource outside the cluster."
        )
    elif action == "rerun_job":
        reversible = "no"
        undo = "Can't be undone: what the job does twice, such as sending e-mails or changing data, stays done. A run that is still going on can be stopped by deleting its job."
        if act.owner_kind == "CronJob":
            caveats.append("If its schedule starts it while this run goes on, both run at the same time.")
        else:
            caveats.append("The copy has the same settings as the failed job. If those are wrong, it fails the same way.")
    elif action == "grow_volume":
        reversible = "no"
        undo = "Can't be undone: a volume can't be made smaller again. A bigger one usually costs more from now on."
        caveats.append("If a Helm chart or a Git repository sets its size, change it there too.")
        caveats.append("Some storage finishes only after the pod that uses the volume starts again.")
    else:
        reversible = "no"
        undo = "Nothing is known about undoing this action."

    return {
        "reversible": reversible,
        "on_failure": on_failure,
        "watch": watch,
        "undo": undo,
        "undo_commands": commands,
        "caveats": caveats,
    }


def _runbook_rollback_plan(
    act: RemediationActionDB, preview: dict[str, Any], dry_run: Optional[dict[str, Any]]
) -> dict[str, Any]:
    """The rollback plan of a runbook run: it stops at the first failing step, and the steps before it stay done."""
    from app.services.runbooks import parse_steps

    steps = [s for s in parse_steps(act.runbook_steps) if isinstance(s, dict)]
    types = {str(s.get("type")) for s in steps}
    namespace = preview.get("namespace") or act.namespace or "default"
    ref = _workload_ref(preview, dry_run)
    target = ref or str(preview.get("workload") or act.pod_name or "")
    revision = preview.get("revision") if ref == f"deployment/{preview.get('workload')}" else None
    revision = str(revision) if revision is not None else None
    replicas = preview.get("replicas")
    valid_ns = bool(_K8S_NAME.fullmatch(namespace))
    commands: list[str] = []
    caveats: list[str] = []
    undo_parts: list[str] = []

    auto = (
        " A restart or memory-raise step whose new pods aren't ready in time is undone by the agent before it stops."
        if types & {"restart", "scale_memory"}
        else ""
    )
    on_failure = (
        "The runbook stops at the first step that fails, or at a health check that finds failing pods; the steps "
        f"before it stay done and the rest don't run.{auto} The run is then reported as failed and the incident "
        "stays open."
    )
    watch = (
        f"Each change step is verified like a single fix: the agent waits for the new pods to be ready "
        f"({_ROLLOUT_TIMEOUT_TEXT}) and checks for about 15 s that none fails. For {_REGRESSION_WATCH_MINUTES} minutes "
        f"after the run, the same kind of error on {target} marks it as regressed; nothing is undone automatically then."
    )

    if types & {"rollback", "scale_memory"}:
        undo_parts.append(f"Put the pod template back by rolling {target} back to the revision running now.")
        if ref and valid_ns:
            commands.append(_undo_command(ref, namespace, revision))
            if "--to-revision" not in commands[-1]:
                caveats.append(
                    "Without a known revision, the undo goes back one revision only: after several template steps, "
                    "check `kubectl rollout history` for the one to return to."
                )
    if "scale_replicas" in types:
        if isinstance(replicas, int) and not isinstance(replicas, bool) and ref and valid_ns:
            undo_parts.append(f"Scale {target} back to its {replicas} {'copy' if replicas == 1 else 'copies'}.")
            patch = json.dumps({"spec": {"replicas": replicas}}, separators=(",", ":"))
            commands.append(f"kubectl patch {ref} -n {namespace} --type=merge -p '{patch}'")
        else:
            undo_parts.append(f"Scale {target} back to the number of copies it had before the run.")
    if "delete_pod" in types:
        caveats.append(
            "A deleted pod can't be brought back: its replacement is a new pod, and anything kept only in the old one "
            "(emptyDir volumes, files written in the container) is lost."
        )
    if (types & {"rollback", "scale_memory", "scale_replicas"}) and not (ref and valid_ns):
        caveats.append("The workload isn't known yet: a dry run names it.")

    if "delete_pod" in types:
        reversible = "no"
    elif undo_parts:
        reversible = "yes"
    else:
        reversible = "nothing_to_undo"
        undo_parts.append("Nothing to undo: its steps only restart pods, wait or check, so the pods run what they ran before.")
    if "delete_pod" in types and undo_parts:
        undo_parts.insert(0, "Partly:")
    elif "delete_pod" in types:
        undo_parts.append("Can't be undone: it deletes a pod.")
    return {
        "reversible": reversible,
        "on_failure": on_failure,
        "watch": watch,
        "undo": " ".join(undo_parts),
        "undo_commands": commands,
        "caveats": caveats,
    }


def request_dry_run_service(
    db: Session,
    *,
    action_id: str,
    user: UserDB,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    """Asks the agent for a new dry run of a fix waiting for approval in the caller's organization."""
    act = scoped_query(db, RemediationActionDB, user).filter(RemediationActionDB.id == action_id).first()
    if not act:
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
    runs_runbooks = version_at_least(agent_version, MIN_RUNBOOK_VERSION)
    for act in waiting:
        if act.action_type == "runbook" and not runs_runbooks:
            # Signed under the runbook dry-run prefix, which this agent doesn't know: it would only refuse it.
            continue
        if act.rollback_to and not version_at_least(agent_version, MIN_ROLLBACK_TO_VERSION):
            continue
        task = {
            "action_id": act.id,
            "cluster_id": cluster_id,
            "action_type": act.action_type,
            "pod_name": act.pod_name,
            "namespace": act.namespace,
            "target_memory_limit": act.target_memory_limit,
            "requested_at": _iso(act.dry_run_requested_at),
        }
        if act.rollback_to:
            task["rollback_to"] = act.rollback_to
        if act.target_size:
            task["target_size"] = act.target_size
        if act.action_type == "runbook":
            from app.services.runbooks import parse_steps

            task["runbook_steps"] = parse_steps(act.runbook_steps)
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
