"""Runbooks to start from, for common failures (v5 roadmap item 14). The Runbooks page offers them to admins, who can
change everything before they save one; until then it isn't theirs, is proposed for nothing and can't be run.

A runbook linked to an error replaces the built-in fix for it (app.services.runbooks), so one is linked here only where
it makes the same change and then checks longer. "Undo the last update" isn't: its step goes back to the version just
before, while the built-in fix picks the last version that worked.

The server calls a run unconfirmed 10 minutes after it sent it (UNREPORTED_ACTION_TIMEOUT_SECONDS), so none waits long.
"""

from __future__ import annotations

from typing import Any

READY_MADE_RUNBOOKS: tuple[dict[str, Any], ...] = (
    {
        "name": "Restart and check",
        "description": "For an app that hangs although Kubernetes calls it healthy, or that has to load a changed ConfigMap or Secret.",
        "steps": [{"type": "restart"}, {"type": "wait", "seconds": 60}, {"type": "check_healthy"}],
        "triggers": [],
    },
    {
        "name": "More memory, then check again",
        "description": "For an app that runs out of memory. It raises the limit like the built-in fix, then checks again after 3 minutes. "
        "If the app still runs out, it may have a memory leak.",
        "steps": [{"type": "scale_memory"}, {"type": "wait", "seconds": 180}, {"type": "check_healthy"}],
        "triggers": ["oom_killed"],
    },
    {
        "name": "Undo the last update",
        "description": "For problems that began with a new version, although Kubernetes sees no error. It goes back to the version just "
        "before. Run it once: a second run would bring the new version back.",
        "steps": [{"type": "rollback"}, {"type": "wait", "seconds": 60}, {"type": "check_healthy"}],
        "triggers": [],
    },
    {
        "name": "Replace one pod",
        "description": "For one pod that is stuck or behaves differently from the app's other pods. Kubernetes starts a new one in its place.",
        "steps": [{"type": "delete_pod"}, {"type": "wait", "seconds": 60}, {"type": "check_healthy"}],
        "triggers": [],
    },
    {
        "name": "Scale to 3 copies",
        "description": "For more visitors than usual. Set the number you need: it is the total, so fewer than now removes copies, and an "
        "autoscaler would change it back. An admin has to allow changing the number of pods in the cluster's rules first.",
        "steps": [{"type": "scale_replicas", "replicas": 3}, {"type": "wait", "seconds": 60}, {"type": "check_healthy"}],
        "triggers": [],
    },
)
