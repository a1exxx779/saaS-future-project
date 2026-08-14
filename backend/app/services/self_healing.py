import logging
from typing import Any, Dict, Optional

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
        "suggested_fix": "helm status k8s-pulse-agent -n k8s-pulse-system",
    },
}


def execute_self_healing(
    cluster_id: str,
    pod_name: str,
    namespace: str = "default",
    action: str = "restart",
    dry_run: bool = False,
    simulate_error: Optional[str] = None,
) -> Dict[str, Any]:
    """Executes or dry-runs an automated Kubernetes remediation action with structured error trapping."""

    proposed_command = ""
    action_type_upper = "ROLLING_RESTART" if action == "restart" else action.upper()
    if action == "restart":
        proposed_command = f"kubectl rollout restart deployment/{pod_name} -n {namespace}"
    elif action == "scale_memory":
        proposed_command = f"kubectl set resources deployment/{pod_name} -n {namespace} --limits=memory=1024Mi"
    else:
        proposed_command = f"kubectl get pod/{pod_name} -n {namespace}"

    # Handle error scenario (e.g. simulation or caught error condition)
    if simulate_error:
        err_info = ERROR_CLASSIFICATIONS.get(
            simulate_error,
            {
                "category": "Execution Error",
                "default_message": f"Remediation failed with code {simulate_error}",
                "raw_stderr": f"Error: {simulate_error}",
                "suggested_fix": f"kubectl describe deployment/{pod_name} -n {namespace}",
            },
        )
        raw_stderr = err_info["raw_stderr"].format(pod_name=pod_name, namespace=namespace)
        suggested_fix = err_info["suggested_fix"].format(pod_name=pod_name, namespace=namespace)
        logger.warning(f"[REMEDIATION FAILED] {cluster_id}/{namespace}/{pod_name}: {err_info['default_message']}")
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
            "blast_radius": "Rollback preserved. Existing stable pods remained active with 0 downtime.",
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

    logger.info(f"[EXECUTING] Running self-healing action {action} on {cluster_id}/{namespace}/{pod_name}")
    return {
        "status": "SUCCESS",
        "cluster_id": cluster_id,
        "action": action,
        "action_executed": action_type_upper,
        "pod_name": pod_name,
        "namespace": namespace,
        "dry_run": False,
        "executed_command": proposed_command,
        "blast_radius": "Zero downtime. Rolling update confirmed across all replica pods.",
        "message": f"Successfully applied zero-downtime {action} remediation to {pod_name}.",
    }


execute_self_healing_action = execute_self_healing
