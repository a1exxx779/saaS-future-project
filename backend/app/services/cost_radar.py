"""
Dynamic Cost Radar Service
Calculates cloud resource wastage and over-provisioning from live cluster namespaces
using provider-specific compute pricing (AWS EKS, Azure AKS, Google GKE, or default).

Over-provisioning compares what a namespace requests with what metrics-server measured it using. A namespace whose
usage wasn't measured gets no CPU or memory finding (it is listed in `unmeasured_namespaces`): an estimate would only
repeat its requests back (roadmap item 26, part E).
"""

import json

PROVIDER_PRICING_USD = {
    "aws": {"cpu_core_usd": 31.5, "mem_gb_usd": 4.2, "storage_gb_usd": 0.10, "label": "AWS EKS", "source": "CLOUD_LIST_RATES"},
    "aks": {"cpu_core_usd": 29.0, "mem_gb_usd": 3.9, "storage_gb_usd": 0.10, "label": "Azure AKS", "source": "CLOUD_LIST_RATES"},
    "gke": {"cpu_core_usd": 28.5, "mem_gb_usd": 3.8, "storage_gb_usd": 0.10, "label": "Google GKE", "source": "CLOUD_LIST_RATES"},
    "default": {"cpu_core_usd": 24.0, "mem_gb_usd": 3.5, "storage_gb_usd": 0.10, "label": "Standard Cloud Compute", "source": "CLOUD_LIST_RATES"},
}


def _resolve_provider_pricing(raw_provider: str | None, rate_table: dict | None = None) -> dict:
    """Maps a cluster's cloud_provider label to its monthly CPU/memory/storage rate table.

    When a live OpenCost rate is present it reflects the cluster's real negotiated billing and takes
    precedence over list rates for every provider (AKS/EKS/GKE/generic).
    """
    table = rate_table or PROVIDER_PRICING_USD
    opencost_rate = table.get("opencost") if isinstance(table, dict) else None
    if isinstance(opencost_rate, dict) and opencost_rate.get("cpu_core_usd"):
        return opencost_rate
    val = (raw_provider or "").strip().lower()
    if any(k in val for k in ("aws", "eks")):
        return table.get("aws", PROVIDER_PRICING_USD["aws"])
    if any(k in val for k in ("aks", "azure")):
        return table.get("aks", PROVIDER_PRICING_USD["aks"])
    if any(k in val for k in ("gke", "gcp", "google")):
        return table.get("gke", PROVIDER_PRICING_USD["gke"])
    return table.get("default", PROVIDER_PRICING_USD["default"])


def _load_raw_telemetry(cluster: object) -> dict:
    """Safely decodes ClusterDB.raw_telemetry_json if present."""
    raw_json = getattr(cluster, "raw_telemetry_json", None)
    if not raw_json or not isinstance(raw_json, str):
        return {}
    try:
        parsed = json.loads(raw_json)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _ns_field(ns_obj: object, key: str, default: object) -> object:
    if isinstance(ns_obj, dict):
        return ns_obj.get(key, default)
    return getattr(ns_obj, key, default)


def _infer_provider_from_telemetry(cluster: object, raw_telemetry: dict) -> str | None:
    """Resolves explicit cloud provider or infers EKS/AKS/GKE from node telemetry when generic."""
    explicit = (
        getattr(cluster, "provider", None)
        or getattr(cluster, "cloud_provider", None)
        or raw_telemetry.get("provider")
        or raw_telemetry.get("cloud_provider")
    )
    if _resolve_provider_pricing(explicit) is not PROVIDER_PRICING_USD["default"]:
        return explicit

    nodes = raw_telemetry.get("nodes") or []
    if isinstance(nodes, list):
        for n in nodes:
            hint = " ".join(
                str(_ns_field(n, k, "") or "") for k in ("kubelet_version", "name", "provider_id", "os_image")
            )
            if _resolve_provider_pricing(hint) is not PROVIDER_PRICING_USD["default"]:
                return hint
    return explicit


