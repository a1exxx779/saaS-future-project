import os
import time
import logging
import httpx
from datetime import datetime, timezone

logging.basicConfig(level=logging.INFO, format="%(asctime)s - [K8s-Pulse-Agent] - %(levelname)s - %(message)s")
logger = logging.getLogger("agent")

SAAS_URL = os.getenv("SAAS_URL", "http://localhost:8000")
CLUSTER_TOKEN = os.getenv("CLUSTER_TOKEN", "agent-token-secret-01")
CLUSTER_NAME = os.getenv("CLUSTER_NAME", "Private VNet AKS Cluster")
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "30"))

def collect_telemetry():
    """Collects telemetry from local K8s API server using in-cluster or kubeconfig config."""
    try:
        from kubernetes import client, config
        try:
            config.load_incluster_config()
            logger.info("Loaded in-cluster ServiceAccount configuration.")
        except Exception:
            config.load_kube_config()
            logger.info("Loaded local kubeconfig fallback.")

        core_v1 = client.CoreV1Api()
        
        nodes_list = core_v1.list_node().items
        pods_list = core_v1.list_pod_for_all_namespaces().items

        nodes = []
        ready_nodes = 0
        for node in nodes_list:
            conds = {c.type: c.status for c in node.status.conditions}
            is_ready = conds.get("Ready") == "True"
            if is_ready:
                ready_nodes += 1
            
            nodes.append({
                "name": node.metadata.name,
                "status": "Ready" if is_ready else "NotReady",
                "role": "worker",
                "kubelet_version": node.status.node_info.kubelet_version,
                "cpu_capacity": str(node.status.capacity.get("cpu", "N/A")),
                "memory_capacity": str(node.status.capacity.get("memory", "N/A")),
                "container_runtime": node.status.node_info.container_runtime_version
            })

        issues = []
        ns_map = {}
        for pod in pods_list:
            ns = pod.metadata.namespace
            ns_map[ns] = ns_map.get(ns, 0) + 1
            
            for cs in (pod.status.container_statuses or []):
                status_reason = None
                msg = None
                
                if cs.state.waiting and cs.state.waiting.reason in ["CrashLoopBackOff", "OOMKilled", "ImagePullBackOff", "ErrImagePull"]:
                    status_reason = cs.state.waiting.reason
                    msg = cs.state.waiting.message
                elif cs.state.terminated and cs.state.terminated.exit_code != 0:
                    status_reason = cs.state.terminated.reason or "TerminatedWithError"
                    msg = f"Exit code {cs.state.terminated.exit_code}"

                if status_reason:
                    issues.append({
                        "pod_name": pod.metadata.name,
                        "namespace": ns,
                        "status": status_reason,
                        "restart_count": cs.restart_count,
                        "container_name": cs.name,
                        "message": msg
                    })

        namespaces = [
            {"namespace": ns, "pod_count": cnt, "cpu_request_cores": round(cnt * 0.1, 2), "memory_request_mb": cnt * 128.0, "cpu_usage_cores": round(cnt * 0.05, 2), "memory_usage_mb": cnt * 80.0}
            for ns, cnt in ns_map.items()
        ]

        overall = "Healthy"
        if ready_nodes < len(nodes) or len(issues) > 2:
            overall = "Critical"
        elif len(issues) > 0:
            overall = "Warning"

        return {
            "cluster_name": CLUSTER_NAME,
            "provider": "Private VNet / Agent",
            "overall_status": overall,
            "total_nodes": len(nodes),
            "ready_nodes": ready_nodes,
            "total_pods": len(pods_list),
            "problematic_pods_count": len(issues),
            "nodes": nodes,
            "issues": issues,
            "namespaces": namespaces,
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        }

    except Exception as e:
        logger.error(f"Error collecting local telemetry: {e}")
        return None

def push_telemetry(payload):
    target_url = f"{SAAS_URL.rstrip('/')}/api/v1/telemetry/push"
    headers = {"X-Cluster-Token": CLUSTER_TOKEN, "Content-Type": "application/json"}
    
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(target_url, json=payload, headers=headers)
            if resp.status_code == 200:
                logger.info(f"Successfully pushed telemetry snapshot for {CLUSTER_NAME}")
            else:
                logger.warning(f"SaaS backend returned HTTP {resp.status_code}: {resp.text}")
    except Exception as e:
        logger.error(f"Failed to push telemetry to SaaS endpoint ({target_url}): {e}")

def main():
    logger.info(f"K8s Pulse Outbound Agent started. SaaS Target: {SAAS_URL}, Poll Interval: {POLL_INTERVAL}s")
    while True:
        telemetry = collect_telemetry()
        if telemetry:
            push_telemetry(telemetry)
        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    main()
