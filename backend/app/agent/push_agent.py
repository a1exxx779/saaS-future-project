#!/usr/bin/env python3
"""
ZELQORA Outbound Kubernetes Push Agent (Zero-Dependency Engine)
Runs natively using pure Python standard library + kubectl CLI.
No pip install or external packages required!
"""

import argparse
import hashlib
import hmac
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

AGENT_VERSION = "1.1.0"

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
    except Exception as exc:
        logger.debug("Agent helper command failed: %s", exc)

    # Fallback to live container stdout/stderr
    try:
        res = subprocess.run(base_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3.5)
        if res.returncode == 0 and res.stdout.strip():
            return redact_sensitive_strings(res.stdout.strip())
    except Exception as exc:
        logger.debug("Agent helper command failed: %s", exc)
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
    except Exception as exc:
        logger.debug("Agent helper command failed: %s", exc)
    return []


def parse_k8s_cpu_cores(val) -> float:
    """Parses Kubernetes CPU quantity string (e.g. '250m', '0.5', '2', '100000n') into float cores."""
    if val is None or val == "":
        return 0.0
    try:
        s = str(val).strip()
        if not s:
            return 0.0
        if s.endswith("n"):
            return float(s[:-1]) / 1_000_000_000.0
        if s.endswith("u"):
            return float(s[:-1]) / 1_000_000.0
        if s.endswith("m"):
            return float(s[:-1]) / 1000.0
        return float(s)
    except (ValueError, TypeError):
        return 0.0


def parse_k8s_memory_mb(val) -> float:
    """Parses Kubernetes memory quantity string (e.g. '128Mi', '2Gi', '512Ki', '134217728') into float MiB."""
    if val is None or val == "":
        return 0.0
    try:
        s = str(val).strip()
        if not s:
            return 0.0
        if s.endswith("Ki"):
            return float(s[:-2]) / 1024.0
        if s.endswith("Mi"):
            return float(s[:-2])
        if s.endswith("Gi"):
            return float(s[:-2]) * 1024.0
        if s.endswith("Ti"):
            return float(s[:-2]) * 1024.0 * 1024.0
        if s.endswith("K") or s.endswith("k"):
            return float(s[:-1]) / 1000.0
        if s.endswith("M"):
            return float(s[:-1]) * (1_000_000.0 / (1024.0 * 1024.0))
        if s.endswith("G"):
            return float(s[:-1]) * (1_000_000_000.0 / (1024.0 * 1024.0))
        if s.endswith("T"):
            return float(s[:-1]) * (1_000_000_000_000.0 / (1024.0 * 1024.0))
        return float(s) / (1024.0 * 1024.0)
    except (ValueError, TypeError):
        return 0.0


