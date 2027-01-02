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

import json
import math
import re
from typing import Any, Callable, Iterable, Optional

from app.services.incidents import CERTIFICATES, ROUTES
from app.services.restart_impact import assess_restart_impact, find_deployment
from app.services.self_healing import compute_scaled_memory_limit, reported_mb
from app.services.version_history import has_worked, kept_versions, new_and_never_worked, pod_version, rollback_change, rollback_target
from app.services.workload_owner import owner_of

OOM_KILLED = "oom_killed"
CRASH_AFTER_ROLLOUT = "crash_after_rollout"
CRASH_LOOP = "crash_loop"
PROBE_FAILING = "probe_failing"
IMAGE_NOT_FOUND = "image_not_found"
IMAGE_ACCESS_DENIED = "image_access_denied"
IMAGE_PULL = "image_pull"
CONFIG_MISSING = "config_missing"
CANNOT_START = "cannot_start"
STUCK_STARTING = "stuck_starting"
UNSCHEDULABLE = "unschedulable"
STUCK_TERMINATING = "stuck_terminating"
JOB_FAILED = "job_failed"
VOLUME_FULL = "volume_full"
SERVICE_WITHOUT_PODS = "service_without_pods"
ROUTE_WITHOUT_SERVICE = "route_without_service"
CERTIFICATE_EXPIRES = "certificate_expires"
NODE_LOST = "node_lost"
CLUSTER_UNREACHABLE = "cluster_unreachable"
AGENT_REQUIRED = "agent_required"
AGENT_DISCONNECTED = "agent_disconnected"
NOT_A_DEPLOYMENT = "not_a_deployment"
UNRECOGNIZED = "unrecognized"

_IMAGE_STATUSES = {"imagepullbackoff", "errimagepull", "invalidimagename", "errimageneverpull"}
_CONFIG_STATUSES = {"createcontainerconfigerror", "createcontainererror"}
_PENDING_STATUSES = {"pending", "unschedulable"}
# The pod has a node, but its containers aren't created: agents from 1.18 name the event that says why.
_STARTING_STATUSES = {"containercreating", "podinitializing", "failedmount", "failedattachvolume", "failedcreatepodsandbox"}
_CRASH_STATUSES = {"crashloopbackoff", "error", "terminatederror", "terminatedwitherror", "highrestarts", "runcontainererror"}
# A container that ended, in the container runtime's words: not out of memory, or it would say OOMKilled.
_ENDED_STATUSES = {"error", "terminatederror", "terminatedwitherror"}
# As in the agent: the container's process could not be started.
_START_ERRORS = ("starterror", "containercannotrun")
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


_PROBE_FAILURE = re.compile(r"(?:liveness|readiness|startup) probe failed.*", re.IGNORECASE | re.DOTALL)
_STOPPED_BY_CHECK = re.compile(r"(?:liveness|startup) probe failed|failed (?:liveness|startup) probe", re.IGNORECASE)
# What Kubernetes calls the end of a killed container, in the texts of a report: "Error (exit code 137)", "Exit code 137: Error".
_KILLED_AS = re.compile(r"\w+ \(exit code 137\)|exit code 137: \w+", re.IGNORECASE)
# Kubernetes' words for a process it couldn't start: a long chain of who failed, with what matters near its end.
_START_FAILURE = re.compile(r"(exec: .*|stat .*|chdir .*|no command specified.*)", re.DOTALL)


def _probe_failure(events: list[str]) -> str:
    """What the last failed health check said, without the columns `kubectl get events` puts before it."""
    found = next((m for e in reversed(events) if (m := _PROBE_FAILURE.search(e))), None)
    return found.group(0).strip().rstrip(".")[:300] if found else ""


def _start_failure(message: str) -> str:
    found = _START_FAILURE.search(message)
    return (found.group(1) if found else message).strip().removesuffix(": unknown").rstrip(".")[:300]


def ran_out_of_memory(status: str, reason: str, message: str, events: Iterable[str] = ()) -> bool:
    """Whether a container was killed for its memory. Exit code 137 alone only means "killed": a failed health check or a stop
    that took too long end the same way. Kubernetes' own word for it decides, also when an agent before 1.25.0 gave the pod
    the status OOMKilled for the exit code. Without any word (only a bare exit code), out of memory is the usual cause."""
    events = list(events)
    if "oomkill" in _text(reason, message, *events):
        return True
    if any("probe failed" in e.lower() or _STOPPED_BY_CHECK.search(e) for e in events):
        return False
    if "137" not in reason:
        return status.lower() == "oomkilled"
    return not (_KILLED_AS.search(f"{reason} {message}") or status.lower() in _ENDED_STATUSES)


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
          needs_approval: bool = False, may_not_help: bool = False, rollback_to: Optional[dict] = None,
          target_size: Optional[str] = None, measuring: bool = False, already_tried: bool = False) -> dict[str, Any]:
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
        "rollback_change": rollback_to.get("change") if rollback_to else None,
        # The size a volume is made bigger to ("15Gi"), what a container asks for from now on ("web:cpu=100m,memory=256Mi"),
        # or a container's new memory limit ("288Mi"; None when the agent doesn't report the one it has).
        "target_size": target_size,
        # No fix yet, but there may be one in a few minutes: the agent is still measuring what the app uses.
        "measuring": measuring,
        # This fix ran and the problem is still there: it helps only after somebody removed the cause.
        "already_tried": already_tried,
    }


