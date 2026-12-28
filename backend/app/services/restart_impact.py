"""What a remediation will do to the people using an app, judged from the agent's last deployment report.

Kubernetes replaces pods of a Deployment one at a time (RollingUpdate, the default): with two or more ready copies
the others keep serving, with only one there is a short window where requests can fail, and with the Recreate
strategy every copy stops before new ones start. This module turns the reported copy counts into one of those
outcomes, instead of promising "zero downtime" for every fix.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from app.agent.push_agent import infer_deployment_name
from app.services.incidents import NOT_PODS
from app.services.workload_owner import Owner, owner_of

NO_INTERRUPTION_EXPECTED = "no_interruption_expected"
INTERRUPTION_POSSIBLE = "interruption_possible"
INTERRUPTION_EXPECTED = "interruption_expected"
ALREADY_DOWN = "already_down"
UNKNOWN = "unknown"

# Actions that replace the pods of a Deployment ("delete" replaces one pod); clear_finalizers replaces nothing.
_ROLLING_ACTIONS = frozenset({"restart", "scale_memory", "lower_requests", "rollback", "coredns_reload"})
_POD_REPLACING_ACTIONS = _ROLLING_ACTIONS | {"delete"}


def _as_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def find_deployment(
    deployments: Iterable[Any], namespace: str, target: str, owner: Optional[Owner] = None
) -> Optional[dict]:
    """The reported deployment named `target`, or the one that owns pod `target`, in `namespace`. `owner` is the pod's
    controller when the agent reported it: only a Deployment's pod has a deployment then."""
    by_key = {
        (d.get("namespace") or "default", d.get("name")): d
        for d in deployments or []
        if isinstance(d, dict) and d.get("name")
    }
    if owner is not None:
        return by_key.get((namespace, owner[1])) if owner[0] == "Deployment" else None
    return by_key.get((namespace, target)) or by_key.get((namespace, infer_deployment_name(target)))


def assess_restart_impact(
    deployments: Iterable[Any],
    namespace: str,
    target: str,
    action: str = "restart",
    owner: Optional[Owner] = None,
) -> Optional[dict[str, Any]]:
    """Returns the expected user impact of `action` on `target` (a pod or deployment name), or None if it replaces no pods."""
    if action not in _POD_REPLACING_ACTIONS:
        return None
    if action == "coredns_reload":
        namespace, target, owner = "kube-system", "coredns", None
    namespace = namespace or "default"

    dep = find_deployment(deployments, namespace, target, owner) if target and target not in ("all", "target-workload") else None
    replicas = _as_int(dep.get("replicas")) if dep else None
    ready = _as_int(dep.get("ready_replicas")) if dep else None
    if dep is None or replicas is None or ready is None:
        return {
            "level": UNKNOWN,
            "deployment": (owner[1] if owner and owner[1] else infer_deployment_name(target)) if target else None,
            "namespace": namespace,
            "replicas": None,
            "ready_replicas": None,
            "strategy": None,
            "summary": "No deployment data for this workload yet, so the effect on users can't be checked.",
        }

    strategy = dep.get("strategy") or "RollingUpdate"
    copies = f"{ready} of {replicas} {'copy is' if ready == 1 else 'copies are'} ready"
    if ready == 0:
        level, summary = ALREADY_DOWN, "No copy is ready right now, so the app is already down. The fix can only help."
    elif action in _ROLLING_ACTIONS and strategy == "Recreate":
        level = INTERRUPTION_EXPECTED
        summary = f"{copies}, but this deployment stops every copy before starting new ones, so the app will be briefly unavailable."
    elif ready >= 2:
        level = NO_INTERRUPTION_EXPECTED
        summary = f"{copies}, so the others keep serving while each one is replaced."
    elif action == "delete":
        level = INTERRUPTION_EXPECTED
        summary = "Only 1 copy is ready, and deleting it leaves nothing serving until the replacement starts."
    else:
        level = INTERRUPTION_POSSIBLE
        summary = (
            "Only 1 copy is ready. Kubernetes starts the new copy before stopping the old one, but requests in "
            "progress can fail, and if the new copy doesn't start the app goes down."
        )

    return {
        "level": level,
        "deployment": dep.get("name"),
        "namespace": namespace,
        "replicas": replicas,
        "ready_replicas": ready,
        "strategy": strategy,
        "summary": summary,
    }


def attach_restart_impact(overview: Any) -> Any:
    """Sets `restart_impact` on every issue of a ClusterOverview, from the same overview's deployment report."""
    deployments = getattr(overview, "deployments", None) or []
    for issue in getattr(overview, "issues", None) or []:
        if getattr(issue, "restart_impact", None) is None and issue.namespace != "zelqora-agent" and issue.status not in NOT_PODS:
            issue.restart_impact = assess_restart_impact(
                deployments, issue.namespace, issue.pod_name, "restart", owner=owner_of(issue)
            )
    return overview
