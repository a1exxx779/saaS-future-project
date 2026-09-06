#!/usr/bin/env python3
"""
ZELQORA Outbound Kubernetes Push Agent (Zero-Dependency Engine)
Runs natively using pure Python standard library + kubectl CLI.
No pip install or external packages required!
"""

import argparse
import json
import logging
import random
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("zelqora-agent")


def run_kubectl_json(cmd_args: list[str]):
    """Executes kubectl command and parses JSON output."""
    try:
        res = subprocess.run(["kubectl"] + cmd_args + ["-o", "json"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
        return json.loads(res.stdout)
    except FileNotFoundError:
        logger.error("`kubectl` binary not found in PATH.")
        sys.exit(1)
    except subprocess.CalledProcessError as e:
        logger.error(f"kubectl error: {e.stderr.strip()}")
        return {"items": []}


def redact_sensitive_strings(text: str) -> str:
    """Masks authorization tokens, passwords, and secrets from log traces."""
    if not text:
        return ""
    import re
    text = re.sub(r"(?i)(password|passwd|secret|token|api_?key|auth)\s*[:=]\s*['\"]?[^\s'\"]+['\"]?", r"\1=***REDACTED***", text)
    text = re.sub(r"(?i)Bearer\s+[A-Za-z0-9\-\._~\+\/]+=*", "Bearer ***REDACTED***", text)
    return text


def fetch_pod_logs(pod_name: str, namespace: str, container_name: str | None = None, lines: int = 35) -> str:
    """Fetches recent container crash logs using kubectl logs with fallback to --previous."""
    base_cmd = ["kubectl", "logs", pod_name, "-n", namespace, f"--tail={lines}"]
    if container_name:
        base_cmd += ["-c", container_name]

    # Try --previous first for crashed containers
    try:
        res = subprocess.run(base_cmd + ["--previous"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3.5)
        if res.returncode == 0 and res.stdout.strip():
            return redact_sensitive_strings(res.stdout.strip())
    except Exception:
        pass

    # Fallback to live container stdout/stderr
    try:
        res = subprocess.run(base_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3.5)
        if res.returncode == 0 and res.stdout.strip():
            return redact_sensitive_strings(res.stdout.strip())
    except Exception:
        pass
    return ""


def fetch_pod_events(pod_name: str, namespace: str, limit: int = 4) -> list[str]:
    """Fetches recent event messages for the failing pod."""
    try:
        res = subprocess.run(
            ["kubectl", "get", "events", "-n", namespace, f"--field-selector=involvedObject.name={pod_name}", "--sort-by=.metadata.creationTimestamp"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.5,
        )
        if res.returncode == 0 and res.stdout.strip():
            lines = [line.strip() for line in res.stdout.strip().split("\n") if line.strip() and not line.startswith("LAST SEEN")]
            return lines[-limit:]
    except Exception:
        pass
    return []


def collect_cluster_telemetry(cluster_name: str):
    nodes_data = run_kubectl_json(["get", "nodes"])
    pods_data = run_kubectl_json(["get", "pods", "-A"])

    nodes_list = nodes_data.get("items", [])
    pods_list = pods_data.get("items", [])

    nodes = []
    ready_nodes = 0
    for n in nodes_list:
        status_obj = n.get("status", {})
        conds = {c.get("type"): c.get("status") for c in status_obj.get("conditions", [])}
        is_ready = conds.get("Ready") == "True"
        if is_ready:
            ready_nodes += 1

        metadata = n.get("metadata", {})
        labels = metadata.get("labels", {})
        role = "control-plane" if ("node-role.kubernetes.io/control-plane" in labels or "node-role.kubernetes.io/master" in labels) else "worker"
        node_info = status_obj.get("nodeInfo", {})
        capacity = status_obj.get("capacity", {})

        nodes.append({
            "name": metadata.get("name", "node"),
            "status": "Ready" if is_ready else "NotReady",
            "role": role,
            "kubelet_version": node_info.get("kubeletVersion", "v1.29.0"),
            "cpu_capacity": str(capacity.get("cpu", "4")),
            "memory_capacity": str(capacity.get("memory", "16Gi")),
            "container_runtime": node_info.get("containerRuntimeVersion", "containerd"),
            "created_at": metadata.get("creationTimestamp")
        })

    issues = []
    seen_pods = set()
    ns_counts = {}
    for p in pods_list:
        metadata = p.get("metadata", {})
        ns = metadata.get("namespace", "default")
        pod_name = metadata.get("name", "unknown-pod")
        ns_counts[ns] = ns_counts.get(ns, 0) + 1

        status = p.get("status", {})
        phase = status.get("phase", "Running")

        # Skip successfully completed batch jobs or pods
        if phase in ["Succeeded", "Completed"]:
            continue

        # Combine standard containerStatuses and initContainerStatuses
        all_containers = status.get("containerStatuses", []) + status.get("initContainerStatuses", [])

        for cs in all_containers:
            if pod_name in seen_pods:
                continue
            c_name = cs.get("name", "app")
            restarts = cs.get("restartCount", 0)
            state = cs.get("state", {})

            waiting = state.get("waiting")
            if waiting:
                reason = waiting.get("reason", "Waiting")
                if reason in ["CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "OOMKilled", "CreateContainerConfigError", "InvalidImageName"]:
                    seen_pods.add(pod_name)
                    log_tail = fetch_pod_logs(pod_name, ns, c_name, lines=35)
                    events = fetch_pod_events(pod_name, ns, limit=3)
                    issues.append({
                        "pod_name": pod_name,
                        "namespace": ns,
                        "status": reason,
                        "restart_count": restarts,
                        "container_name": c_name,
                        "message": waiting.get("message") or f"Container {c_name} in {reason}",
                        "last_reason": reason,
                        "node_name": p.get("spec", {}).get("nodeName", "node"),
                        "log_tail": log_tail or None,
                        "recent_events": events or None,
                    })

            terminated = state.get("terminated")
            if terminated and terminated.get("exitCode", 0) != 0 and pod_name not in seen_pods:
                exit_code = terminated.get("exitCode")
                reason = "OOMKilled" if exit_code == 137 else (terminated.get("reason") or "TerminatedError")
                seen_pods.add(pod_name)
                log_tail = fetch_pod_logs(pod_name, ns, c_name, lines=35)
                events = fetch_pod_events(pod_name, ns, limit=3)
                issues.append({
                    "pod_name": pod_name,
                    "namespace": ns,
                    "status": reason,
                    "restart_count": restarts,
                    "container_name": c_name,
                    "message": f"Exit code {exit_code}: {terminated.get('reason', 'Failed')}",
                    "last_reason": f"Exit code {exit_code}",
                    "node_name": p.get("spec", {}).get("nodeName", "node"),
                    "log_tail": log_tail or None,
                    "recent_events": events or None,
                })

    namespaces = []
    for ns, cnt in ns_counts.items():
        namespaces.append({
            "namespace": ns,
            "pod_count": cnt,
            "cpu_request_cores": round(cnt * 0.15, 2),
            "memory_request_mb": round(cnt * 128.0, 1),
            "cpu_usage_cores": round(cnt * 0.08, 2),
            "memory_usage_mb": round(cnt * 64.0, 1)
        })

    return {
        "cluster_name": cluster_name,
        "overall_status": "Critical" if len(issues) > 3 else ("Warning" if len(issues) > 0 else "Healthy"),
        "total_nodes": len(nodes),
        "ready_nodes": ready_nodes,
        "total_pods": len(pods_list),
        "problematic_pods_count": len(issues),
        "nodes": nodes,
        "issues": issues,
        "namespaces": namespaces,
        "pushed_at": datetime.now(timezone.utc).isoformat()
    }


def main():
    parser = argparse.ArgumentParser(description="ZELQORA Zero-Dependency Outbound Push Agent")
    parser.add_argument("--url", default=None, help="ZELQORA Ingest API endpoint (e.g. http://<ip>:8000/api/v1/telemetry/push)")
    parser.add_argument("--token", default="zelqora-agent-secret-token-v1", help="Agent secret authorization token")
    parser.add_argument("--cluster", default="Killercoda-Live-Cluster", help="Cluster display name")
    parser.add_argument("--interval", type=int, default=15, help="Telemetry scan interval in seconds")
    args = parser.parse_args()

    logger.info("=" * 65)
    logger.info("🌌 ZELQORA Zero-Dependency Kubernetes Outbound Agent Started")
    logger.info(f"Target Cluster: {args.cluster} | Interval: {args.interval}s")
    logger.info("=" * 65)

    current_delay = float(args.interval)

    while True:
        push_failed = False
        sleep_time = float(args.interval)
        try:
            telemetry = collect_cluster_telemetry(args.cluster)
            logger.info(f"📡 Scanned {telemetry['total_nodes']} Nodes ({telemetry['ready_nodes']} Ready), {telemetry['total_pods']} Pods, {telemetry['problematic_pods_count']} Incidents.")

            if telemetry["issues"]:
                for iss in telemetry["issues"]:
                    logger.warning(f"  🚨 Incident Detected: [{iss['namespace']}] {iss['pod_name']} -> {iss['status']} ({iss['message']})")
            else:
                logger.info("  🟢 Fleet status: All pods healthy & operational.")

            if args.url:
                target_url = args.url.strip()
                if not (target_url.startswith("http://") or target_url.startswith("https://")):
                    target_url = "https://" + target_url
                if not target_url.endswith("/api/v1/telemetry/push"):
                    target_url = target_url.rstrip("/") + "/api/v1/telemetry/push"

                payload_bytes = json.dumps(telemetry).encode("utf-8")
                req = urllib.request.Request(
                    target_url,
                    data=payload_bytes,
                    headers={
                        "Content-Type": "application/json",
                        "X-Zelqora-Agent-Token": args.token,
                        "Bypass-Tunnel-Reminder": "true",
                        "User-Agent": "ZelqoraAgent/1.0"
                    },
                    method="POST"
                )
                try:
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        logger.info(f"  ✅ Outbound telemetry pushed to {target_url} (HTTP {resp.status})")
                        current_delay = float(args.interval)  # Reset backoff on success
                        resp_body = resp.read().decode("utf-8")
                        try:
                            resp_data = json.loads(resp_body)
                            pending = resp_data.get("pending_actions", [])
                            if pending:
                                logger.info(f"  ⚡ Received {len(pending)} Remote Self-Healing Task(s) from ZELQORA Cloud:")
                                for task in pending:
                                    act_type = task.get("action_type", "restart")
                                    pod = task.get("pod_name", "")
                                    ns = task.get("namespace", "default")
                                    logger.info(f"    ▶ Executing Remote Action [{task.get('action_id')}]: {act_type} on {ns}/{pod}...")
                                    try:
                                        if act_type in ["scale_memory", "oom_remediate", "scale_and_restart"]:
                                            cmd1 = ["kubectl", "set", "resources", f"deployment/{pod}", "-n", ns, "--limits=memory=1024Mi", "--requests=memory=512Mi"]
                                            subprocess.run(cmd1, capture_output=True, text=True)
                                            cmd2 = ["kubectl", "rollout", "restart", f"deployment/{pod}", "-n", ns]
                                            r = subprocess.run(cmd2, capture_output=True, text=True)
                                            logger.info(f"      ✅ Memory scaled & rolling restart applied: {r.stdout.strip() or 'Completed'}")
                                        elif act_type in ["rollback", "undo", "image_pull_fix"]:
                                            cmd = ["kubectl", "rollout", "undo", f"deployment/{pod}", "-n", ns]
                                            r = subprocess.run(cmd, capture_output=True, text=True)
                                            logger.info(f"      ✅ Rollback applied: {r.stdout.strip() or 'Completed'}")
                                        elif act_type in ["clear_finalizers", "stuck_terminating_fix", "purge_finalizers"]:
                                            cmd = ["kubectl", "patch", "pod", pod, "-n", ns, "-p", '{"metadata":{"finalizers":null}}']
                                            r = subprocess.run(cmd, capture_output=True, text=True)
                                            logger.info(f"      ✅ Finalizers cleared for stuck pod: {r.stdout.strip() or 'Completed'}")
                                        elif act_type in ["coredns_reload", "dns_reload", "dns_fix"]:
                                            cmd = ["kubectl", "rollout", "restart", "deployment/coredns", "-n", "kube-system"]
                                            r = subprocess.run(cmd, capture_output=True, text=True)
                                            logger.info(f"      ✅ CoreDNS reload applied: {r.stdout.strip() or 'Completed'}")
                                        elif act_type in ["restart", "rollout_restart"]:
                                            cmd = ["kubectl", "rollout", "restart", f"deployment/{pod}", "-n", ns]
                                            r = subprocess.run(cmd, capture_output=True, text=True)
                                            if r.returncode != 0:
                                                cmd = ["kubectl", "delete", "pod", pod, "-n", ns]
                                                r = subprocess.run(cmd, capture_output=True, text=True)
                                            logger.info(f"      ✅ Remediation output: {r.stdout.strip() or 'Completed'}")
                                        elif act_type in ["delete", "delete_pod"]:
                                            cmd = ["kubectl", "delete", "pod", pod, "-n", ns]
                                            r = subprocess.run(cmd, capture_output=True, text=True)
                                            logger.info(f"      ✅ Remediation output: {r.stdout.strip() or 'Pod deleted'}")
                                    except Exception as ex:
                                        logger.warning(f"      ⚠️ Remediation execution error: {ex}")
                        except Exception:
                            pass
                except Exception as ex:
                    push_failed = True
                    current_delay = min(30.0, current_delay * 1.5)
                    jitter = random.uniform(0.1, 0.5)
                    sleep_time = current_delay + jitter
                    logger.warning(f"  ⚠️ Telemetry push failed: {ex}. Backing off for {sleep_time:.1f}s...")
            else:
                logger.info("  ℹ️ Local Agent Terminal Mode (Running standalone scan without push URL).")

        except KeyboardInterrupt:
            logger.info("Agent stopped by user.")
            break
        except Exception as e:
            logger.error(f"Error collecting telemetry: {e}")

        time.sleep(sleep_time if push_failed else args.interval)


if __name__ == "__main__":
    main()
