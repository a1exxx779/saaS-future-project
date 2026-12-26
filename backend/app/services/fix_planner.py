"""Decides what the self-heal button does for one failing pod, and says so in plain words.

This is the only place that maps an error to a fix. The issues tab, the cluster header, the 3D view, the copilot,
the built-in diagnosis and auto-heal all read its answer, so the button label, the text next to it and the command
the agent runs always agree.

Each plan is one of two kinds:

* `automatic`: a fix the agent can run (`action` is set) that targets the cause of this error.
* not automatic: no fix the agent can run would help (a restart cannot create a missing secret or free node
  capacity), so `action` is None and `fix` says what a person should do instead, with a command to start from.

The inputs are only what the agent or the direct collector reports: status, last reason, message, events, log tail,
and the Deployment's revision and copy counts. When those don't settle it, the plan says what is unknown.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from app.services.restart_impact import assess_restart_impact, find_deployment
from app.services.version_history import has_worked, kept_versions, new_and_never_worked, pod_version, rollback_target
from app.services.workload_owner import owner_of

OOM_KILLED = "oom_killed"
CRASH_AFTER_ROLLOUT = "crash_after_rollout"
CRASH_LOOP = "crash_loop"
PROBE_FAILING = "probe_failing"
IMAGE_NOT_FOUND = "image_not_found"
IMAGE_ACCESS_DENIED = "image_access_denied"
IMAGE_PULL = "image_pull"
CONFIG_MISSING = "config_missing"
UNSCHEDULABLE = "unschedulable"
STUCK_TERMINATING = "stuck_terminating"
NODE_LOST = "node_lost"
CLUSTER_UNREACHABLE = "cluster_unreachable"
AGENT_REQUIRED = "agent_required"
AGENT_DISCONNECTED = "agent_disconnected"
NOT_A_DEPLOYMENT = "not_a_deployment"
UNRECOGNIZED = "unrecognized"

_IMAGE_STATUSES = {"imagepullbackoff", "errimagepull", "invalidimagename", "errimageneverpull"}
_CONFIG_STATUSES = {"createcontainerconfigerror", "createcontainererror"}
_PENDING_STATUSES = {"pending", "unschedulable", "containercreating", "podinitializing"}
_CRASH_STATUSES = {"crashloopbackoff", "error", "terminatederror", "terminatedwitherror", "highrestarts", "runcontainererror"}
_DEPLOYMENT_ACTIONS = {"restart", "rollback", "scale_memory"}
# Controllers whose pods the agent can restart, roll back and resize (kubectl kind for each).
_WORKLOAD_KINDS = {"Deployment": "deployment", "StatefulSet": "statefulset", "DaemonSet": "daemonset"}

_IMAGE_DENIED_HINTS = ("unauthorized", "authentication required", "pull access denied", "access denied", "denied:", "forbidden", "no basic auth")
_IMAGE_MISSING_HINTS = ("not found", "manifest unknown", "does not exist", "invalid reference format", "invalidimagename")
_LOG_ERROR_HINTS = ("Error:", "Exception", "panic:", "FATAL", "Traceback", "failed to connect", "SIGSEGV", "ECONNREFUSED", "fatal error")


def _text(*parts: Any) -> str:
    return " ".join(str(p) for p in parts if p).lower()


def _events(issue: dict) -> list[str]:
    ev = issue.get("recent_events") or []
    return [str(e) for e in ev] if isinstance(ev, list) else [str(ev)]


def _first_log_error(log_tail: Optional[str]) -> Optional[str]:
    if not log_tail:
        return None
    for line in reversed(str(log_tail).strip().splitlines()):
        s = line.strip()
        if any(h in s for h in _LOG_ERROR_HINTS):
            return s[:200]
    return None


def _quoted_name(message: str, kind: str) -> Optional[str]:
    m = re.search(rf'{kind}\s+"([^"]+)"\s+not found', message, re.IGNORECASE)
    return m.group(1) if m else None


def _as_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _rollout_stalled(dep: Optional[dict]) -> bool:
    """True when a newer revision is only partly rolled out: some copies still run the previous version."""
    if not dep:
        return False
    replicas, updated = _as_int(dep.get("replicas")), _as_int(dep.get("updated_replicas"))
    revision = _as_int(dep.get("revision"))
    return bool(replicas and updated is not None and updated < replicas and (revision or 0) > 1)


def _has_previous_revision(dep: Optional[dict], issue: dict) -> Optional[bool]:
    """Whether `kubectl rollout undo` has a revision to go back to; None when nothing was reported."""
    rev = _as_int((dep or {}).get("revision")) or _as_int(issue.get("deployment_revision"))
    return None if rev is None else rev > 1


def _back_to(target: Optional[dict]) -> str:
    """The version a rollback goes to, in words; None: the agent (before 1.16.0) reported no versions."""
    if target is None:
        return "its previous version"
    return f"revision {target['revision']}, " + ("the last version that worked" if target["worked"] else "the version before it")


def _undo_command(target: str, back_to: Optional[dict]) -> str:
    return f"kubectl rollout undo {target}" + (f" --to-revision={back_to['revision']}" if back_to else "")


def _plan(kind: str, problem: str, fix: str, command: str, action: Optional[str] = None, *,
          needs_approval: bool = False, may_not_help: bool = False, rollback_to: Optional[dict] = None) -> dict[str, Any]:
    return {
        "kind": kind,
        "problem": problem,
        "action": action,
        "automatic": action is not None,
        "fix": fix,
        "command": command,
        "needs_approval": needs_approval,
        "may_not_help": may_not_help,
        # The Deployment revision a rollback goes to; None when the agent goes one back by itself.
        "rollback_to": rollback_to["revision"] if rollback_to else None,
    }


def plan_fix(issue: dict, deployments: Iterable[Any] = ()) -> dict[str, Any]:
    """Returns the fix plan for one issue (a PodIssue as a dict) given the cluster's reported deployments."""
    pod = str(issue.get("pod_name") or "")
    ns = str(issue.get("namespace") or "default")
    container = issue.get("container_name") or None
    status_raw = str(issue.get("status") or "")
    status = status_raw.lower()
    reason = str(issue.get("last_reason") or "")
    message = str(issue.get("message") or "")
    events = _events(issue)
    all_text = _text(status_raw, reason, message, *events)

    deployments = [d for d in (deployments or []) if isinstance(d, dict)]
    # Agents from 1.2 report the pod's controller; older ones don't (None), and then the deployment report decides.
    owner_kind = issue.get("owner_kind")
    owner_name = issue.get("owner_name") or ""
    dep = find_deployment(deployments, ns, pod, owner_of(issue)) if pod else None
    dep_name = (dep or {}).get("name") or _infer_name(pod)
    target = f"deployment/{dep_name} -n {ns}"
    if owner_kind in _WORKLOAD_KINDS and owner_name:
        dep_name, target = owner_name, f"{_WORKLOAD_KINDS[owner_kind]}/{owner_name} -n {ns}"
    if owner_kind is None:
        no_workload = bool(deployments) and dep is None
    else:
        no_workload = owner_kind not in _WORKLOAD_KINDS
    describe = f"kubectl describe pod {pod} -n {ns}"
    versions_known = kept_versions(dep) is not None
    back_to = rollback_target(dep) if versions_known else None
    c_label = f"container '{container}'" if container else "the container"

    # Not pod errors: the cluster or the agent itself.
    if status == "agentrequired":
        return _plan(
            AGENT_REQUIRED,
            "This cluster is connected with a kubeconfig, and kubeconfig connections are turned off on this service, "
            "so ZELQORA no longer reads it.",
            "Install the ZELQORA agent in the cluster: on the Agent and token tab, an admin replaces the agent token, then "
            "runs the install commands shown there with it. The cluster switches to the agent when it first reports.",
            "kubectl get pods -n zelqora-system",
        )
    if status in ("unreachable",) or ns == "kube-system" and pod == "k8s-api-server":
        return _plan(
            CLUSTER_UNREACHABLE,
            "ZELQORA can't reach this cluster's API server, so it can't see or change anything in it.",
            "Check the network route to the API server, or install the in-cluster agent, which connects outwards.",
            "kubectl cluster-info",
        )
    if ns == "zelqora-agent" or status in ("heartbeatlost", "offline"):
        return _plan(
            AGENT_DISCONNECTED,
            "The ZELQORA agent in this cluster stopped sending reports.",
            "Check that the agent pod is running and can reach ZELQORA.",
            "kubectl get pods -n zelqora-system",
        )

    # Stuck deleting. Clearing finalizers skips the cleanup they guard (often storage), so it needs a person's OK.
    if status == "terminating" or "finalizer" in all_text:
        return _plan(
            STUCK_TERMINATING,
            f"Pod {pod} is stuck deleting: a finalizer is waiting for a cleanup step that hasn't finished.",
            "Remove the pod's finalizers so Kubernetes can finish deleting it. Check first that the cleanup they "
            "wait for (usually a storage detach) is not still needed.",
            f"kubectl patch pod {pod} -n {ns} -p '{{\"metadata\":{{\"finalizers\":null}}}}'",
            "clear_finalizers",
            needs_approval=True,
        )

    if status == "unknown" or "nodelost" in all_text or "node is not ready" in all_text:
        return _plan(
            NODE_LOST,
            f"Kubernetes lost contact with the node running {pod}, so the pod's real state is unknown.",
            "Check the node. Restarting the app doesn't help while its node is unreachable.",
            f"kubectl get nodes; {describe}",
        )

    # Out of memory: the container used more than its memory limit and was killed. Exit code 137 alone only means
    # "killed": a failed liveness probe ends the same way, and the agent reports both as status OOMKilled.
    probe_failed = any("probe failed" in e.lower() for e in events)
    oom_reported = "oomkill" in _text(reason, message, *events)
    if oom_reported or ((status == "oomkilled" or "137" in reason) and not probe_failed):
        if no_workload:
            return _not_a_deployment(pod, ns, describe, "ran out of memory")
        return _plan(
            OOM_KILLED,
            f"{c_label.capitalize()} used more memory than its limit and was killed (OOMKilled, exit code 137).",
            f"Raise the memory limit of {c_label} by 50%, and by at least 256Mi, then replace the pods one at a time.",
            f"kubectl set resources {target}{f' -c {container}' if container else ''} --limits=memory=<new limit>",
            "scale_memory",
        )

    if status in _IMAGE_STATUSES or "pull" in status and "image" in all_text:
        if any(h in all_text for h in _IMAGE_DENIED_HINTS):
            return _plan(
                IMAGE_ACCESS_DENIED,
                f"Kubernetes isn't allowed to download the image for {c_label}: the registry refused the login.",
                "Add or fix the image pull secret for this registry. Rolling back doesn't help if the old image is in the same registry.",
                f"kubectl get pod {pod} -n {ns} -o jsonpath='{{.spec.imagePullSecrets}}'",
            )
        previous = back_to is not None if versions_known else _has_previous_revision(dep, issue)
        image = issue.get("image") or (dep or {}).get("image")
        image_txt = f" ({image})" if image else ""
        if previous is False:
            return _plan(
                IMAGE_NOT_FOUND,
                f"Kubernetes can't download the image{image_txt} for {c_label}, and there is no earlier version to go back to{' that worked' if versions_known else ''}.",
                "Check that the image name and tag exist in the registry.",
                describe,
            )
        if no_workload:
            return _not_a_deployment(pod, ns, describe, "can't download its image")
        kind = IMAGE_NOT_FOUND if any(h in all_text for h in _IMAGE_MISSING_HINTS) else IMAGE_PULL
        return _plan(
            kind,
            f"Kubernetes can't download the image{image_txt} for {c_label}"
            + (": the tag doesn't exist." if kind == IMAGE_NOT_FOUND else "."),
            f"Roll the deployment back to {_back_to(back_to)}, which used an image that could be downloaded.",
            _undo_command(target, back_to),
            "rollback",
            may_not_help=kind != IMAGE_NOT_FOUND,
            rollback_to=back_to,
        )

    if status in _CONFIG_STATUSES:
        missing_secret = _quoted_name(message, "secret")
        missing_cm = _quoted_name(message, "configmap")
        missing = missing_secret or missing_cm
        if missing:
            what, create = ("secret", "secret generic") if missing_secret else ("config map", "configmap")
            return _plan(
                CONFIG_MISSING,
                f"{c_label.capitalize()} can't start: {what} '{missing}' doesn't exist in namespace {ns}.",
                f"Create the {what} '{missing}' with the values the app expects, or fix its name in the app's settings. The "
                "pod then starts by itself; a restart doesn't help before that.",
                # The name comes from the pod's error message: only a real one goes into a command.
                f"kubectl create {create} {missing} -n {ns} --from-literal=<key>=<value>" if _K8S_NAME.fullmatch(missing) else describe,
            )
        return _plan(
            CONFIG_MISSING,
            f"{c_label.capitalize()} can't start because of its configuration: {message or status_raw}.",
            "Create the missing secret or config map, or fix the reference to it. A restart doesn't help until it exists.",
            describe,
        )

    if status in _PENDING_STATUSES or "failedscheduling" in all_text or "insufficient" in all_text:
        why = next((e for e in events if "insufficient" in e.lower() or "nodes are available" in e.lower()), None) or message
        return _plan(
            UNSCHEDULABLE,
            f"Pod {pod} is waiting for a node to run on" + (f": {why}" if why else "."),
            "Add node capacity, or lower the pod's CPU/memory requests or relax its node rules. A restart only "
            "puts the pod back in the same queue.",
            describe,
        )

    if "liveness probe failed" in all_text or "readiness probe failed" in all_text or "startup probe failed" in all_text:
        probe_event = next((e for e in events if "probe failed" in e.lower()), "")
        return _plan(
            PROBE_FAILING,
            f"{c_label.capitalize()} fails its health check" + (f": {probe_event}" if probe_event else "."),
            "Kubernetes already restarts it after each failed check. Fix the health check settings or the app's "
            "/health endpoint; restarting again doesn't help.",
            describe,
        )

    if status in _CRASH_STATUSES or status.startswith("exit") or "back-off" in all_text or issue.get("restart_count", 0):
        log_err = _first_log_error(issue.get("log_tail"))
        why = f" The last error in its log: `{log_err}`" if log_err else ""
        if no_workload:
            return _not_a_deployment(pod, ns, describe, "keeps crashing")
        if versions_known:
            # A pod of an older version failing during a rollout is no reason to undo the new one.
            new_version_fails = pod_version(dep, pod) == dep.get("version") and (
                new_and_never_worked(dep) or (_rollout_stalled(dep) and not has_worked(dep))
            )
            if new_version_fails and back_to:
                still = f"; {_as_int(dep.get('ready_replicas')) or 0} copies are ready" if _rollout_stalled(dep) else ""
                return _plan(
                    CRASH_AFTER_ROLLOUT,
                    f"The new version of {dep_name} (revision {dep.get('revision')}) keeps crashing since it was rolled out{still}.{why}",
                    f"Roll back to {_back_to(back_to)}.",
                    _undo_command(target, back_to),
                    "rollback",
                    may_not_help=not back_to["worked"],
                    rollback_to=back_to,
                )
        elif _rollout_stalled(dep):
            return _plan(
                CRASH_AFTER_ROLLOUT,
                f"The new version of {dep_name} (revision {dep.get('revision')}) keeps crashing while it rolls out; "
                f"{dep.get('ready_replicas', 0)} copies of the previous version are still running.{why}",
                "Roll back to the previous version, which was running.",
                f"kubectl rollout undo {target}",
                "rollback",
            )
        if issue.get("restart_failed_at"):
            return _plan(
                CRASH_LOOP,
                f"{c_label.capitalize()} keeps crashing on start, also after a restart.{why}",
                "A restart was just tried and didn't help, so ZELQORA doesn't suggest it again. Look for the cause in the "
                "logs: often a setting, a missing file, or a service the app can't reach.",
                f"kubectl logs {pod} -n {ns}{f' -c {container}' if container else ''} --previous",
            )
        return _plan(
            CRASH_LOOP,
            f"{c_label.capitalize()} keeps crashing on start.{why}",
            "Restart the pods. Kubernetes already restarts a crashing container on its own, so this only helps if "
            "the cause was temporary (for example a database that was down). If it keeps crashing, the logs show why.",
            f"kubectl rollout restart {target}",
            "restart",
            may_not_help=True,
        )

    return _plan(
        UNRECOGNIZED,
        f"Pod {pod} reports '{status_raw or 'unknown'}'" + (f": {message}" if message else "."),
        "ZELQORA doesn't recognise this error, so it won't guess a fix. Start from the pod's details and events.",
        describe,
    )


