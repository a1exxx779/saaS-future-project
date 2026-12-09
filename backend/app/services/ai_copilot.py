from typing import Any, Iterable, Optional

from app.services.fix_planner import plan_fix


def diagnose_pod_issue(
    pod_name: str,
    namespace: str,
    status: str,
    last_reason: str | None = None,
    message: str | None = None,
    container_name: str | None = None,
    log_tail: str | None = None,
    recent_events: list[str] | None = None,
    deployments: Optional[Iterable[Any]] = None,
    restart_count: int = 0,
    image: str | None = None,
    deployment_revision: str | None = None,
) -> dict:
    """Built-in diagnosis for a failing pod: the fix planner's answer in the diagnosis format the UI and LLM path share."""
    plan = plan_fix(
        {
            "pod_name": pod_name,
            "namespace": namespace,
            "status": status,
            "last_reason": last_reason,
            "message": message,
            "container_name": container_name,
            "log_tail": log_tail,
            "recent_events": recent_events,
            "restart_count": restart_count,
            "image": image,
            "deployment_revision": deployment_revision,
        },
        deployments or [],
    )
    return {
        "root_cause": plan["problem"],
        "action_type": plan["action"],
        "suggested_action": plan["fix"],
        "kubectl_fix_cmd": plan["command"],
        # Who depends on this workload isn't reported, so no list is better than an invented one.
        "blast_radius": [],
        "fix_plan": plan,
    }
