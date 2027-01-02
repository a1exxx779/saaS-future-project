"""Whether a cluster's agent is recent enough for what the server expects of it (roadmap item 24, part B).

The server works with older agents, but some fixes are only safe or complete with a newer one. The latest version
is the agent this server ships (push_agent.AGENT_VERSION), so it can't drift from the code.
"""

from __future__ import annotations

from typing import Optional

from app.agent.push_agent import AGENT_VERSION

# Agents below this can replace a failed fix with a pod delete; their fixes are never shown as verified.
MIN_VERIFIED_FIXES_VERSION = "1.2.0"
# Agents below this can't check the server's Ed25519 signature, and the server no longer sends the older HMAC one:
# they refuse every fix.
MIN_SIGNED_FIXES_VERSION = "1.6.0"
# Agents below this ignore the dry runs the server asks for (v4 item 19): the server doesn't send them any.
MIN_DRY_RUN_VERSION = "1.10.0"
# Agents from this version run runbooks (v4 item 20): signed under their own prefix, which older agents refuse.
MIN_RUNBOOK_VERSION = "1.11.0"
# Runs a rollback to a revision the server chose (before: always one revision back).
MIN_ROLLBACK_TO_VERSION = "1.16.0"

# What each version added that a user would miss, oldest first: (version, what an older agent doesn't do).
_ADDED = [
    ("1.2.0", "Fixes are applied to the pod's real owner and only count as fixed once the error is gone."),
    ("1.3.0", "Memory is never raised above the largest node, and OnDelete StatefulSets and DaemonSets get fixed."),
    ("1.3.1", "A fix's result is resent when the connection drops, so a verified fix isn't shown as unconfirmed."),
    ("1.4.0", "Fixes its RBAC profile doesn't allow are refused up front, with how to allow them."),
    ("1.5.0", "Without metrics-server, CPU and memory usage show as not measured instead of an estimate from requests."),
    ("1.6.0", "Can run fixes: they are now signed with the server's Ed25519 key, which older agents can't check."),
    ("1.7.0", "Runs only fixes with the server's Ed25519 signature; without its public key it runs none."),
    ("1.8.0", "Security checks find containers that may run as root, include init containers, and name the standard each comes from."),
    ("1.9.0", "Reads Trivy Operator's vulnerability, configuration audit and compliance reports, when it is installed."),
    ("1.9.1", "Reads Trivy Operator's reports a page at a time, so a cluster with many images doesn't run it out of memory."),
    ("1.10.0", "Checks a fix waiting for approval with a server-side dry run, so approvers see whether Kubernetes would accept it."),
    ("1.11.0", "Runs runbooks: your own fixes made of restart, rollback, memory, scale, delete, wait and health-check steps."),
    ("1.12.0", "A scan that can't list the cluster's pods isn't reported as a cluster with no errors, and a fix whose kubectl command hangs still reports its result."),
    ("1.13.0", "Masks more secrets in the log lines it sends: in JSON, in database addresses, cloud keys and private keys."),
    (
        "1.14.0",
        "Reports where the cluster runs, so cost estimates use the right prices; masks secrets in error messages and events "
        "before they leave the cluster; and a waiting fix is cancelled when its StatefulSet or DaemonSet moves to another version.",
    ),
    ("1.15.0", "Its log says why ZELQORA refused a report, for example because the token was replaced, and what to do."),
    ("1.16.0", "A rollback goes back to the last version that worked, also when the app was restarted since."),
    ("1.17.0", "A crashing app stays reported until it has run for 5 minutes, instead of looking fixed between two crashes."),
    (
        "1.18.0",
        "Apps that run but never become ready, pods stuck while starting (for example a missing volume), and containers "
        "that can't be started are reported as failing.",
    ),
    ("1.18.1", "A pod that ends with an error while it is being deleted, for example during an update, isn't reported as failing."),
    ("1.19.0", "Failed jobs and volumes that are almost full are reported. The Helm chart of this version adds the read permissions for it."),
    (
        "1.20.0",
        "Can run a failed job again and make a volume bigger, once somebody approved it. The Helm chart of this version adds the permissions for it.",
    ),
    ("1.20.1", "Leaves a suspended CronJob alone: it isn't run again, and its last failure is reported for 7 days, not forever."),
    ("1.20.2", "Doesn't report a pod left over from a job that was just deleted as a failure of its own."),
    ("1.21.0", "Can lower the CPU or memory request of an app that asks for more than any node has, to what the app really uses."),
    ("1.22.0", "The number of copies of a StatefulSet is compared with Git, as a Deployment's is."),
    ("1.23.0", "A rollback can go to your Git repository as a pull request, and shows the image it goes back to."),
    ("1.24.0", "A fix for an app that ran out of memory says which limit it sets before somebody approves it."),
    (
        "1.25.0",
        "An app that can't start because an init container never finishes is reported, and one that was killed is only called "
        "out of memory when Kubernetes says so.",
    ),
    ("1.26.0", "Services that lead to no ready pod are reported. The Helm chart of this version adds the read permission for it."),
    (
        "1.27.0",
        "Ingresses and Gateway API routes that point to a missing Service or port are reported, and a problem names the web "
        "addresses that are down because of it. The Helm chart of this version adds the read permissions for it.",
    ),
    (
        "1.28.0",
        "A certificate that expires soon, or that cert-manager couldn't issue or renew, is reported. The Helm chart of this "
        "version adds the read permissions for it.",
    ),
    (
        "1.29.0",
        "The Costs page names the apps that ask for much more than they use, with the request that would be enough. The Helm "
        "chart of this version adds the read permission for it.",
    ),
]


def _parse(version: Optional[str]) -> Optional[tuple[int, ...]]:
    raw = str(version or "").strip().lstrip("vV")
    parts = raw.split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)


def version_at_least(version: Optional[str], minimum: str) -> bool:
    """Whether `version` is `minimum` or newer. False for a missing or unreadable version."""
    current = _parse(version)
    return current is not None and current >= _parse(minimum)


def agent_update_info(version: Optional[str], connection_mode: Optional[str], is_mock: Optional[bool]) -> Optional[dict]:
    """None for a cluster without an agent; otherwise its version state.

    `state` is "current", "outdated" (`severity` "critical" below MIN_SIGNED_FIXES_VERSION, else "warning") or
    "unknown" (no telemetry yet, or a version this server can't read). `missing` lists what updating would add.
    """
    if is_mock or connection_mode != "agent-push":
        return None
    latest = _parse(AGENT_VERSION)
    current = _parse(version)
    info = {"current": str(version)[:32] if version else None, "latest": AGENT_VERSION, "missing": [], "severity": None}
    if current is None:
        return {**info, "state": "unknown"}
    if current >= latest:
        return {**info, "state": "current"}
    return {
        **info,
        "state": "outdated",
        "severity": "critical" if current < _parse(MIN_SIGNED_FIXES_VERSION) else "warning",
        "missing": [what for added_in, what in _ADDED if current < _parse(added_in)],
    }