def _not_a_deployment(pod: str, ns: str, describe: str, what: str) -> dict[str, Any]:
    return _plan(
        NOT_A_DEPLOYMENT,
        f"Pod {pod} {what}, but it isn't part of a Deployment, StatefulSet or DaemonSet (it may be a Job's pod or "
        "have no controller).",
        "Self-heal changes the workload that owns a pod, and this pod has none it can change. Fix the pod's spec "
        "where it is defined.",
        f"kubectl get pod {pod} -n {ns} -o jsonpath='{{.metadata.ownerReferences}}'",
    )


_K8S_NAME = re.compile(r"[a-z0-9]([-a-z0-9.]*[a-z0-9])?")
_FAILURE_FAMILIES = {
    "ImagePullBackOff": "image",
    "ErrImagePull": "image",
    "InvalidImageName": "image",
    "CreateContainerConfigError": "config",
    "Pending": "pending",
    "Terminating": "terminating",
}


def failure_family(status: Optional[str]) -> str:
    """The kind of failure an issue status is: image, config, pending, terminating, or crash (anything else)."""
    return _FAILURE_FAMILIES.get(status or "", "crash")


def classify_agent_result(
    action_type: Optional[str],
    status: Optional[str],
    verified: Optional[bool],
    rolled_back: bool,
    executed_command: Optional[str],
) -> tuple[str, Optional[str]]:
    """Final state of a remediation from the agent's report, and a note when the report overstates it.

    COMPLETED means the fix ran and the agent confirmed the workload recovered. A report that ran but couldn't
    confirm it is UNVERIFIED. Agents up to this version replace a failed rollout restart, undo or memory change
    with `kubectl delete pod` and still report success; a deleted pod being gone proves nothing, so that is
    UNVERIFIED too.
    """
    if rolled_back:
        return "FAILED", "The fix was rolled back because the new pods didn't become ready."
    if status == "FAILED":
        return "FAILED", None
    cmd = (executed_command or "").lower()
    # The fallback reports the delete as the only command. Agents from 1.3 also delete a pod, but after the change
    # itself, to apply it to an OnDelete StatefulSet/DaemonSet ("kubectl set resources ... && kubectl delete pod ...").
    if action_type in _DEPLOYMENT_ACTIONS and cmd.startswith("kubectl delete pod") and "&&" not in cmd:
        return "UNVERIFIED", (
            f"The {action_type} could not run, so the agent deleted the pod instead. "
            "That doesn't fix the cause; check the workload."
        )
    if status == "COMPLETED" and verified:
        return "COMPLETED", None
    return "UNVERIFIED", "The fix ran, but the agent couldn't confirm the workload recovered."


