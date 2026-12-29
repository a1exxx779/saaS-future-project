"""What each kind of fix is called wherever people read it. The website uses the same names
(frontend/src/utils/remediationStatus.ts); a test compares the two lists."""

from __future__ import annotations

from typing import Optional

FIX_NAMES = {
    "restart": "Restart",
    "scale_memory": "Raise the memory limit",
    "rollback": "Roll back to an earlier version",
    "delete": "Delete the pod",
    "clear_finalizers": "Clear finalizers",
    "coredns_reload": "Restart CoreDNS",
    "rerun_job": "Run a job again",
    "grow_volume": "Make a volume bigger",
    "lower_requests": "Lower a CPU or memory request",
    "scale_replicas": "Change the number of pods",
    "runbook": "Runbook",
}


def fix_name(action: Optional[str]) -> str:
    return FIX_NAMES.get(action or "") or (action or "fix").replace("_", " ")
