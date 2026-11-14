import re


def diagnose_pod_issue(
    pod_name: str,
    namespace: str,
    status: str,
    last_reason: str | None = None,
    message: str | None = None,
    container_name: str | None = None,
    log_tail: str | None = None,
    recent_events: list[str] | None = None,
) -> dict:
    """Analyzes Kubernetes pod failures and generates instant root-cause diagnoses and copy-paste kubectl 1-liner fix commands."""

    # Infer base deployment name from pod name (e.g. payment-processor-7b89f5d69-x92kl -> payment-processor)
    deployment_name = re.sub(r"-[a-z0-9]{8,10}-[a-z0-9]{5}$", "", pod_name)
    if deployment_name == pod_name:
        deployment_name = re.sub(r"-[a-z0-9]{5}$", "", pod_name)

    container_ref = container_name or "main-container"

    # Analyze log tail for specific exception signatures if present
    extracted_error = None
    if log_tail:
        for line in reversed(log_tail.strip().split("\n")):
            line_s = line.strip()
            if any(err_kw in line_s for err_kw in ["Error:", "Exception:", "panic:", "FATAL:", "Traceback", "failed to connect", "SIGSEGV"]):
                extracted_error = line_s[:160]
                break

    if status in ["OOMKilled", "CrashLoopBackOff"] and ("137" in str(last_reason) or "OOM" in str(message) or "OOMKilled" in str(status)):
        rc = f"Container '{container_ref}' exceeded its allocated RAM limit during execution."
        if extracted_error:
            rc += f" Detected trace: `{extracted_error}`"
        return {
            "root_cause": rc,
            "action_type": "scale_memory",
            "suggested_action": "Increase memory limits in Deployment resource specifications.",
            "kubectl_fix_cmd": f"kubectl set resources deployment/{deployment_name} -n {namespace} --limits=memory=1Gi --requests=memory=512Mi",
            "blast_radius": ["Payment Gateway", "Checkout API", "Billing Sync"],
        }

    elif status in ["ImagePullBackOff", "ErrImagePull", "InvalidImageName"]:
        return {
            "root_cause": f"Kubelet failed to pull image for container '{container_ref}'. Wrong image tag or missing image pull secret.",
            "action_type": "rollback",
            "suggested_action": "Verify container image tag exists in container registry or roll back deployment.",
            "kubectl_fix_cmd": f"kubectl rollout undo deployment/{deployment_name} -n {namespace}",
            "blast_radius": ["Authentication Worker", "Session Store"],
        }

    elif status in ["Terminating", "Unknown"] or (message and "finalizer" in str(message).lower()):
        return {
            "root_cause": f"Pod '{pod_name}' is stuck in Terminating state due to a hung finalizer lock.",
            "action_type": "clear_finalizers",
            "suggested_action": "Clear metadata finalizers so the ReplicaSet can spawn a clean replacement pod.",
            "kubectl_fix_cmd": f"kubectl patch pod {pod_name} -n {namespace} -p '{{\"metadata\":{{\"finalizers\":null}}}}'",
            "blast_radius": ["Stateful Workload Volume Lock"],
        }

    elif status in ["Pending"]:
        return {
            "root_cause": "Pod cannot be scheduled on any node due to insufficient CPU/RAM capacity or unmatching node selectors.",
            "action_type": "restart",
            "suggested_action": "Scale node pool capacity or reduce pod CPU/memory request requirements.",
            "kubectl_fix_cmd": f"kubectl set resources deployment/{deployment_name} -n {namespace} --requests=cpu=100m,memory=256Mi",
            "blast_radius": ["Background Queue Worker"],
        }

    else:
        rc = f"Pod encountered state '{status}'."
        if extracted_error:
            rc += f" Stack trace: `{extracted_error}`."
        else:
            rc += " Container exited with error code."
        return {
            "root_cause": rc,
            "action_type": "restart",
            "suggested_action": f"Inspect container logs for '{container_ref}' and perform a rolling restart.",
            "kubectl_fix_cmd": f"kubectl rollout restart deployment/{deployment_name} -n {namespace}",
            "blast_radius": ["Internal Microservice"],
        }
