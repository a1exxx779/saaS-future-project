import logging
from typing import Any, Dict, Optional

from app.services.fix_names import fix_name

logger = logging.getLogger("self_healing")

ERROR_CLASSIFICATIONS = {
    "K8S_ERR_FORBIDDEN": {
        "category": "RBAC / Permission Denied",
        "default_message": "ServiceAccount lacks 'patch' permissions on 'deployments.apps'.",
        "raw_stderr": "Error from server (Forbidden): deployments.apps '{pod_name}' is forbidden: User 'system:serviceaccount:{namespace}:zelqora-agent' cannot patch resource 'deployments' in API group 'apps' in the namespace '{namespace}'",
        "suggested_fix": "kubectl create rolebinding zelqora-edit-binding --clusterrole=edit --serviceaccount={namespace}:zelqora-agent -n {namespace}",
    },
    "K8S_ERR_QUOTA_EXCEEDED": {
        "category": "Namespace Quota Limit Exceeded",
        "default_message": "Requested resource scale exceeds namespace ResourceQuota limits.",
        "raw_stderr": "Error from server (Forbidden): exceeded quota: {namespace}-quota, requested: limits.memory=1024Mi, used: limits.memory=512Mi, limited: limits.memory=512Mi",
        "suggested_fix": "kubectl edit resourcequota {namespace}-quota -n {namespace}",
    },
    "K8S_ERR_PROGRESS_TIMEOUT": {
        "category": "Rollout Progress Timeout",
        "default_message": "Deployment rollout exceeded progressDeadlineSeconds (600s) — new pods failed readiness probes.",
        "raw_stderr": "error: deployment '{pod_name}' exceeded its progress deadline: 0 of 1 updated replicas are available (CrashLoopBackOff)",
        "suggested_fix": "kubectl rollout undo deployment/{pod_name} -n {namespace}",
    },
    "K8S_ERR_CLUSTER_UNREACHABLE": {
        "category": "API Server Unreachable",
        "default_message": "Failed to connect to remote cluster API server via outbound HTTPS agent tunnel.",
        "raw_stderr": "Unable to connect to the server: dial tcp 10.0.0.1:6443: connect: connection timed out",
        "suggested_fix": "helm status zelqora-agent -n zelqora-system",
    },
}


def reported_mb(value: Any) -> Optional[float]:
    """An amount of memory in MiB as an agent reported it, or None when it isn't one."""
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1e9 else None


def compute_scaled_memory_limit(current_memory_mb: Any = None, largest_node_mb: Any = None) -> Optional[str]:
    """New memory limit from the current one, as the agent works it out (plan_memory_increase): 50% more, at least 256Mi
    more, and no more than the largest node can give.

    Returns None when the current limit is unknown, or when it can't be raised. Guessing a base would send the agent a
    fixed target that can be lower than the real limit; without a target the agent reads the live limit itself.
    """
    current, most = reported_mb(current_memory_mb), reported_mb(largest_node_mb)
    if not current:
        return None
    new_mb = int(round(max(current * 1.5, current + 256.0)))
    if most and new_mb > most:
        new_mb = int(most)
    return f"{new_mb}Mi" if new_mb > current else None


