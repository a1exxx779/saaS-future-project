"""Which versions of a Deployment worked, so a rollback goes to one that did (agent 1.16.0+).

The agent identifies what each Deployment runs (`version`: the same before and after a plain restart) and, while one
of its pods fails, lists the versions Kubernetes still keeps (`versions`). Kubernetes doesn't record whether a version
ever worked, and calls a rollout finished as soon as its pods started: without a readiness probe, that is before they
crash. The server sees every report, so it keeps that per Deployment, in the stored report (`version_log`):

- `since`: when this version replaced another one while ZELQORA was watching; None when it ran already.
- `ok_since`: since when all copies are ready, none is of an older version (agent 1.18.0+), and none fails.
- `worked`: versions that ran like that for WORKED_AFTER_SECONDS. They stay in it when they fail later.
- `failed`: versions whose pods failed before they ever got that far.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from app.core.time_utils import parse_utc_datetime

WORKED_AFTER_SECONDS = 300
_MAX_VERSIONS = 20
# The agent reports this many Deployments at most: with a full list, one that wasn't in it before may not be new.
_FULL_LIST = 200
# Not a sign that the version is broken: no node has room, the pod is being deleted, or its storage or network isn't there.
_NOT_THE_VERSION = {
    "pending", "unschedulable", "terminating", "unknown", "containercreating", "failedattachvolume", "failedcreatepodsandbox",
}


def _by_name(deployments: Any) -> dict[tuple[str, str], dict]:
    return {
        (str(d.get("namespace") or "default"), str(d.get("name"))): d
        for d in (deployments if isinstance(deployments, list) else [])
        if isinstance(d, dict) and d.get("name")
    }


def pod_version(dep: dict, pod_name: Optional[str]) -> Optional[str]:
    """The version a pod of `dep` runs, from the hash in its name; the current one when that isn't known."""
    for kept in kept_versions(dep) or []:
        if kept.get("pod_hash") and str(pod_name or "").startswith(f"{dep.get('name')}-{kept['pod_hash']}-"):
            return kept.get("version")
    return dep.get("version")


def kept_versions(dep: Optional[dict]) -> Optional[list[dict]]:
    """The versions Kubernetes keeps, newest first; None when the agent didn't report them."""
    listed = (dep or {}).get("versions")
    if not isinstance(listed, list) or not dep.get("version"):
        return None
    return [v for v in listed if isinstance(v, dict) and v.get("version") and str(v.get("revision") or "").isdigit()]


def remember_versions(previous_report: Optional[str], deployments: Any, issues: Any, now: datetime) -> Optional[list[dict]]:
    """Sets `version_log` on each reported Deployment, from the one in the cluster's previous report (JSON).

    Returns what to keep as the report's `versions_before` when it has no Deployments (the agent couldn't read them),
    so one failed read doesn't lose the history."""
    current = _by_name(deployments)
    try:
        report = json.loads(previous_report) if previous_report else {}
        before = _by_name(report.get("deployments")) or _by_name(report.get("versions_before"))
    except (ValueError, AttributeError):
        before = {}
    if not current:
        kept = ("name", "namespace", "version", "version_log")
        return [{field: dep.get(field) for field in kept} for dep in before.values()] or None

    failing: dict[tuple[str, str], set[str]] = {}
    for issue in issues if isinstance(issues, list) else []:
        if not isinstance(issue, dict) or issue.get("owner_kind") != "Deployment":
            continue
        key = (str(issue.get("namespace") or "default"), str(issue.get("owner_name")))
        if key in current and str(issue.get("status") or "").lower() not in _NOT_THE_VERSION:
            failing.setdefault(key, set()).add(str(pod_version(current[key], issue.get("pod_name"))))

    for key, dep in current.items():
        dep.pop("version_log", None)  # only the server writes it
        version = dep.get("version")
        if not version:
            continue  # an older agent
        old = before.get(key)
        log = (old or {}).get("version_log")
        log = log if isinstance(log, dict) else {}
        same = bool(old) and old.get("version") == version
        if same:
            since = log.get("since")
        elif old:
            since = now.isoformat() if old.get("version") else None
        else:
            since = now.isoformat() if before and len(before) < _FULL_LIST else None

        worked, failed = list(log.get("worked") or []), list(log.get("failed") or [])
        for bad in sorted(failing.get(key, ())):
            if bad not in worked and bad not in failed:
                failed.append(bad)

        replicas = dep.get("replicas") or 0
        ready = replicas > 0 and (dep.get("ready_replicas") or 0) >= replicas and (dep.get("updated_replicas") or 0) >= replicas
        # Kubernetes keeps the old copies until the new ones are ready: with one copy, "1 ready" is then the old one.
        ready = ready and not dep.get("old_replicas")
        ok_since = None
        if ready and key not in failing:
            ok_since = (log.get("ok_since") if same else None) or now.isoformat()
            started = parse_utc_datetime(ok_since)
            if started is not None and (now - started).total_seconds() >= WORKED_AFTER_SECONDS:
                worked = [v for v in worked if v != version] + [version]
                failed = [v for v in failed if v != version]
        dep["version_log"] = {
            "since": since, "ok_since": ok_since, "worked": worked[-_MAX_VERSIONS:], "failed": failed[-_MAX_VERSIONS:],
        }
    return None


def _log(dep: Optional[dict]) -> dict:
    log = (dep or {}).get("version_log")
    return log if isinstance(log, dict) else {}


def new_and_never_worked(dep: Optional[dict]) -> bool:
    """True when ZELQORA saw this version replace another one, and it never ran without errors."""
    log = _log(dep)
    return bool(log.get("since")) and dep.get("version") not in (log.get("worked") or [])


def has_worked(dep: Optional[dict]) -> bool:
    return bool(dep) and dep.get("version") in (_log(dep).get("worked") or [])


def rollback_change(dep: Optional[dict], back_to: dict[str, Any]) -> Optional[dict[str, Any]]:
    """What a rollback to this target changes: the `images` of the containers ("from" what runs now, "to" the earlier
    one), in what else the versions differ (`differs`, names only), and whether the earlier one `worked`. None when the
    agent doesn't say (before 1.23.0)."""
    kept = kept_versions(dep) or []
    now = kept[0] if kept and kept[0]["version"] == (dep or {}).get("version") else None  # the others differ from this one
    then = next((v for v in kept if str(v["revision"]) == back_to["revision"]), None)
    if not now or not then or not all(isinstance(v.get("images"), dict) for v in (now, then)) or not isinstance(then.get("differs"), list):
        return None
    changed = [name for name, image in then["images"].items() if name in now["images"] and now["images"][name] != image]
    return {
        "images": [{"container": str(name), "from": str(now["images"][name]), "to": str(then["images"][name])} for name in changed],
        "differs": [str(name) for name in then["differs"]],
        "worked": bool(back_to["worked"]),
    }


def rollback_target(dep: Optional[dict]) -> Optional[dict[str, Any]]:
    """{"revision", "worked"}: the kept version to go back to, or None. The newest one that worked; else the newest
    other one that wasn't seen failing."""
    others = [v for v in kept_versions(dep) or [] if v["version"] != dep.get("version")]
    others.sort(key=lambda v: int(v["revision"]), reverse=True)
    log = _log(dep)
    worked, failed = log.get("worked") or [], log.get("failed") or []
    for kept in others:
        if kept["version"] in worked:
            return {"revision": str(kept["revision"]), "worked": True}
    for kept in others:
        if kept["version"] not in failed:
            return {"revision": str(kept["revision"]), "worked": False}
    return None