def plan_fix(issue: dict, deployments: Iterable[Any] = ()) -> dict[str, Any]:
    """Returns the fix plan for one issue (a PodIssue as a dict) given the cluster's reported deployments."""
    plan = _plan_for(issue, deployments)
    more = []
    down = issue.get("services")  # agent 1.26.0+: the Services that have no ready pod because of this one
    names = [n for n in down if _safe_names(n)] if isinstance(down, list) else []
    if names:
        more.append(
            f"Service {_first(names)} has no ready pod now, so its callers get no answer." if len(names) == 1
            else f"Services {_first(names)} have no ready pod now, so their callers get no answer."
        )
    led = issue.get("addresses")  # agent 1.27.0+: what somebody opens to reach them, or the Service this is about
    addresses = [a for a in led if isinstance(a, str) and _ADDRESS.fullmatch(a)] if isinstance(led, list) else []
    if addresses:
        one = len(addresses) == 1
        does = ("uses it" if one else "use it") if issue.get("status") in CERTIFICATES else "leads there" if one else "lead there"
        more.append(f"The address{'' if one else 'es'} {addresses[0] if one else _first(addresses)} {does}.")
    if isinstance(issue.get("also"), str) and issue["also"].strip():
        more.append(issue["also"].strip()[:1000])
    if more:
        problem = plan["problem"].rstrip()
        plan["problem"] = " ".join([problem if problem.endswith((".", "!", "?")) else f"{problem}.", *more])
    return plan


# A host name (or none) and a path, as agents write them: shop.example.com/cart, /cart (any host name).
_ADDRESS = re.compile(r"[A-Za-z0-9.*-]{0,253}/[!-~]{0,80}(?: \(any (?:other )?host name\))?")


