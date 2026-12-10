"""CPU and memory usage are measured or unknown, never estimated (roadmap item 26, part E).

Usage comes from metrics-server. Without it, the agent (before 1.5.0) and the kubeconfig collector used to report a
fixed share of each pod's requests, and gave pods without requests 0.15 cores and 128 MiB. Those numbers fed the
CPU/memory history, the terminal summary and the cost report's right-sizing advice.

Now a namespace's usage is None when nothing measured it, and requests are what the pods request (a pod without one
is counted in `pods_without_requests`). Pushes from older agents are checked for their estimate, which has an exact
shape: every namespace at 0.08/0.15 of its CPU request and half its memory request. Measured usage doesn't match both
ratios to the rounding of the reported figures.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from app.services.agent_versions import version_at_least

# The first agent that reports usage only when metrics-server measured it.
MEASURED_USAGE_VERSION = "1.5.0"
_ESTIMATED_CPU_SHARE = 0.08 / 0.15
_ESTIMATED_MEMORY_SHARE = 0.5


def _number(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _looks_estimated(ns: dict) -> bool:
    cpu_req, mem_req = _number(ns.get("cpu_request_cores")), _number(ns.get("memory_request_mb"))
    cpu_use, mem_use = _number(ns.get("cpu_usage_cores")), _number(ns.get("memory_usage_mb"))
    if None in (cpu_req, mem_req, cpu_use, mem_use) or cpu_req <= 0 or mem_req <= 0:
        return False
    # The agent rounded cpu to 2 decimals and memory to 1: allow that much (and the rounding of the request).
    return abs(cpu_use - cpu_req * _ESTIMATED_CPU_SHARE) <= 0.011 and abs(mem_use - mem_req * _ESTIMATED_MEMORY_SHARE) <= 0.11


def drop_estimated_usage(agent_version: Optional[str], namespaces: Optional[list], workloads: Optional[list]) -> bool:
    """For an agent older than MEASURED_USAGE_VERSION whose push carries its estimate: sets every namespace's usage
    and every workload's memory share to unknown (in place). Returns whether it did.

    The old agent estimated all or nothing (it measured with `kubectl top`, which lists every pod or fails), so one
    namespace with the estimate's shape means none was measured.
    """
    if version_at_least(agent_version, MEASURED_USAGE_VERSION):
        return False
    rows = [ns for ns in namespaces or [] if isinstance(ns, dict)]
    if not any(_looks_estimated(ns) for ns in rows):
        return False
    for ns in rows:
        ns["cpu_usage_cores"] = None
        ns["memory_usage_mb"] = None
    for w in workloads or []:
        if isinstance(w, dict):
            w["memory_pct"] = None
            w["isWarning"] = False
            w["warningMsg"] = None
            if w.get("status") == "Warning":
                w["status"] = "Running"
    return True


def usage_percent(namespaces: Optional[Iterable[Any]]) -> tuple[Optional[float], Optional[float]]:
    """Cluster CPU and memory use as a share of what the measured namespaces request; None when nothing measured."""
    cpu_req = cpu_use = mem_req = mem_use = 0.0
    measured = False
    for ns in namespaces or []:
        get = ns.get if isinstance(ns, dict) else (lambda key, _ns=ns: getattr(_ns, key, None))
        cpu, mem = _number(get("cpu_usage_cores")), _number(get("memory_usage_mb"))
        if cpu is None or mem is None:
            continue
        measured = True
        cpu_use += cpu
        mem_use += mem
        cpu_req += _number(get("cpu_request_cores")) or 0.0
        mem_req += _number(get("memory_request_mb")) or 0.0
    if not measured:
        return None, None
    cpu_pct = round(min(100.0, cpu_use / cpu_req * 100.0), 1) if cpu_req > 0 else None
    mem_pct = round(min(100.0, mem_use / mem_req * 100.0), 1) if mem_req > 0 else None
    return cpu_pct, mem_pct