def pricing_of(cluster: object, raw_telemetry: dict, rates: dict | None = None) -> dict:
    """What a core, a GiB of memory and a GiB of storage cost a month where this cluster runs."""
    return _resolve_provider_pricing(_infer_provider_from_telemetry(cluster, raw_telemetry), rate_table=rates)


def calculate_idle_cost_leaks(
    clusters: list,
    *,
    provider_rates: dict | None = None,
    pricing_source: str = "CLOUD_LIST_RATES",
) -> dict:
    """Detects CPU, memory, and PVC over-provisioning leaks across live K8s clusters using live or static provider rates."""
    if not clusters:
        return {
            "total_monthly_waste_usd": 0.0,
            "total_leaks_found": 0,
            "currency": "USD",
            "pricing_source": pricing_source,
            "orphaned_pvcs": [],
            "measured_namespaces": 0,
            "unmeasured_namespaces": [],
            "leaks": [],
        }

    cost_leaks = []
    orphaned_pvcs = []
    unmeasured = []
    measured = 0
    for idx, c in enumerate(clusters):
        c_name = getattr(c, "name", "Cluster")
        c_id = getattr(c, "id", None)
        raw_telemetry = _load_raw_telemetry(c)
        provider_pricing = pricing_of(c, raw_telemetry, provider_rates)

        namespaces = list(getattr(c, "namespaces", []) or [])
        if not namespaces and isinstance(raw_telemetry.get("namespaces"), list):
            namespaces = raw_telemetry["namespaces"]

        for n_idx, ns in enumerate(namespaces):
            ns_name = str(_ns_field(ns, "namespace", "default"))
            raw_cpu_use = _ns_field(ns, "cpu_usage_cores", None)
            raw_mem_use = _ns_field(ns, "memory_usage_mb", None)
            if raw_cpu_use is None and raw_mem_use is None:
                unmeasured.append({"cluster_name": c_name, "namespace": ns_name})
                continue
            measured += 1
            req_cores = float(_ns_field(ns, "cpu_request_cores", 0.0) or 0.0)
            use_cores = float(raw_cpu_use or 0.0)
            req_mem_mb = float(_ns_field(ns, "memory_request_mb", 0.0) or 0.0)
            use_mem_mb = float(raw_mem_use or 0.0)

            if raw_cpu_use is not None and req_cores > (use_cores * 2) and req_cores > 0.4:
                target_cores = max(0.05, round(use_cores * 1.2, 2))
                waste_cpu = round((req_cores - use_cores) * provider_pricing["cpu_core_usd"], 2)
                cost_leaks.append({
                    "id": f"leak-{idx + 1:02d}-{n_idx + 1:02d}",
                    "cluster_id": c_id,
                    "kind": "cpu",  # `requested` and `used` are in cores
                    "requested": req_cores,
                    "used": use_cores,
                    "cluster_name": c_name,
                    "provider": provider_pricing["label"],
                    "resource_type": "Over-Provisioned CPU Allocation",
                    "resource_name": f"{ns_name}-workload-pool",
                    "namespace": ns_name,
                    "monthly_waste_usd": waste_cpu,
                    "recommendation": (
                        f"The workloads in namespace '{ns_name}' request {req_cores} CPU cores but use {round(use_cores, 2)}: "
                        f"lower their CPU requests, to about {target_cores} cores in total ({provider_pricing['label']}). "
                        "The command lists each pod's use, to see which workloads to change."
                    ),
                    # The finding is for the namespace: a command that set one value on every Deployment in it would
                    # be wrong, so this shows each pod's use instead.
                    "kubectl_cleanup_cmd": f"kubectl top pods -n {ns_name} --sort-by=cpu",
                })

            if raw_mem_use is not None and req_mem_mb > (use_mem_mb * 2) and req_mem_mb > 512.0:
                target_mem_mb = max(64, int(round(use_mem_mb * 1.2)))
                waste_mem = round(((req_mem_mb - use_mem_mb) / 1024.0) * provider_pricing["mem_gb_usd"], 2)
                if waste_mem > 0:
                    cost_leaks.append({
                        "id": f"leak-mem-{idx + 1:02d}-{n_idx + 1:02d}",
                        "cluster_id": c_id,
                        "kind": "memory",  # `requested` and `used` are in MiB
                        "requested": req_mem_mb,
                        "used": use_mem_mb,
                        "cluster_name": c_name,
                        "provider": provider_pricing["label"],
                        "resource_type": "Over-Provisioned Memory Allocation",
                        "resource_name": f"{ns_name}-memory-pool",
                        "namespace": ns_name,
                        "monthly_waste_usd": waste_mem,
                        "recommendation": (
                            f"The workloads in namespace '{ns_name}' request {round(req_mem_mb, 1)}Mi of memory but use "
                            f"{round(use_mem_mb, 1)}Mi: lower their memory requests, to about {target_mem_mb}Mi in total "
                            f"({provider_pricing['label']}). The command lists each pod's use, to see which workloads to change."
                        ),
                        "kubectl_cleanup_cmd": f"kubectl top pods -n {ns_name} --sort-by=memory",
                    })

        pvcs = raw_telemetry.get("pvcs") or getattr(c, "pvcs", []) or []
        for p_idx, pvc in enumerate(pvcs):
            if not isinstance(pvc, dict):
                continue
            phase = str(pvc.get("phase") or "")
            if pvc.get("is_orphaned") is True or phase in ("Pending", "Lost", "Available"):
                pvc_name = str(pvc.get("name") or f"pvc-{p_idx + 1}")
                pvc_ns = str(pvc.get("namespace") or "default")
                cap_gb = float(pvc.get("capacity_gb", 10.0) or 10.0)
                storage_rate = float(provider_pricing.get("storage_gb_usd", 0.10) or 0.10)
                waste_pvc = round(max(1.0, cap_gb * storage_rate), 2)
                orphaned_pvcs.append({
                    "cluster_name": c_name,
                    "namespace": pvc_ns,
                    "name": pvc_name,
                    "phase": phase or "Unmounted",
                    "capacity_gb": cap_gb,
                    "monthly_waste_usd": waste_pvc,
                })
                cost_leaks.append({
                    "id": f"leak-pvc-{idx + 1:02d}-{p_idx + 1:02d}",
                    "cluster_id": c_id,
                    "kind": "storage",  # `requested` is in GiB; how much of it holds data isn't measured
                    "requested": cap_gb,
                    "used": None,
                    "cluster_name": c_name,
                    "provider": provider_pricing["label"],
                    "resource_type": "Orphaned PersistentVolumeClaim",
                    "resource_name": pvc_name,
                    "namespace": pvc_ns,
                    "monthly_waste_usd": waste_pvc,
                    "recommendation": (
                        f"No pod uses the storage claim '{pvc_name}' ({cap_gb}Gi, {phase or 'Unmounted'}) in namespace '{pvc_ns}'. "
                        "Deleting it usually deletes its data too: check that nobody needs it first."
                    ),
                    "kubectl_cleanup_cmd": f"kubectl delete pvc -n {pvc_ns} -- {pvc_name}",
                })

    total_monthly_waste = sum(leak["monthly_waste_usd"] for leak in cost_leaks)

    return {
        "total_monthly_waste_usd": round(total_monthly_waste, 2),
        "total_leaks_found": len(cost_leaks),
        "currency": "USD",
        "pricing_source": pricing_source,
        "orphaned_pvcs": orphaned_pvcs,
        "measured_namespaces": measured,
        "unmeasured_namespaces": unmeasured,
        "leaks": cost_leaks,
    }