def fetch_pod_metrics() -> dict[tuple[str, str], tuple[float, float]]:
    """Queries `kubectl top pods -A --no-headers` for live CPU (cores) and Memory (MiB) usage."""
    metrics: dict[tuple[str, str], tuple[float, float]] = {}
    try:
        res = subprocess.run(
            ["kubectl", "top", "pods", "-A", "--no-headers"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.5,
        )
        if res.returncode == 0 and res.stdout.strip():
            for line in res.stdout.strip().splitlines():
                parts = line.split()
                if len(parts) >= 4:
                    ns, pod_name, cpu_str, mem_str = parts[0], parts[1], parts[2], parts[3]
                    metrics[(ns, pod_name)] = (parse_k8s_cpu_cores(cpu_str), parse_k8s_memory_mb(mem_str))
    except Exception as exc:
        logger.debug("Agent helper command failed: %s", exc)
    return metrics


def collect_pvc_claims(pods_list: list | None = None) -> list[dict]:
    """Collects PersistentVolumeClaims and flags Pending, Lost, or unmounted/orphaned PVCs."""
    mounted_claims: set[tuple[str, str]] = set()
    for p in pods_list or []:
        if not isinstance(p, dict):
            continue
        p_ns = p.get("metadata", {}).get("namespace", "default")
        for vol in p.get("spec", {}).get("volumes", []) or []:
            pvc_ref = (vol or {}).get("persistentVolumeClaim") if isinstance(vol, dict) else None
            if isinstance(pvc_ref, dict) and pvc_ref.get("claimName"):
                mounted_claims.add((p_ns, str(pvc_ref["claimName"])))

    pvcs_out: list[dict] = []
    try:
        res = subprocess.run(
            ["kubectl", "get", "pvc", "-A", "-o", "json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.5,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        data = json.loads(res.stdout)
        for item in data.get("items", []) or []:
            meta = item.get("metadata") or {}
            spec = item.get("spec") or {}
            status = item.get("status") or {}
            pvc_name = str(meta.get("name") or "")
            if not pvc_name:
                continue
            pvc_ns = str(meta.get("namespace") or "default")
            phase = str(status.get("phase") or "Unknown")
            cap_str = (
                (status.get("capacity") or {}).get("storage")
                or ((spec.get("resources") or {}).get("requests") or {}).get("storage")
                or "10Gi"
            )
            cap_gb = round(parse_k8s_memory_mb(cap_str) / 1024.0, 2) or 10.0
            is_orphaned = (phase in ("Pending", "Lost", "Available")) or ((pvc_ns, pvc_name) not in mounted_claims)
            pvcs_out.append({
                "name": pvc_name,
                "namespace": pvc_ns,
                "phase": phase,
                "capacity_gb": cap_gb,
                "storage_class": str(spec.get("storageClassName") or "default"),
                "is_orphaned": is_orphaned,
            })
    except Exception as exc:
        logger.debug("PVC collection skipped: %s", exc)
        return []
    return pvcs_out


def _extract_pod_configmap_refs(spec: dict | None) -> list[str]:
    """Extracts sorted unique ConfigMap names mounted or injected into a PodSpec."""
    if not isinstance(spec, dict):
        return []
    refs: set[str] = set()
    for vol in spec.get("volumes") or []:
        if not isinstance(vol, dict):
            continue
        cm = vol.get("configMap")
        if isinstance(cm, dict) and cm.get("name"):
            refs.add(str(cm["name"]))
        proj = vol.get("projected")
        if isinstance(proj, dict):
            for src in proj.get("sources") or []:
                if isinstance(src, dict) and isinstance(src.get("configMap"), dict) and src["configMap"].get("name"):
                    refs.add(str(src["configMap"]["name"]))

    all_ctrs = list(spec.get("containers") or []) + list(spec.get("initContainers") or [])
    for ctr in all_ctrs:
        if not isinstance(ctr, dict):
            continue
        for ef in ctr.get("envFrom") or []:
            if isinstance(ef, dict) and isinstance(ef.get("configMapRef"), dict) and ef["configMapRef"].get("name"):
                refs.add(str(ef["configMapRef"]["name"]))
        for env_item in ctr.get("env") or []:
            if not isinstance(env_item, dict):
                continue
            vf = env_item.get("valueFrom")
            if isinstance(vf, dict) and isinstance(vf.get("configMapKeyRef"), dict) and vf["configMapKeyRef"].get("name"):
                refs.add(str(vf["configMapKeyRef"]["name"]))
    return sorted(refs)


def _compute_pod_template_hash(spec: dict | None, containers: list | None) -> str:
    """Computes an irreversible 12-char SHA-256 digest over PodSpec images, args, env keys/refs, and limits (never exporting plaintext env values)."""
    canonical_ctrs = []
    for c in containers or []:
        if not isinstance(c, dict):
            continue
        env_fingerprints = []
        for e in c.get("env") or []:
            if not isinstance(e, dict):
                continue
            e_name = str(e.get("name") or "")
            val_raw = str(e.get("value") or "")
            vf_raw = json.dumps(e.get("valueFrom") or {}, sort_keys=True)
            val_digest = hashlib.sha256(f"{val_raw}|{vf_raw}".encode("utf-8")).hexdigest()[:8]
            env_fingerprints.append(f"{e_name}:{val_digest}")
        canonical_ctrs.append({
            "name": c.get("name", ""),
            "image": c.get("image", ""),
            "command": c.get("command") or [],
            "args": c.get("args") or [],
            "env": sorted(env_fingerprints),
            "limits": ((c.get("resources") or {}).get("limits") or {}),
        })
    payload = {
        "containers": canonical_ctrs,
        "configmap_refs": _extract_pod_configmap_refs(spec),
        "service_account": (spec or {}).get("serviceAccountName", ""),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def collect_deployment_revisions() -> list[dict]:
    """Collects Deployment rollout revisions and referenced ConfigMaps across all namespaces."""
    deployments_out: list[dict] = []
    try:
        res = subprocess.run(
            ["kubectl", "get", "deployments", "-A", "-o", "json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.5,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        data = json.loads(res.stdout)
        for item in (data.get("items") or [])[:200]:
            if not isinstance(item, dict):
                continue
            meta = item.get("metadata") or {}
            spec = item.get("spec") or {}
            status = item.get("status") or {}
            name = str(meta.get("name") or "").strip()
            if not name:
                continue
            ns = str(meta.get("namespace") or "default")
            annotations = meta.get("annotations") or {}
            revision = str(
                annotations.get("deployment.kubernetes.io/revision")
                or meta.get("generation")
                or "1"
            )
            tmpl_spec = ((spec.get("template") or {}).get("spec") or {})
            ctrs = tmpl_spec.get("containers") or []
            dep_primary_img = (ctrs[0].get("image") or "").strip() if ctrs and isinstance(ctrs[0], dict) else ""
            deployments_out.append({
                "name": name,
                "namespace": ns,
                "revision": revision,
                "generation": int(meta.get("generation") or 1),
                "replicas": int(spec.get("replicas") or 0),
                "updated_replicas": int(status.get("updatedReplicas") or 0),
                "ready_replicas": int(status.get("readyReplicas") or 0),
                "strategy": str((spec.get("strategy") or {}).get("type") or "RollingUpdate"),
                "image": dep_primary_img,
                "configmap_refs": _extract_pod_configmap_refs(tmpl_spec),
                "pod_template_hash": _compute_pod_template_hash(tmpl_spec, ctrs),
            })
    except Exception as exc:
        logger.debug("Deployment revision collection skipped: %s", exc)
        return []
    return deployments_out


def collect_configmap_hashes(referenced_cms: set[tuple[str, str]] | None = None) -> list[dict]:
    """Computes local SHA-256 content hashes for ConfigMaps without transmitting raw ConfigMap data values."""
    cms_out: list[dict] = []
    try:
        res = subprocess.run(
            ["kubectl", "get", "configmaps", "-A", "-o", "json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.5,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        data = json.loads(res.stdout)
        referenced_items: list[dict] = []
        other_items: list[dict] = []
        for item in data.get("items") or []:
            if not isinstance(item, dict):
                continue
            meta = item.get("metadata") or {}
            name = str(meta.get("name") or "").strip()
            ns = str(meta.get("namespace") or "default")
            if not name:
                continue
            is_ref = bool(referenced_cms and (ns, name) in referenced_cms)
            if name == "kube-root-ca.crt" and not is_ref:
                continue
            (referenced_items if is_ref else other_items).append(item)

        for item in (referenced_items + other_items)[:200]:
            meta = item.get("metadata") or {}
            name = str(meta.get("name") or "").strip()
            ns = str(meta.get("namespace") or "default")
            cm_data = item.get("data") if isinstance(item.get("data"), dict) else {}
            bin_data = item.get("binaryData") if isinstance(item.get("binaryData"), dict) else {}
            digest = hashlib.sha256(
                json.dumps({"data": cm_data, "binaryData": bin_data}, sort_keys=True).encode("utf-8")
            ).hexdigest()[:12]
            cms_out.append({
                "name": name,
                "namespace": ns,
                "data_hash": digest,
                "key_count": len(cm_data) + len(bin_data),
                "resource_version": str(meta.get("resourceVersion") or ""),
            })
    except Exception as exc:
        logger.debug("ConfigMap hash collection skipped: %s", exc)
        return []
    return cms_out


def scan_images_with_trivy(workloads: list[dict]) -> list[dict]:
    """Optionally scans unique workload container images when ENABLE_TRIVY_SCAN=true and `trivy` is installed."""
    if os.getenv("ENABLE_TRIVY_SCAN", "false").lower() not in ("1", "true", "yes"):
        return []
    if not shutil.which("trivy"):
        return []

    findings: list[dict] = []
    seen_images: set[str] = set()
    for wl in workloads or []:
        if not isinstance(wl, dict):
            continue
        img = (wl.get("image") or "").strip()
        if not img or img in seen_images:
            continue
        seen_images.add(img)
        if len(seen_images) > 5:
            break
        try:
            res = subprocess.run(
                ["trivy", "image", "--quiet", "--severity", "HIGH,CRITICAL", "--format", "json", img],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode != 0 or not res.stdout.strip():
                continue
            report = json.loads(res.stdout)
            for result in report.get("Results", []) or []:
                for vuln in (result.get("Vulnerabilities") or [])[:3]:
                    sev = str(vuln.get("Severity") or "HIGH").upper()
                    cve_id = vuln.get("VulnerabilityID") or "CVE"
                    findings.append({
                        "pod_name": wl.get("pod_name", "workload"),
                        "namespace": wl.get("namespace", "default"),
                        "severity": sev if sev in ("CRITICAL", "HIGH") else "HIGH",
                        "check_id": "TRIVY_CVE",
                        "category": "Container Image CVE (Trivy)",
                        "title": f"{cve_id} in {img}",
                        "description": vuln.get("Title") or f"Vulnerability {cve_id} detected in container image {img}.",
                        "recommendation": f"Upgrade {vuln.get('PkgName', 'package')} to fixed version {vuln.get('FixedVersion', 'latest')}.",
                    })
        except Exception:
            continue
    return findings


def collect_cluster_telemetry(cluster_name: str):
    nodes_data = run_kubectl_json(["get", "nodes"])
    pods_data = run_kubectl_json(["get", "pods", "-A"])
    pod_metrics = fetch_pod_metrics()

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
    workloads = []
    security_findings = []
    seen_pods = set()
    ns_counts = {}
    ns_cpu_req = {}
    ns_mem_req = {}
    ns_cpu_use = {}
    ns_mem_use = {}
    deployments = collect_deployment_revisions()
    dep_rev_map = {
        (d["namespace"], d["name"]): d["revision"]
        for d in deployments
        if d.get("name") and d.get("revision")
    }
    referenced_cms: set[tuple[str, str]] = {
        (d["namespace"], cm)
        for d in deployments
        for cm in (d.get("configmap_refs") or [])
    }

    for p in pods_list:
        metadata = p.get("metadata", {})
        ns = metadata.get("namespace", "default")
        pod_name = metadata.get("name", "unknown-pod")
        ns_counts[ns] = ns_counts.get(ns, 0) + 1

        spec = p.get("spec", {}) or {}
        containers = spec.get("containers", []) or []
        pod_cpu_req = 0.0
        pod_mem_req = 0.0
        for c in containers:
            res_obj = (c.get("resources") or {}) if isinstance(c, dict) else {}
            reqs = res_obj.get("requests") or {}
            lims = res_obj.get("limits") or {}
            pod_cpu_req += parse_k8s_cpu_cores(reqs.get("cpu") or lims.get("cpu"))
            pod_mem_req += parse_k8s_memory_mb(reqs.get("memory") or lims.get("memory"))

        if pod_cpu_req <= 0.0:
            pod_cpu_req = 0.15
        if pod_mem_req <= 0.0:
            pod_mem_req = 128.0

        status = p.get("status", {})
        phase = status.get("phase", "Running")

        if (ns, pod_name) in pod_metrics:
            pod_cpu_use, pod_mem_use = pod_metrics[(ns, pod_name)]
        elif phase in ["Succeeded", "Completed"]:
            pod_cpu_use, pod_mem_use = 0.0, 0.0
        else:
            pod_cpu_use = round(pod_cpu_req * (0.08 / 0.15), 4)
            pod_mem_use = round(pod_mem_req * 0.5, 2)

        ns_cpu_req[ns] = ns_cpu_req.get(ns, 0.0) + pod_cpu_req
        ns_mem_req[ns] = ns_mem_req.get(ns, 0.0) + pod_mem_req
        ns_cpu_use[ns] = ns_cpu_use.get(ns, 0.0) + pod_cpu_use
        ns_mem_use[ns] = ns_mem_use.get(ns, 0.0) + pod_mem_use

        # Skip successfully completed batch jobs or pods
        if phase in ["Succeeded", "Completed"]:
            continue

        if len(security_findings) < 50:
            security_findings.extend(_extract_pod_security_findings(pod_name, ns, spec, containers))

        # Combine standard containerStatuses and initContainerStatuses
        all_containers = status.get("containerStatuses", []) + status.get("initContainerStatuses", [])
        container_images = {
            c.get("name", "app"): (c.get("image") or "").strip()
            for c in containers
            if isinstance(c, dict)
        }
        primary_image = (containers[0].get("image") or "").strip() if containers and isinstance(containers[0], dict) else ""
        pod_cm_refs = _extract_pod_configmap_refs(spec)
        for cm_n in pod_cm_refs:
            referenced_cms.add((ns, cm_n))
        pod_tmpl_hash = _compute_pod_template_hash(spec, containers)
        pod_dep_rev = dep_rev_map.get((ns, infer_deployment_name(pod_name)))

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
                        "image": container_images.get(c_name, primary_image),
                        "deployment_revision": pod_dep_rev,
                        "configmap_refs": pod_cm_refs,
                        "pod_template_hash": pod_tmpl_hash,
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
                    "image": container_images.get(c_name, primary_image),
                    "deployment_revision": pod_dep_rev,
                    "configmap_refs": pod_cm_refs,
                    "pod_template_hash": pod_tmpl_hash,
                    "message": f"Exit code {exit_code}: {terminated.get('reason', 'Failed')}",
                    "last_reason": f"Exit code {exit_code}",
                    "node_name": p.get("spec", {}).get("nodeName", "node"),
                    "log_tail": log_tail or None,
                    "recent_events": events or None,
                })

        if pod_name not in seen_pods and len(workloads) < 50:
            total_c = max(len(status.get("containerStatuses", [])) or len(containers), 1)
            ready_c = sum(1 for cs in status.get("containerStatuses", []) if cs.get("ready", True))
            if not status.get("containerStatuses"):
                ready_c = total_c if phase == "Running" else 0
            total_restarts = sum(int(cs.get("restartCount", 0)) for cs in all_containers)
            mem_pct = min(99, max(5, int(round((pod_mem_use / max(pod_mem_req, 1.0)) * 100))))
            is_warn = mem_pct >= 85
            workloads.append({
                "namespace": ns,
                "pod_name": pod_name,
                "image": primary_image,
                "deployment_revision": pod_dep_rev,
                "configmap_refs": pod_cm_refs,
                "pod_template_hash": pod_tmpl_hash,
                "ready": f"{ready_c}/{total_c}",
                "status": "Warning" if is_warn else phase,
                "memory_pct": mem_pct,
                "restart_count": total_restarts,
                "age": "live",
                "isWarning": is_warn,
                "warningMsg": f"High OOM Risk (Memory at {mem_pct}% of spec)" if is_warn else None,
            })

    namespaces = []
    for ns, cnt in ns_counts.items():
        namespaces.append({
            "namespace": ns,
            "pod_count": cnt,
            "cpu_request_cores": round(ns_cpu_req.get(ns, cnt * 0.15), 2),
            "memory_request_mb": round(ns_mem_req.get(ns, cnt * 128.0), 1),
            "cpu_usage_cores": round(ns_cpu_use.get(ns, cnt * 0.08), 2),
            "memory_usage_mb": round(ns_mem_use.get(ns, cnt * 64.0), 1)
        })

    pvcs = collect_pvc_claims(pods_list)
    configmaps = collect_configmap_hashes(referenced_cms)
    trivy_findings = scan_images_with_trivy(workloads)
    if trivy_findings:
        security_findings.extend(trivy_findings)

    return {
        "cluster_name": cluster_name,
        "agent_version": AGENT_VERSION,
        "overall_status": "Critical" if len(issues) > 3 else ("Warning" if len(issues) > 0 else "Healthy"),
        "total_nodes": len(nodes),
        "ready_nodes": ready_nodes,
        "total_pods": len(pods_list),
        "problematic_pods_count": len(issues),
        "nodes": nodes[:500],
        "issues": issues[:1000],
        "namespaces": namespaces[:500],
        "workloads": workloads[:2000],
        "deployments": deployments[:500],
        "configmaps": configmaps[:500],
        "pvcs": pvcs[:1000],
        "security_findings": security_findings[:50],
        "pushed_at": datetime.now(timezone.utc).isoformat()
    }


def _extract_pod_security_findings(pod_name: str, ns: str, spec: dict, containers: list) -> list[dict]:
    """Extracts Pod Security Standards (PSS) and CIS Benchmark findings from a live PodSpec."""
    findings = []
    pod_sc = spec.get("securityContext") or {}

    def _add(severity: str, check_id: str, category: str, description: str, recommendation: str, container: str = "pod") -> None:
        findings.append({
            "pod_name": pod_name,
            "namespace": ns,
            "container_name": container,
            "severity": severity,
            "check_id": check_id,
            "category": category,
            "description": description,
            "recommendation": recommendation,
        })

    if spec.get("hostNetwork") is True:
        _add(
            "CRITICAL",
            "PSS-HOST-NET",
            "Host Network Sharing",
            f"Pod '{pod_name}' sets hostNetwork=true, bypassing CNI network isolation.",
            "Disable spec.hostNetwork unless running a CNI/ingress daemon.",
        )
    if spec.get("hostPID") is True:
        _add(
            "CRITICAL",
            "PSS-HOST-PID",
            "Host PID Sharing",
            f"Pod '{pod_name}' sets hostPID=true, exposing host processes to containers.",
            "Set spec.hostPID: false to enforce PID namespace isolation.",
        )

    for c in containers:
        if not isinstance(c, dict):
            continue
        c_name = c.get("name", "app")
        c_sc = c.get("securityContext") or {}
        if c_sc.get("privileged") is True:
            _add(
                "CRITICAL",
                "CIS-5.2.1",
                "Privileged Container",
                f"Container '{c_name}' in '{pod_name}' runs in privileged mode with full host kernel capabilities.",
                "Set securityContext.privileged: false and drop unnecessary capabilities.",
                container=c_name,
            )

        run_as_user = c_sc.get("runAsUser", pod_sc.get("runAsUser"))
        run_as_non_root = c_sc.get("runAsNonRoot", pod_sc.get("runAsNonRoot"))
        if run_as_user == 0 or run_as_non_root is False:
            _add(
                "HIGH",
                "CIS-5.2.6",
                "Root User Execution",
                f"Container '{c_name}' in '{pod_name}' allows UID 0 (root) execution.",
                "Enforce securityContext.runAsNonRoot: true and a non-zero runAsUser UID.",
                container=c_name,
            )

        res_obj = c.get("resources") or {}
        lims = res_obj.get("limits") or {}
        if not lims.get("cpu") or not lims.get("memory"):
            _add(
                "MEDIUM",
                "CIS-5.1",
                "Missing Resource Limits",
                f"Container '{c_name}' in '{pod_name}' lacks strict CPU or memory limits.",
                "Define explicit resources.limits.cpu and resources.limits.memory to prevent noisy-neighbor DoS.",
                container=c_name,
            )

        image = (c.get("image") or "").strip()
        if image and "@sha256:" not in image:
            tag_part = image.split("/")[-1]
            if ":" not in tag_part or tag_part.endswith(":latest"):
                _add(
                    "MEDIUM",
                    "PSS-IMG-TAG",
                    "Mutable Image Tag",
                    f"Container '{c_name}' in '{pod_name}' uses mutable image '{image}' (:latest or untagged).",
                    "Pin container images to immutable release tags or SHA256 digests.",
                    container=c_name,
                )

    return findings


def infer_deployment_name(pod_name: str) -> str:
    """Strips ReplicaSet and Pod hash suffixes (e.g. payment-api-7b89f5d69-x92kl -> payment-api)."""
    if "-" in pod_name:
        parts = pod_name.split("-")
        if len(parts) >= 3 and len(parts[-1]) == 5 and len(parts[-2]) in [8, 9, 10]:
            return "-".join(parts[:-2])
        if len(parts) >= 2 and (len(parts[-1]) in [5, 6] or parts[-1].isdigit()):
            return "-".join(parts[:-1])
    return pod_name


def validate_k8s_name(name: str | None, field_name: str = "resource_name") -> str:
    """Validates that a Kubernetes resource name conforms to RFC 1123 and blocks flag/argument injection."""
    if not name or not isinstance(name, str):
        raise ValueError(f"{field_name} must be a non-empty string.")
    clean = name.strip()
    if clean.startswith("-"):
        raise ValueError(f"Security Guard: {field_name} '{clean}' cannot begin with a dash or flag argument.")
    if len(clean) > 253:
        raise ValueError(f"{field_name} cannot exceed 253 characters.")
    import re
    if not re.match(r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$", clean):
        raise ValueError(f"Security Guard: {field_name} '{clean}' contains invalid characters.")
    return clean


def compute_scaled_memory_for_deployment(dep: str, ns: str, target_memory_limit: str | None = None) -> tuple[str, str]:
    """Computes dynamic memory limit = max(current*1.5, current+256Mi) from live deployment spec or server hint."""
    if target_memory_limit and str(target_memory_limit).endswith("Mi"):
        try:
            lim_mb = max(256, int(float(str(target_memory_limit)[:-2])))
            req_mb = max(128, int(round(lim_mb * 0.5)))
            return f"{lim_mb}Mi", f"{req_mb}Mi"
        except Exception as exc:
            logger.debug("Failed to parse target_memory_limit: %s", exc)

    current_mb = 256.0
    try:
        res = subprocess.run(
            ["kubectl", "get", "deployment", dep, "-n", ns, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip():
            dep_obj = json.loads(res.stdout)
            containers = dep_obj.get("spec", {}).get("template", {}).get("spec", {}).get("containers", []) or []
            if containers:
                resources = containers[0].get("resources", {}) or {}
                mem_raw = (resources.get("limits") or {}).get("memory") or (resources.get("requests") or {}).get("memory")
                parsed = parse_k8s_memory_mb(mem_raw)
                if parsed > 0:
                    current_mb = parsed
    except Exception as exc:
        logger.debug("Agent helper command failed: %s", exc)

    new_lim_mb = int(round(max(current_mb * 1.5, current_mb + 256.0)))
    new_req_mb = max(128, int(round(new_lim_mb * 0.5)))
    return f"{new_lim_mb}Mi", f"{new_req_mb}Mi"


def compute_action_signature(task: dict, token_hash: str) -> str:
    """Computes HMAC-SHA256 signature over canonical remediation action fields using the cluster token SHA-256 hash."""
    msg = (
        f"{task.get('action_id') or ''}:"
        f"{task.get('action_type') or 'restart'}:"
        f"{task.get('namespace') or 'default'}:"
        f"{task.get('pod_name') or ''}:"
        f"{task.get('target_memory_limit') or ''}"
    )
    return hmac.new(token_hash.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_action_signature(task: dict, token: str) -> bool:
    """Verifies the HMAC-SHA256 signature on a dispatched remediation action."""
    sig = str(task.get("signature") or "").strip()
    if not sig or not token or not token.strip():
        return False
    token_hash = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
    expected = compute_action_signature(task, token_hash)
    return hmac.compare_digest(sig, expected)


def _post_remediation_ack(target_push_url: str | None, ack_payload: dict, token: str) -> None:
    if not target_push_url:
        return
    try:
        ack_url = target_push_url.replace("/api/v1/telemetry/push", "/api/v1/telemetry/remediation-ack")
        req = urllib.request.Request(
            ack_url,
            data=json.dumps(ack_payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Zelqora-Agent-Token": token,
                "User-Agent": "ZelqoraAgent/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=6):
            pass
    except Exception as exc:
        logger.debug("Agent helper command failed: %s", exc)


def execute_and_verify_remediation(
    task: dict,
    cluster_name: str,
    target_push_url: str | None = None,
    token: str = "",
    cluster_id: str | None = None,
) -> dict:
    """Executes a remote self-healing kubectl task, verifies pod state, and sends remediation-ack callback."""
    act_id = task.get("action_id")
    act_type = task.get("action_type", "restart")
    pod = task.get("pod_name", "")
    ns = task.get("namespace", "default")
    resolved_cluster_id = (str(cluster_id or task.get("cluster_id") or "")).strip() or None

    if (token and token.strip()) or ("signature" in task):
        if not verify_action_signature(task, token):
            logger.error(f"[SECURITY] Remediation action '{act_id}' rejected: Invalid or missing HMAC signature.")
            ack_payload = {
                "action_id": act_id,
                "cluster_id": resolved_cluster_id,
                "cluster_name": cluster_name,
                "pod_name": str(pod),
                "namespace": str(ns),
                "action_type": act_type,
                "status": "FAILED",
                "verified": False,
                "stderr": "Security Guard: Invalid or missing HMAC action signature.",
            }
            _post_remediation_ack(target_push_url, ack_payload, token)
            return ack_payload

    # Strict parameter sanitization and flag injection defense
    try:
        pod = validate_k8s_name(pod, "pod_name")
        ns = validate_k8s_name(ns, "namespace")
    except ValueError as ve:
        logger.error(f"[SECURITY] Remediation target blocked by RFC 1123 validator: {ve}")
        ack_payload = {
            "action_id": act_id,
            "cluster_id": resolved_cluster_id,
            "cluster_name": cluster_name,
            "pod_name": str(pod),
            "namespace": str(ns),
            "action_type": act_type,
            "status": "FAILED",
            "verified": False,
            "stderr": f"Security Guard: {ve}",
        }
        _post_remediation_ack(target_push_url, ack_payload, token)
        return ack_payload

    dep = infer_deployment_name(pod)

    executed_cmd_str = ""
    stdout_str = ""
    stderr_str = ""
    exec_ok = False
    rolled_back = False
    verification_details = None
    used_deployment_rollout = False

    try:
        if act_type in ["scale_memory", "oom_remediate", "scale_and_restart"]:
            mem_limit, mem_request = compute_scaled_memory_for_deployment(dep, ns, task.get("target_memory_limit"))
            cmd1 = ["kubectl", "set", "resources", f"deployment/{dep}", "-n", ns, f"--limits=memory={mem_limit}", f"--requests=memory={mem_request}"]
            r1 = subprocess.run(cmd1, capture_output=True, text=True, timeout=8)
            cmd2 = ["kubectl", "rollout", "restart", f"deployment/{dep}", "-n", ns]
            r = subprocess.run(cmd2, capture_output=True, text=True, timeout=8)
            executed_cmd_str = " ".join(cmd1) + " && " + " ".join(cmd2)
            used_deployment_rollout = r.returncode == 0
            if r.returncode != 0:
                fallback_cmd = ["kubectl", "delete", "pod", "-n", ns, "--", pod]
                r = subprocess.run(fallback_cmd, capture_output=True, text=True, timeout=8)
                executed_cmd_str = " ".join(fallback_cmd)
                used_deployment_rollout = False
            exec_ok = r.returncode == 0
            stdout_str = (r1.stdout + "\n" + r.stdout).strip()
            stderr_str = (r1.stderr + "\n" + r.stderr).strip()
        elif act_type in ["rollback", "undo", "image_pull_fix"]:
            cmd = ["kubectl", "rollout", "undo", f"deployment/{dep}", "-n", ns]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            executed_cmd_str = " ".join(cmd)
            if r.returncode != 0:
                fallback_cmd = ["kubectl", "delete", "pod", "-n", ns, "--", pod]
                r = subprocess.run(fallback_cmd, capture_output=True, text=True, timeout=8)
                executed_cmd_str = " ".join(fallback_cmd)
            exec_ok = r.returncode == 0
            stdout_str = r.stdout.strip()
            stderr_str = r.stderr.strip()
        elif act_type in ["clear_finalizers", "stuck_terminating_fix", "purge_finalizers"]:
            cmd = ["kubectl", "patch", "pod", "-n", ns, "--", pod, "-p", '{"metadata":{"finalizers":null}}']
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            executed_cmd_str = " ".join(cmd)
            exec_ok = r.returncode == 0
            stdout_str = r.stdout.strip()
            stderr_str = r.stderr.strip()
        elif act_type in ["coredns_reload", "dns_reload", "dns_fix"]:
            cmd = ["kubectl", "rollout", "restart", "deployment/coredns", "-n", "kube-system"]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            executed_cmd_str = " ".join(cmd)
            exec_ok = r.returncode == 0
            stdout_str = r.stdout.strip()
            stderr_str = r.stderr.strip()
        elif act_type in ["delete", "delete_pod"]:
            cmd = ["kubectl", "delete", "pod", "-n", ns, "--", pod]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            executed_cmd_str = " ".join(cmd)
            exec_ok = r.returncode == 0
            stdout_str = r.stdout.strip()
            stderr_str = r.stderr.strip()
        else:
            cmd = ["kubectl", "rollout", "restart", f"deployment/{dep}", "-n", ns]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            executed_cmd_str = " ".join(cmd)
            used_deployment_rollout = r.returncode == 0
            if r.returncode != 0:
                cmd = ["kubectl", "delete", "pod", "-n", ns, "--", pod]
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
                executed_cmd_str = " ".join(cmd)
                used_deployment_rollout = False
            exec_ok = r.returncode == 0
            stdout_str = r.stdout.strip()
            stderr_str = r.stderr.strip()
    except Exception as ex:
        stderr_str = str(ex)
        exec_ok = False

    # Post-heal rollout status verification & auto-rollback on timeout/failure
    verified = exec_ok
    if exec_ok and used_deployment_rollout:
        import os

        rollout_timeout = int(os.getenv("ROLLOUT_VERIFY_TIMEOUT", "30"))
        try:
            rollout_chk = subprocess.run(
                ["kubectl", "rollout", "status", f"deployment/{dep}", "-n", ns, f"--timeout={rollout_timeout}s"],
                capture_output=True,
                text=True,
                timeout=rollout_timeout + 5,
            )
            if rollout_chk.returncode != 0:
                undo_res = subprocess.run(
                    ["kubectl", "rollout", "undo", f"deployment/{dep}", "-n", ns],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                rolled_back = True
                verified = False
                exec_ok = False
                verification_details = (
                    f"Rollout verification failed ({rollout_chk.stderr.strip() or rollout_chk.stdout.strip()}). "
                    f"Auto-rollback executed: {undo_res.stdout.strip() or undo_res.stderr.strip()}"
                )
                stderr_str = f"{stderr_str}\n{verification_details}".strip()
            else:
                verification_details = rollout_chk.stdout.strip() or "Deployment rollout verified Ready."
        except Exception as rollout_ex:
            verification_details = f"Rollout status check skipped/errored: {rollout_ex}"
    elif exec_ok and pod:
        try:
            chk = subprocess.run(
                ["kubectl", "get", "pod", "-n", ns, "--", pod, "-o", "json"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if chk.returncode != 0:
                verified = True
            else:
                pod_obj = json.loads(chk.stdout)
                c_statuses = pod_obj.get("status", {}).get("containerStatuses", []) or []
                still_crashing = any(
                    (cs.get("state", {}).get("waiting", {}) or {}).get("reason")
                    in ["CrashLoopBackOff", "OOMKilled", "ImagePullBackOff", "ErrImagePull"]
                    for cs in c_statuses
                )
                verified = not still_crashing
        except Exception:
            verified = exec_ok

    ack_payload = {
        "action_id": act_id,
        "cluster_id": resolved_cluster_id,
        "cluster_name": cluster_name,
        "pod_name": pod,
        "namespace": ns,
        "action_type": act_type,
        "status": "COMPLETED" if (exec_ok and not rolled_back) else "FAILED",
        "verified": verified,
        "rolled_back": rolled_back,
        "verification_details": verification_details,
        "executed_command": executed_cmd_str,
        "stdout": stdout_str or "Completed",
        "stderr": stderr_str or None,
    }

    if target_push_url:
        try:
            ack_url = target_push_url.replace("/api/v1/telemetry/push", "/api/v1/telemetry/remediation-ack")
            req = urllib.request.Request(
                ack_url,
                data=json.dumps(ack_payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "X-Zelqora-Agent-Token": token,
                    "User-Agent": "ZelqoraAgent/1.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=6) as ack_resp:
                logger.info(f"      🛡️ Post-Heal Verification ACK sent (HTTP {ack_resp.status}, verified={verified})")
        except Exception as ack_err:
            logger.warning(f"      ⚠️ Could not send remediation ACK: {ack_err}")

    return ack_payload


def main():
    import os

    parser = argparse.ArgumentParser(description="ZELQORA Zero-Dependency Outbound Push Agent")
    parser.add_argument("--url", default=os.getenv("SAAS_URL") or os.getenv("SERVER_URL"), help="ZELQORA SaaS base URL or ingest API endpoint")
    parser.add_argument("--token", default=os.getenv("CLUSTER_TOKEN") or os.getenv("AGENT_TOKEN", ""), help="Per-cluster dynamic agent authorization token")
    parser.add_argument("--cluster", default=os.getenv("CLUSTER_NAME", "Killercoda-Live-Cluster"), help="Cluster display name")
    parser.add_argument("--cluster-id", default=os.getenv("CLUSTER_ID", ""), help="Registered ZELQORA cluster ID")
    parser.add_argument("--interval", type=int, default=int(os.getenv("POLL_INTERVAL") or os.getenv("SCAN_INTERVAL", "15")), help="Telemetry scan interval in seconds")
    args = parser.parse_args()

    if args.url and not args.token:
        logger.error("CLUSTER_TOKEN / --token is required when pushing telemetry to a ZELQORA server.")
        sys.exit(1)

    logger.info("=" * 65)
    logger.info("🌌 ZELQORA Zero-Dependency Kubernetes Outbound Agent Started")
    logger.info(f"Target Cluster: {args.cluster} | Interval: {args.interval}s")
    logger.info("=" * 65)

    while True:
        try:
            telemetry = collect_cluster_telemetry(args.cluster)
            if args.cluster_id:
                telemetry["cluster_id"] = args.cluster_id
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
                        resp_body = resp.read().decode("utf-8")
                        try:
                            resp_data = json.loads(resp_body)
                            effective_cluster_id = args.cluster_id or str(resp_data.get("cluster_id") or "")
                            pending = resp_data.get("pending_actions", [])
                            if pending:
                                logger.info(f"  ⚡ Received {len(pending)} Remote Self-Healing Task(s) from ZELQORA Cloud:")
                                for task in pending:
                                    act_type = task.get("action_type", "restart")
                                    pod = task.get("pod_name", "")
                                    ns = task.get("namespace", "default")
                                    logger.info(f"    ▶ Executing & Verifying Remote Action [{task.get('action_id')}]: {act_type} on {ns}/{pod}...")
                                    ack = execute_and_verify_remediation(
                                        task,
                                        args.cluster,
                                        target_url,
                                        args.token,
                                        cluster_id=effective_cluster_id,
                                    )
                                    if ack["status"] == "COMPLETED":
                                        logger.info(f"      ✅ Remediation verified ({ack['executed_command']}): {ack['stdout']}")
                                    else:
                                        logger.warning(f"      ⚠️ Remediation failed: {ack['stderr']}")
                        except Exception as exc:
                            logger.warning("Failed to execute or acknowledge remediation action: %s", exc)
                except Exception as ex:
                    logger.warning(f"  ⚠️ Telemetry push failed: {ex}")
            else:
                logger.info("  ℹ️ Local Agent Terminal Mode (Running standalone scan without push URL).")

        except KeyboardInterrupt:
            logger.info("Agent stopped by user.")
            break
        except Exception as e:
            logger.error(f"Error collecting telemetry: {e}")

        time.sleep(args.interval)


if __name__ == "__main__":
    main()