def _first(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _plan_for(issue: dict, deployments: Iterable[Any]) -> dict[str, Any]:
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
    if back_to:
        back_to["change"] = rollback_change(dep, back_to)
    c_label = f"container '{container}'" if container else "the container"
    # Whether this pod runs a new version that never worked, and there is another one to go back to. A pod of an older
    # version failing during a rollout is no reason to undo the new one.
    undo_new = bool(
        versions_known and back_to and pod_version(dep, pod) == dep.get("version")
        and (new_and_never_worked(dep) or (_rollout_stalled(dep) and not has_worked(dep)))
    )

    def _undo(kind: str, what: str, otherwise: str = "", *, needs_approval: bool = False) -> dict[str, Any]:
        return _plan(
            kind,
            f"The new version of {dep_name} (revision {dep.get('revision')}) {what}",
            f"Roll back to {_back_to(back_to)}.{otherwise}",
            _undo_command(target, back_to),
            "rollback",
            needs_approval=needs_approval,
            may_not_help=not back_to["worked"],
            rollback_to=back_to,
        )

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

    # Not pods, but reported like them (agent 1.19.0+): `pod_name` is the job, the CronJob, the storage claim,
    # the Service or the route.
    if status in ("jobfailed", "cronjobfailed"):
        return _job_plan(issue, pod, ns, scheduled=status == "cronjobfailed")
    if status == "volumealmostfull":
        return _volume_plan(issue, pod, ns)
    if status == "servicewithoutpods":  # agent 1.26.0+
        return _service_plan(issue, pod, ns)
    if status_raw in ROUTES:  # agent 1.27.0+
        return _route_plan(issue, pod, ns, status_raw)
    if status_raw in CERTIFICATES:  # agent 1.28.0+
        return _certificate_plan(issue, pod, ns, status_raw)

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

    if status == "notready":  # runs, but gets no traffic; what its check says can contain any of the words below
        said = _probe_failure(events)
        why = f": {said}." if said else "."
        if undo_new:
            # It may only be slow (a long first start): a person decides, also where fixes run by themselves.
            return _undo(PROBE_FAILING, f"runs, but isn't ready, so it gets no traffic{why}", " If it only needs more time to start, wait instead.", needs_approval=True)
        return _plan(
            PROBE_FAILING,
            f"{c_label.capitalize()} runs, but isn't ready{why} Kubernetes sends it no traffic until its check passes.",
            "Look in the app's log for what it waits for, often a database or another service. If the app works, the check "
            "itself is wrong: compare its path and port with the app's. A restart rarely helps.",
            describe,
        )

    if status == "initnotfinished":  # agent 1.25.0+
        said = (message or f"Init container {container or ''} hasn't finished").strip().rstrip(".")
        if undo_new:
            return _undo(STUCK_STARTING, f"can't start: {said[:1].lower()}{said[1:]}.",
                         " If that container does long work, such as moving data, let it finish instead.", needs_approval=True)
        return _plan(
            STUCK_STARTING,
            f"Pod {pod} can't start: {said[:1].lower()}{said[1:]}.",
            "Look in its log for what it waits for, often a database or another service that it can't reach. If it does long "
            "work, such as moving data, let it finish: after a restart it begins again.",
            f"kubectl logs {pod} -n {ns}{f' -c {container}' if container else ''}",
        )

    if status in _STARTING_STATUSES:
        named = _missing_config(message)
        if named:
            return _config_plan(named, pod, ns, c_label, describe, _undo if undo_new else None)
        if "non-existent" in message:  # the secret or config map exists, but not the key a file is made from
            return _bad_config_plan(message, c_label, describe, _undo if undo_new else None)
        return _plan(
            STUCK_STARTING,
            f"Pod {pod} has a node, but can't start there" + (f": {message.rstrip('.')}." if message else "."),
            "Kubernetes keeps trying, so the pod starts by itself once this is solved. Check its volumes (do they exist, "
            "and is one still in use on another node?) and the node's network. A restart doesn't help.",
            describe,
        )

    if status == "unknown" or "nodelost" in all_text or "node is not ready" in all_text:
        return _plan(
            NODE_LOST,
            f"Kubernetes lost contact with the node running {pod}, so the pod's real state is unknown.",
            "Check the node. Restarting the app doesn't help while its node is unreachable.",
            f"kubectl get nodes; {describe}",
        )

    # Out of memory: the container used more than its memory limit and was killed.
    out_of_memory = ran_out_of_memory(status, reason, message, events)
    killed = not out_of_memory and "137" in reason
    if out_of_memory:
        if no_workload:
            return _not_a_deployment(pod, ns, describe, "ran out of memory")
        # Agents from 1.24 report the limit (0: none) and the most a node can give.
        limit = reported_mb(issue.get("memory_limit_mb"))
        set_resources = f"kubectl set resources {target}{f' -c {container}' if container else ''}"
        if limit == 0:
            return _plan(
                OOM_KILLED,
                f"{c_label.capitalize()} was killed (exit code 137). It has no memory limit, so its node most likely ran out of memory.",
                f"Give {c_label} a memory request and a limit, so that Kubernetes runs it on a node with enough room. It has no limit "
                "that ZELQORA could raise.",
                f"{set_resources} --requests=memory=<what it needs> --limits=memory=<the most it may use>",
            )
        problem = f"{c_label.capitalize()} used more memory than its limit and was killed (OOMKilled, exit code 137)."
        new_limit = compute_scaled_memory_limit(limit, issue.get("largest_node_memory_mb"))
        if limit and not new_limit:
            return _plan(
                OOM_KILLED,
                problem,
                f"Its limit is {round(limit)}Mi, as much memory as the largest node can give a pod, so it can't be raised. Find out what "
                "uses the memory, or add a node with more.",
                f"kubectl top pod {pod} -n {ns} --containers",
            )
        return _plan(
            OOM_KILLED,
            problem,
            f"Raise the memory limit of {c_label} {f'from {round(limit)}Mi to {new_limit}' if limit else 'by 50%, and by at least 256Mi'}, "
            "then replace the pods one at a time.",
            f"{set_resources} --limits=memory={new_limit or '<new limit>'}",
            "scale_memory",
            target_size=new_limit,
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

    named = _missing_config(message) if status in _CONFIG_STATUSES else None
    if named:
        return _config_plan(named, pod, ns, c_label, describe, _undo if undo_new else None)
    if status in ("createcontainererror", "runcontainererror") or any(e in _text(reason) for e in _START_ERRORS):
        said = _start_failure(message)
        why = f": {said}." if said else "."
        if undo_new:
            return _undo(CANNOT_START, f"can't be started{why}")
        return _plan(
            CANNOT_START,
            f"{c_label.capitalize()} can't be started{why}",
            "Check the app's start command and arguments, and that the program is in the image. A restart runs the same "
            "command again, so it doesn't help.",
            describe,
        )
    if status in _CONFIG_STATUSES:
        return _bad_config_plan(message or status_raw, c_label, describe, _undo if undo_new else None)

    if status in _PENDING_STATUSES or "failedscheduling" in all_text or "insufficient" in all_text:
        too_high = _requests_plan(issue, dep_name, target, ns, describe, _undo_command(target, back_to) if undo_new else "")
        if too_high:
            return too_high
        claim = _quoted_name(message, "persistentvolumeclaim")
        if claim:
            what = f"can't start: storage claim '{claim}' doesn't exist in namespace {ns}."
            if undo_new:
                return _undo(CONFIG_MISSING, what, f" Or create the storage claim '{claim}': the new version then starts by itself.")
            return _plan(
                CONFIG_MISSING,
                f"Pod {pod} {what}",
                f"Create the storage claim (PersistentVolumeClaim) '{claim}', or fix its name in the app's settings. The pod "
                "then starts by itself; a restart doesn't help before that.",
                f"kubectl get pvc -n {ns}",
            )
        why = next((e for e in events if "insufficient" in e.lower() or "nodes are available" in e.lower()), None) or message
        return _plan(
            UNSCHEDULABLE,
            f"Pod {pod} is waiting for a node to run on" + (f": {why}" if why else "."),
            "Add node capacity, or lower the pod's CPU/memory requests or relax its node rules. A restart only "
            "puts the pod back in the same queue.",
            describe,
        )

    # A failed readiness check never stops a container: next to a crash it only says that the app is down.
    stopped_by_check = bool(_STOPPED_BY_CHECK.search(all_text))
    if stopped_by_check or ("readiness probe failed" in all_text and status not in _CRASH_STATUSES):
        said = _probe_failure(events)
        why = f": {said}." if said else "."
        if undo_new:
            return _undo(PROBE_FAILING, f"fails its health check, so Kubernetes keeps restarting it{why}",
                         " If it only needs more time to start, change the check instead.", needs_approval=True)
        return _plan(
            PROBE_FAILING,
            f"{c_label.capitalize()} fails its health check{why}",
            "Kubernetes already restarts it after each failed check. Fix the health check settings or the app's "
            "/health endpoint; restarting again doesn't help.",
            describe,
        )

    if killed or status in _CRASH_STATUSES or status.startswith("exit") or "back-off" in all_text or issue.get("restart_count", 0):
        log_err = _first_log_error(issue.get("log_tail"))
        why = f" The last error in its log: `{log_err}`" if log_err else ""
        if no_workload:
            return _not_a_deployment(pod, ns, describe, "keeps crashing")
        if undo_new:
            still = f"; {_as_int(dep.get('ready_replicas')) or 0} copies are ready" if _rollout_stalled(dep) else ""
            return _undo(CRASH_AFTER_ROLLOUT, f"keeps crashing since it was rolled out{still}.{why}")
        if not versions_known and _rollout_stalled(dep):
            return _plan(
                CRASH_AFTER_ROLLOUT,
                f"The new version of {dep_name} (revision {dep.get('revision')}) keeps crashing while it rolls out; "
                f"{dep.get('ready_replicas', 0)} copies of the previous version are still running.{why}",
                "Roll back to the previous version, which was running.",
                f"kubectl rollout undo {target}",
                "rollback",
            )
        if killed:
            return _plan(
                CRASH_LOOP,
                f"{c_label.capitalize()} was killed (exit code 137), but Kubernetes doesn't say that it ran out of memory.{why}",
                "ZELQORA doesn't raise the memory limit on a guess. Look in the pod's events and log for what stopped it: often a "
                "health check that failed, or an app that took too long to stop. Kubernetes already starts it again, so a restart "
                "doesn't help.",
                describe,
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


def _missing_config(message: str) -> Optional[tuple[str, str]]:
    """("secret" or "configmap", name) of what a pod needs and its namespace doesn't have."""
    for kind in ("secret", "configmap"):
        name = _quoted_name(message, kind)
        if name:
            return kind, name
    return None


def _config_plan(named: tuple[str, str], pod: str, ns: str, c_label: str, describe: str, undo: Optional[Callable]) -> dict[str, Any]:
    kind, name = named
    what, create = ("secret", "secret generic") if kind == "secret" else ("config map", "configmap")
    if undo:
        return undo(CONFIG_MISSING, f"can't start: {what} '{name}' doesn't exist in namespace {ns}.",
                    f" Or create the {what} '{name}': the new version then starts by itself.")
    return _plan(
        CONFIG_MISSING,
        f"{c_label.capitalize()} can't start: {what} '{name}' doesn't exist in namespace {ns}.",
        f"Create the {what} '{name}' with the values the app expects, or fix its name in the app's settings. The "
        "pod then starts by itself; a restart doesn't help before that.",
        # The name comes from the pod's error message: only a real one goes into a command.
        f"kubectl create {create} {name} -n {ns} --from-literal=<key>=<value>" if _K8S_NAME.fullmatch(name) else describe,
    )


def _bad_config_plan(message: str, c_label: str, describe: str, undo: Optional[Callable]) -> dict[str, Any]:
    what = f"can't start because of its configuration: {message.rstrip('.')}."
    if undo:
        return undo(CONFIG_MISSING, what)
    return _plan(
        CONFIG_MISSING,
        f"{c_label.capitalize()} {what}",
        "Create the missing secret or config map, or fix the reference to it. A restart doesn't help until it exists.",
        describe,
    )


def _facts(issue: dict, name: str) -> dict:
    """What the agent says about the job, the volume, the Service or the route. The report isn't checked beyond its form, so neither is this."""
    facts = issue.get(name)
    return facts if isinstance(facts, dict) else {}


def _safe_names(*names: Any) -> bool:
    """Whether these can go into a command somebody will copy: only real Kubernetes names."""
    return all(isinstance(n, str) and _K8S_NAME.fullmatch(n) for n in names)


def _job_plan(issue: dict, name: str, ns: str, *, scheduled: bool) -> dict[str, Any]:
    facts = _facts(issue, "job")
    run = facts.get("name") or (None if scheduled else name)
    cause = "Look in its log for the cause."
    last_reason = _text(issue.get("last_reason"))
    out_of_memory = "oomkilled" in last_reason
    if out_of_memory:
        cause = "It ran out of memory: raise the memory limit in its definition."
    message = str(issue.get("message") or "").strip()
    problem = f"{'Scheduled job' if scheduled else 'Job'} {name} failed. {message}".strip()
    # Whether it can be run again, as agents from 1.20.0 say. A copy of a job has the same memory limit and start command,
    # so it would fail the same way; a CronJob's new run uses its definition as it is now.
    rerun = facts.get("rerun")
    if rerun == "ok" and _safe_names(name, ns) and (scheduled or not (out_of_memory or any(e in last_reason for e in _START_ERRORS))):
        return _rerun_plan(problem, name, ns, scheduled=scheduled, out_of_memory=out_of_memory, tried=_is_rerun(run, name))
    if rerun == "running":
        fix = "It is running again now. This closes by itself when that run works."
    elif rerun == "argo_hook":
        fix = f"{cause} It belongs to an Argo CD sync: once the cause is fixed, sync the app again."
    elif rerun == "controlled":
        fix = f"{cause} Another program in the cluster (an operator or a workflow) manages it: once the cause is fixed, run it again there."
    elif rerun == "suspended":
        fix = f"{cause} Its CronJob is suspended, so it doesn't run again until somebody resumes it. This closes 7 days after the failure, or when the failed job is deleted."
    elif facts.get("still_trying"):
        fix = f"{cause} Kubernetes tries it again by itself until it reaches the job's limit."
    elif scheduled:
        fix = f"{cause} It runs again at its next scheduled time, and this closes when a run succeeds."
    elif facts.get("helm_hook"):
        fix = f"{cause} It belongs to a Helm release: once the cause is fixed, run the helm upgrade again."
    else:
        fix = (
            f"{cause} Kubernetes doesn't run a failed job again: once the cause is fixed, delete the job and create it again, "
            "if it is safe to run twice."
        )
    command = f"kubectl get {'cronjobs' if scheduled else 'jobs'}"
    if _safe_names(ns):
        command = f"{command} -n {ns}"
        if _safe_names(run):
            command = f"kubectl logs job/{run} -n {ns}" if issue.get("log_tail") else f"kubectl describe job {run} -n {ns}"
    return _plan(JOB_FAILED, problem, fix, command)


def _service_plan(issue: dict, name: str, ns: str) -> dict[str, Any]:
    """What to look at for a Service that leads to no ready pod. There is no fix to run: which side is wrong only its owner knows."""
    facts = _facts(issue, "service")
    reason = facts.get("reason")
    command = f"kubectl describe service {name} -n {ns}" if _safe_names(name, ns) else "kubectl get services -A"
    what = f"Service {name} leads to no ready pod, so its callers get no answer."
    if reason == "labels":
        fix = (
            "Make the labels the same on both sides: those the Service looks for (its selector), and those of the app's pods. If the "
            "app was removed on purpose, delete the Service too."
        )
    elif reason == "not_created":
        fix = "Look at why Kubernetes doesn't create the pods. Often the namespace has used up its quota, or a rule of the cluster refuses them."
        app = str(facts.get("app") or "").split("/")
        if len(app) == 2 and _safe_names(*app, ns):
            command = f"kubectl describe {app[0]} {app[1]} -n {ns}"
    elif reason == "not_ready":
        fix = "Check that the program that has to confirm the pods runs, often the controller of a load balancer. The app itself works: a restart doesn't help."
    elif reason == "port":
        what = f"Service {name} sends its callers to a port that its pods don't have, so they get no answer there."
        fix = "Use the same port name on both sides: as the Service's targetPort, and as the name of the port in the app's containers."
    else:
        fix = "Compare the labels and the port the Service looks for with those of the app's pods."
    if reason in ("labels", "port"):
        fix += " If a Helm chart or a Git repository sets them, change it there."
    message = str(issue.get("message") or "").strip()
    return _plan(SERVICE_WITHOUT_PODS, f"{what} {message}".strip(), fix, command)


def _route_plan(issue: dict, name: str, ns: str, status: str) -> dict[str, Any]:
    """What to look at for an Ingress or a Gateway API route that points to a missing Service or port. No fix to run: whether
    the name is wrong or the Service is missing only its owner knows."""
    kind, resource = status.removesuffix("WithoutService"), ROUTES[status]
    if _facts(issue, "route").get("reason") == "port":
        what = "a port that its Service doesn't have"
        fix = f"In the {kind}, use a port that the Service has: the Service's own port, not the one the app listens on (targetPort)."
    else:
        what = "a Service that doesn't exist"
        fix = f"Correct the Service's name in the {kind}, or create the Service. If the app was removed on purpose, delete the {kind} too."
    fix += " If a Helm chart or a Git repository sets it, change it there."
    command = f"kubectl describe {resource} {name} -n {ns}" if _safe_names(name, ns) else f"kubectl get {resource} -A"
    message = str(issue.get("message") or "").strip()
    return _plan(
        ROUTE_WITHOUT_SERVICE, f"{kind} {name} sends requests to {what}, so they get an error instead of an answer. {message}".strip(), fix, command,
    )


_CERTIFICATE_SAYS = {
    "expired": "has expired, so browsers and other programs refuse it",
    "expires": "expires soon. From then on browsers and other programs refuse it",
    "not_renewed": "wasn't renewed in time. Once it expires, browsers and other programs refuse it",
    "not_issued": "wasn't issued, so nothing can use it yet",
    "not_ready": "isn't ready to be used",
    "not_used": "was renewed, but the old one is still in use",
}


def _certificate_plan(issue: dict, name: str, ns: str, status: str) -> dict[str, Any]:
    """What to look at for a certificate that expires: cert-manager's own, or the one that an Ingress or Gateway shows. No fix to
    run: what stops a renewal is outside the cluster, or in settings that only their owner knows."""
    kind, resource, reason = status.removesuffix("NotRenewed").removesuffix("CertificateExpires"), CERTIFICATES[status], _facts(issue, "certificate").get("reason")
    says = _CERTIFICATE_SAYS.get(reason if isinstance(reason, str) else "", "expires soon or has expired")
    if status == "CertificateNotRenewed":
        what = f"Certificate {name} {says}."
        fix = (
            "Look at the events that the command shows: they say what cert-manager tried last. Often its issuer can't be reached, a "
            "DNS name doesn't lead to this cluster, or a limit of the certificate authority is used up. Once that is put right, "
            "cert-manager tries again by itself, at the latest after 32 hours. 'cmctl renew' makes it try at once."
        )
    elif reason == "not_used":
        what = f"The certificate of {kind} {name} {says}."
        fix = (
            f"Look in the log of the program that answers for the {kind} (its controller): it should load the new certificate from the "
            "Secret by itself. Restarting that program makes it read the Secret again."
        )
    else:
        what = f"The certificate of {kind} {name} {says}."
        fix = (
            "Get a new certificate and put it in the Secret. If a program does that for you, look there for why it didn't. ZELQORA "
            "sees the new one within a few minutes."
        )
    command = f"kubectl describe {resource} {name} -n {ns}" if _safe_names(name, ns) else f"kubectl get {resource} -A"
    message = str(issue.get("message") or "").strip()
    return _plan(CERTIFICATE_EXPIRES, f"{what} {message}".strip(), fix, command)


_RERUN = re.compile(r"-rerun-[0-9a-f]{8}$")


def _is_rerun(run: Any, name: str) -> bool:
    """Whether the job's last failed run is one that a fix started: the agent names those after the job (`rerun_name`)."""
    if not isinstance(run, str) or run == name or not _RERUN.search(run):
        return False
    return _RERUN.sub("", run) == _RERUN.sub("", name)[:40].rstrip("-.")


def _rerun_plan(problem: str, name: str, ns: str, *, scheduled: bool, out_of_memory: bool, tried: bool) -> dict[str, Any]:
    if scheduled:
        first = "Raise the memory limit in its definition first: it ran out of memory." if out_of_memory else "Fix the cause first: its log shows it."
        if tried:
            fix = f"It was run again and failed too. {first} Then run it once more, or wait for its next scheduled time. All of it runs from the start, so it must be safe to run twice."
        else:
            fix = f"Run it once now, without waiting for its next scheduled time. {first} All of it runs from the start, so it must be safe to run twice."
        command = f"kubectl create job <new name> --from=cronjob/{name} -n {ns}"
    elif tried:
        fix = (
            "It was run again and failed too. Remove the cause first: its log shows it. Then run it again, as a copy that starts from "
            "the beginning. If the job itself is wrong, change its definition and create it again instead. It must be safe to run twice."
        )
        command = f"kubectl create -n {ns} -f <a copy of job {name} with a new name>"
    else:
        fix = (
            "Run it again, as a copy that starts from the beginning. That helps when the cause was outside the job, such as a service "
            "that was down: its log shows it. If the job itself is wrong, change its definition and create it again instead. It must "
            "be safe to run twice."
        )
        command = f"kubectl create -n {ns} -f <a copy of job {name} with a new name>"
    return _plan(JOB_FAILED, problem, fix, command, "rerun_job", needs_approval=True, may_not_help=True, already_tried=tried)


def bigger_volume(size: Any) -> Optional[str]:
    """The size to suggest for a volume of `size` ("10Gi"): half as much again, at least 1 GiB more, in whole GiB."""
    from app.agent.push_agent import parse_k8s_memory_mb

    gib = parse_k8s_memory_mb(size) / 1024 if isinstance(size, str) else 0
    return f"{math.ceil(max(gib * 1.5, gib + 1))}Gi" if 0 < gib < 1024 * 1024 else None


def grow_command(name: str, ns: str, size: str) -> str:
    patch = json.dumps({"spec": {"resources": {"requests": {"storage": size}}}}, separators=(",", ":"))
    return f"kubectl patch pvc {name} -n {ns} -p '{patch}'"


def _volume_plan(issue: dict, name: str, ns: str) -> dict[str, Any]:
    facts = _facts(issue, "volume")
    storage_class = facts.get("storage_class")
    of_class = f"storage class '{storage_class}'" if _safe_names(storage_class) else "its storage class"
    size, bigger = facts.get("size"), bigger_volume(facts.get("size"))
    action = None
    command = f"kubectl describe pvc {name} -n {ns}" if _safe_names(name, ns) else "kubectl get pvc -A"
    if facts.get("shared") is True:
        fix = (
            "Free space on the disk behind it, or move the data to a volume of its own. Making the claim bigger doesn't add space, "
            "because the disk is shared."
        )
    elif facts.get("growing_to"):
        fix = (
            f"It is being made bigger already, from {size} to {facts['growing_to']}. Some storage finishes that only when the pod that "
            "uses it starts again; the command shows what it waits for."
        )
    elif facts.get("expandable") is True and bigger:
        # Agents from 1.20.0 can do it.
        action = "grow_volume" if facts.get("can_grow") is True and _safe_names(name, ns) else None
        by = f"from {size} to {bigger}" if action else f"for example from {size} to {bigger}"
        fix = (
            f"Make it bigger, {by} ({of_class} allows it), or free space in it. A volume can't be made smaller again, and a bigger one "
            "usually costs more. If a Helm chart or a Git repository sets its size, change it there too."
        )
        if _safe_names(name, ns):
            command = grow_command(name, ns, bigger)
    elif facts.get("expandable") is False:
        fix = f"Free space in it, or move the data to a bigger volume: {of_class} doesn't allow making volumes bigger."
    else:
        fix = "Free space in it, or make it bigger if its storage class allows that. A volume can't be made smaller again."
    message = str(issue.get("message") or "").strip()
    return _plan(
        VOLUME_FULL, f"Volume {name} is almost full. {message} When it is full, apps that write to it fail.".replace("  ", " "), fix, command,
        action, needs_approval=action is not None, target_size=bigger if action else None,
    )


def reported_amounts(facts: dict, group: str) -> dict[str, float]:
    """The figures of one group in the agent's report on a request that is too high: CPU in cores, memory in MiB."""
    given = facts.get(group) if isinstance(facts.get(group), dict) else {}
    return {r: float(given[r]) for r in ("cpu", "memory") if isinstance(given.get(r), (int, float)) and not isinstance(given[r], bool) and 0 <= given[r] < 1e9}


def amounts_text(amounts: dict[str, float]) -> str:
    out = []
    if "cpu" in amounts:
        cpu = amounts["cpu"]
        out.append(f"{round(cpu, 2):g} {'CPU' if cpu == 1 else 'CPUs'}" if cpu >= 1 else f"{round(cpu * 1000)}m CPU")
    if "memory" in amounts:
        mib = amounts["memory"]
        out.append(f"{round(mib / 1024, 1):g} GiB of memory" if mib >= 1024 else f"{round(mib)} MiB of memory")
    return " and ".join(out)


def time_text(seconds: Any) -> str:
    minutes = max(1, int(seconds // 60)) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else 1
    count, unit = (minutes, "minute") if minutes < 120 else (minutes // 60, "hour")
    return f"{count} {unit}s" if count > 1 else unit


# Why ZELQORA proposes no lower request (the agent's `why`), for a person who then lowers it by hand.
_NO_NUMBER = {
    "unmeasured": "ZELQORA proposes no number, because it hasn't measured a working copy of this app yet.",
    "no_metrics": "ZELQORA proposes no number, because nothing in this cluster measures what apps use. With metrics-server installed, it can.",
    "several": "Several containers of the pod ask for that together, or one that only runs at the start does, so ZELQORA can't tell which one to lower.",
    "kind": "ZELQORA proposes lower requests only for Deployments and StatefulSets.",
    "scaling_up": "But the cluster's autoscaler is adding a node for this pod: wait for that node first.",
    "autoscaler": "The Vertical Pod Autoscaler sets the requests of this app, so give it a highest value (maxAllowed).",
}


def too_high_request(issue: dict) -> str:
    """What a waiting pod asks for and the most a node gives, when that is why it waits (agent 1.21.0+). Empty otherwise."""
    facts = _facts(issue, "requests")
    asked, largest = reported_amounts(facts, "asked"), reported_amounts(facts, "largest_node")
    if not asked or asked.keys() != largest.keys():
        return ""
    nodes = "nodes it may run on have" if len(asked) > 1 else "node it may run on has"
    return f"asks for {amounts_text(asked)}, but the largest {nodes} {amounts_text(largest)}"


def _requests_plan(issue: dict, app: str, target: str, ns: str, describe: str, undo: str) -> Optional[dict[str, Any]]:
    """The plan for a pod that asks for more than any node has (agent 1.21.0+), or None when that isn't what it waits for."""
    too_high = too_high_request(issue)
    if not too_high:
        return None
    facts = _facts(issue, "requests")
    asked = reported_amounts(facts, "asked")
    why, container = facts.get("why"), facts.get("container")
    lower, used = reported_amounts(facts, "lower_to"), reported_amounts(facts, "used")
    problem = f"Pod {issue.get('pod_name')} {too_high}. It can never start like this."
    safe = _safe_names(container, app, ns) and issue.get("owner_kind") in _WORKLOAD_KINDS
    known = safe and lower.keys() == asked.keys() and used.keys() == asked.keys() and all(lower[r] > 0 for r in lower)
    numbers = ",".join(f"{r}={round(v * 1000)}m" if r == "cpu" else f"{r}={round(v)}Mi" for r, v in lower.items())
    set_to = f"kubectl set resources {target} -c {container} --requests="
    measured = f"in the last {time_text(facts.get('measured_seconds'))} it used at most {amounts_text(used)}"
    as_copies = ", as its working copies do" if reported_amounts(facts, "copies_ask") == lower else ""
    in_source = "If a Helm chart or a Git repository sets the request, lower it there too."
    if known and why == "ok":
        return _plan(
            UNSCHEDULABLE,
            problem,
            f"Lower what container '{container}' of {app} asks for to {amounts_text(lower)}{as_copies}: {measured}. Its limits stay as they are. {in_source}",
            set_to + numbers,
            "lower_requests",
            needs_approval=True,
            target_size=f"{container}:{numbers}",
        )
    example = ",".join("cpu=<number>m" if r == "cpu" else "memory=<number>Mi" for r in asked)
    command = set_to + example if safe and why not in ("scaling_up", "autoscaler") else describe
    if known and why == "needed":
        fix = f"Add a larger node: {measured}, so a request low enough for these nodes would be too low for the app."
        command = describe
    elif known and why == "no_room":
        fix = f"Add a node or free some room, and lower the request to {amounts_text(lower)}: {measured}. That would be enough, but no node has that much free now. {in_source}"
        command = set_to + numbers
    elif why == "measuring":
        fix = "ZELQORA is measuring what the app's working copies use, and says in a few minutes how low the request can be. To act now, lower it yourself or add a larger node."
    else:
        fix = f"Lower the request to what the app needs, or add a larger node. {_NO_NUMBER.get(str(why), 'ZELQORA proposes no number.')}"
    if undo:
        fix += f" Or go back to the version before this one: {undo}"
    return _plan(UNSCHEDULABLE, problem, fix, command, measuring=why == "measuring")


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
    "ErrImageNeverPull": "image",
    "CreateContainerConfigError": "config",
    "FailedMount": "config",
    "ContainerCreating": "starting",
    "InitNotFinished": "starting",
    "FailedAttachVolume": "starting",
    "FailedCreatePodSandBox": "starting",
    "NotReady": "not_ready",
    "Pending": "pending",
    "Terminating": "terminating",
    "JobFailed": "job",
    "CronJobFailed": "job",
    "VolumeAlmostFull": "disk",
    "ServiceWithoutPods": "service",
    **dict.fromkeys(ROUTES, "route"),
    **dict.fromkeys(CERTIFICATES, "certificate"),
}


def failure_family(status: Optional[str]) -> str:
    """The kind of failure an issue status is: image, config, starting, not_ready, pending, terminating, job, disk,
    service, route, certificate, or crash (anything else)."""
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
            "The fix could not run, so the agent deleted the pod instead. "
            "That doesn't fix the cause; check the workload."
        )
    if status == "COMPLETED" and verified:
        return "COMPLETED", None
    if action_type in ("rerun_job", "grow_volume"):
        return "UNVERIFIED", "The fix ran, but the agent couldn't confirm that it worked."
    return "UNVERIFIED", "The fix ran, but the agent couldn't confirm the workload recovered."


def _infer_name(pod: str) -> str:
    from app.agent.push_agent import infer_deployment_name

    return infer_deployment_name(pod) if pod else "workload"


def attach_fix_plan(issue: Any, deployments: list[Any]) -> dict[str, Any]:
    """Sets one issue's `fix_plan`, and `restart_impact` for the action the plan would run. Returns the plan."""
    data = issue.model_dump() if hasattr(issue, "model_dump") else dict(issue)
    plan = plan_fix(data, deployments)
    issue.fix_plan = {key: value for key, value in plan.items() if key != "rollback_change"}  # kept with the fix, not shown here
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