def execute_self_healing(
    cluster_id: str,
    pod_name: str,
    namespace: str = "default",
    action: str = "restart",
    dry_run: bool = False,
    simulate_error: Optional[str] = None,
    current_memory_mb: Optional[float] = None,
    planned_command: Optional[str] = None,
    target_memory_limit: Optional[str] = None,
) -> Dict[str, Any]:
    """Executes or dry-runs an automated Kubernetes remediation action with structured error trapping."""

    # Infer base deployment name if pod suffix is present (e.g. payment-api-7b89f-x92 -> payment-api)
    deployment_name = pod_name
    if "-" in pod_name:
        parts = pod_name.split("-")
        if len(parts) >= 3 and len(parts[-1]) == 5 and len(parts[-2]) in [9, 10]:
            deployment_name = "-".join(parts[:-2])
        elif len(parts) >= 2 and len(parts[-1]) in [5, 6]:
            deployment_name = "-".join(parts[:-1])

    proposed_command = ""

    if action in ["scale_memory", "oom_remediate", "scale_and_restart"]:
        mem_limit = target_memory_limit or compute_scaled_memory_limit(current_memory_mb)
        action_type_upper = "SCALE_MEMORY & ROLLING_RESTART"
        proposed_command = planned_command or (
            f"kubectl set resources deployment/{deployment_name} -n {namespace} --limits=memory={mem_limit or '<new limit>'}"
        )
        raised = f"to {mem_limit}" if mem_limit else "by 50%, and by at least 256Mi"
        blast_radius = f"Memory limit raised {raised}; pods are replaced one at a time (rolling update)."
    elif action in ["rollback", "undo", "image_pull_fix"]:
        action_type_upper = "ROLLBACK_STABLE_IMAGE"
        proposed_command = f"kubectl rollout undo deployment/{deployment_name} -n {namespace}"
        blast_radius = "Deployment rolled back to its previous revision; pods are replaced one at a time."
    elif action in ["clear_finalizers", "stuck_terminating_fix", "purge_finalizers"]:
        action_type_upper = "CLEAR_STUCK_FINALIZERS"
        proposed_command = f"kubectl patch pod -n {namespace} -- {pod_name} -p '{{\"metadata\":{{\"finalizers\":null}}}}'"
        blast_radius = "Finalizers cleared on one stuck pod so Kubernetes can finish deleting it."
    elif action in ["coredns_reload", "dns_reload", "dns_fix"]:
        action_type_upper = "COREDNS_ROUTING_RELOAD"
        proposed_command = "kubectl rollout restart deployment/coredns -n kube-system"
        blast_radius = "CoreDNS pods restarted one at a time; DNS lookups can briefly slow down."
    elif action in ["delete", "delete_pod"]:
        action_type_upper = "PURGE_CORRUPTED_POD"
        proposed_command = f"kubectl delete pod -n {namespace} -- {pod_name} --grace-period=30"
        blast_radius = "One pod deleted; its controller starts a replacement."
    elif action == "rerun_job":
        action_type_upper = "RERUN_JOB"
        proposed_command = planned_command or f"kubectl get jobs -n {namespace}"
        blast_radius = "The job runs once more, from the start. No running pod is changed."
    elif action == "grow_volume":
        action_type_upper = "GROW_VOLUME"
        proposed_command = planned_command or f"kubectl describe pvc {pod_name} -n {namespace}"
        blast_radius = "One volume is made bigger. It can't be made smaller again."
    elif action == "lower_requests":
        action_type_upper = "LOWER_REQUESTS"
        proposed_command = planned_command or f"kubectl describe pod {pod_name} -n {namespace}"
        blast_radius = "The app asks for less CPU or memory; its pods are replaced one at a time (rolling update)."
    else:
        action_type_upper = "ROLLING_RESTART"
        proposed_command = f"kubectl rollout restart deployment/{deployment_name} -n {namespace}"
        blast_radius = "Pods are replaced one at a time (rolling restart)."

    # Handle error scenario (e.g. simulation or caught error condition)
    if simulate_error:
        err_info = ERROR_CLASSIFICATIONS.get(
            simulate_error,
            {
                "category": "Execution Error",
                "default_message": f"Remediation failed with code {simulate_error}",
                "raw_stderr": f"Error: {simulate_error}",
                "suggested_fix": f"kubectl describe deployment/{deployment_name} -n {namespace}",
            },
        )
        raw_stderr = err_info["raw_stderr"].format(pod_name=deployment_name, namespace=namespace)
        suggested_fix = err_info["suggested_fix"].format(pod_name=deployment_name, namespace=namespace)
        logger.warning(f"[REMEDIATION FAILED] {cluster_id}/{namespace}/{deployment_name}: {err_info['default_message']}")
        return {
            "status": "FAILED",
            "cluster_id": cluster_id,
            "action": action,
            "action_executed": action_type_upper,
            "pod_name": pod_name,
            "namespace": namespace,
            "dry_run": dry_run,
            "error_code": simulate_error,
            "error_category": err_info["category"],
            "error_message": err_info["default_message"],
            "raw_stderr": raw_stderr,
            "blast_radius": "Existing pods were left running.",
            "suggested_fix": suggested_fix,
            "message": f"Remediation blocked ({err_info['category']}): {err_info['default_message']}",
        }

    if dry_run:
        logger.info(f"[DRY-RUN] Proposed remediation diff for {cluster_id}: {proposed_command}")
        return {
            "status": "DRY_RUN_PREVIEW",
            "cluster_id": cluster_id,
            "action": action,
            "action_executed": action_type_upper,
            "pod_name": pod_name,
            "namespace": namespace,
            "dry_run": True,
            "proposed_command": proposed_command,
            "blast_radius": "Preview mode only. 0 pods affected.",
            "message": f"Remediation dry-run preview generated for {pod_name}.",
        }

    logger.info(f"[QUEUED] Planned self-healing action {action} on {cluster_id}/{namespace}/{deployment_name}")
    return {
        "status": "QUEUED",
        "cluster_id": cluster_id,
        "action": action,
        "action_executed": action_type_upper,
        "pod_name": pod_name,
        "namespace": namespace,
        "dry_run": False,
        "executed_command": proposed_command,
        "blast_radius": blast_radius,
        "message": f"{fix_name(action)}, for {pod_name}.",
    }


execute_self_healing_action = execute_self_healing
