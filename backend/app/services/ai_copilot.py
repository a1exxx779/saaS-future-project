import re


def diagnose_pod_issue(
    pod_name: str, namespace: str, status: str, last_reason: str | None = None, message: str | None = None, container_name: str | None = None
) -> dict:
    """Analyzes Kubernetes pod failures and generates instant root-cause diagnoses and copy-paste kubectl 1-liner fix commands."""

    # Infer base deployment name from pod name (e.g. payment-processor-7b89f5d69-x92kl -> payment-processor)
    deployment_name = re.sub(r"-[a-z0-9]{8,10}-[a-z0-9]{5}$", "", pod_name)
    if deployment_name == pod_name:
        deployment_name = re.sub(r"-[a-z0-9]{5}$", "", pod_name)

    container_ref = container_name or "main-container"

    if status in ["OOMKilled", "CrashLoopBackOff"] and ("137" in str(last_reason) or "OOM" in str(message) or "OOMKilled" in str(status)):
        return {
            "root_cause": f"Container '{container_ref}' exceeded its allocated RAM limit during execution.",
            "suggested_action": "Increase memory limits in Deployment resource specifications.",
            "kubectl_fix_cmd": f"kubectl set resources deployment/{deployment_name} -n {namespace} --limits=memory=1Gi --requests=memory=512Mi",
            "blast_radius": ["Payment Gateway", "Checkout API", "Billing Sync"],
        }

    elif status in ["ImagePullBackOff", "ErrImagePull"]:
        return {
            "root_cause": f"Kubelet failed to pull image for container '{container_ref}'. Wrong image tag or missing image pull secret.",
            "suggested_action": "Verify container image tag exists in container registry or update image pull secret.",
            "kubectl_fix_cmd": f"kubectl set image deployment/{deployment_name} {container_ref}=nginx:latest -n {namespace}",
            "blast_radius": ["Authentication Worker", "Session Store"],
        }

    elif status in ["Pending"]:
        return {
            "root_cause": "Pod cannot be scheduled on any node due to insufficient CPU/RAM capacity or unmatching node selectors.",
            "suggested_action": "Scale node pool capacity or reduce pod CPU/memory request requirements.",
            "kubectl_fix_cmd": f"kubectl set resources deployment/{deployment_name} -n {namespace} --requests=cpu=100m,memory=256Mi",
            "blast_radius": ["Background Queue Worker"],
        }

    else:
        return {
            "root_cause": f"Pod encountered state '{status}'. Container exited with error code.",
            "suggested_action": f"Inspect container logs for '{container_ref}' to view application stack trace.",
            "kubectl_fix_cmd": f"kubectl logs deployment/{deployment_name} -n {namespace} --tail=50 --previous",
            "blast_radius": ["Internal Microservice"],
        }