def _infer_name(pod: str) -> str:
    from app.agent.push_agent import infer_deployment_name

    return infer_deployment_name(pod) if pod else "workload"


def attach_fix_plan(issue: Any, deployments: list[Any]) -> dict[str, Any]:
    """Sets one issue's `fix_plan`, and `restart_impact` for the action the plan would run. Returns the plan."""
    data = issue.model_dump() if hasattr(issue, "model_dump") else dict(issue)
    plan = plan_fix(data, deployments)
    issue.fix_plan = plan
    issue.action_type = plan["action"]
    # A diagnosis stored before this plan (or written by an LLM) may name another fix: the plan wins.
    issue.suggested_action = plan["fix"]
    issue.kubectl_fix_cmd = plan["command"]
    if not issue.root_cause:
        issue.root_cause = plan["problem"]
    if plan["action"] and issue.namespace != "zelqora-agent":
        issue.restart_impact = assess_restart_impact(
            deployments, issue.namespace, issue.pod_name, plan["action"], owner=owner_of(data)
        )
    else:
        issue.restart_impact = None
    return plan


def attach_fix_plans(overview: Any) -> Any:
    """Sets `fix_plan` and `restart_impact` on every issue of a ClusterOverview."""
    deployments = getattr(overview, "deployments", None) or []
    for issue in getattr(overview, "issues", None) or []:
        attach_fix_plan(issue, deployments)
    return overview
