"""Which workload a pod belongs to, and whether two pods are of the same one (v5 item 6).

The agent reports each failing pod's controller (1.3.0+), and each listed healthy pod's too (1.14.0+). Fixes and
incidents keep it (`owner_kind`, `owner_name`), so they are matched by the real owner. Where it isn't known (an older
agent, an alert from another tool, a row from before migration 030) the workload's name is worked out from the pod's
name, which can mix up two workloads: the StatefulSet pod `db-0` and a pod of the Deployment `db`.

An owner is (kind, name). Kind "" means the pod has no controller; None instead of a pair means nobody said.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Optional

from app.agent.push_agent import infer_deployment_name
from app.db.models import ClusterDB

Owner = tuple[str, str]
# The workloads a fix can change.
FIXABLE_KINDS = frozenset({"Deployment", "StatefulSet", "DaemonSet"})
# Reported under their own name, not as a pod of theirs: failed jobs and almost full volumes (agent 1.19.0+), Services
# without pods (1.26.0+), routes to a missing Service (1.27.0+), and certificates that expire (1.28.0+).
_THINGS = frozenset({"Job", "CronJob", "PersistentVolumeClaim", "Service", "Ingress", "HTTPRoute", "GRPCRoute", "Certificate", "Gateway"})
_MAX_LENGTH = 253  # the longest name Kubernetes accepts


def make_owner(kind: Any, name: Any) -> Optional[Owner]:
    """(kind, name) as reported, or None when the kind is missing or isn't text."""
    if not isinstance(kind, str):
        return None
    return kind[:_MAX_LENGTH], (name if isinstance(name, str) else "")[:_MAX_LENGTH]


def owner_of(item: Any) -> Optional[Owner]:
    """The owner of an issue (a dict), an incident or a fix; None when unknown."""
    if item is None:
        return None
    if isinstance(item, dict):
        return make_owner(item.get("owner_kind"), item.get("owner_name"))
    return make_owner(getattr(item, "owner_kind", None), getattr(item, "owner_name", None))


def remember_owner(row: Any, owner: Optional[Owner]) -> None:
    """Keeps `owner` on an incident or a fix; an unknown owner replaces nothing."""
    if owner is not None and owner_of(row) != owner:
        row.owner_kind, row.owner_name = owner


def reported_owner(cluster: Optional[ClusterDB], namespace: Optional[str], pod_name: Optional[str]) -> Optional[Owner]:
    """The pod's owner in the cluster's last report; None when the report doesn't list the pod or name its owner."""
    if cluster is None or not cluster.raw_telemetry_json or not pod_name:
        return None
    try:
        telemetry = json.loads(cluster.raw_telemetry_json)
    except (ValueError, TypeError):
        return None
    if not isinstance(telemetry, dict):
        return None
    for listed in (telemetry.get("issues"), telemetry.get("workloads")):
        for pod in listed if isinstance(listed, list) else []:
            if not isinstance(pod, dict) or pod.get("pod_name") != pod_name:
                continue
            if (pod.get("namespace") or "default") == (namespace or "default"):
                return owner_of(pod)
    return None


def _is_the_thing(name: str, owner: Optional[Owner]) -> bool:
    """Whether `name` is the job, volume, Service or route itself, not a pod of it."""
    return owner is not None and owner[0] in _THINGS and owner[1] == name


def same_workload(
    pod_a: Optional[str], pod_b: Optional[str], owner_a: Optional[Owner] = None, owner_b: Optional[Owner] = None
) -> bool:
    """True for the same pod, or two pods of the same workload in one namespace (a fix replaces every pod of it)."""
    if not pod_a or not pod_b:
        return False
    if _is_the_thing(pod_a, owner_a) or _is_the_thing(pod_b, owner_b):
        # By the whole name: the volumes data-db-0 and data-db-1 are two.
        return pod_a == pod_b and (owner_a is None or owner_b is None or owner_a == owner_b)
    if pod_a == pod_b:
        return True
    if owner_a is not None and owner_b is not None:
        if owner_a[0] != owner_b[0] or not owner_a[0]:
            return False  # different kinds, or two pods that no controller owns
        if owner_a[0] in FIXABLE_KINDS or owner_a[1] == owner_b[1]:
            return owner_a[1] == owner_b[1]
        # Owners that change with each version or run (an Argo Rollout's ReplicaSets, a CronJob's Jobs): by name.
    return infer_deployment_name(pod_a) == infer_deployment_name(pod_b)


# A Deployment's pod is named <deployment>-<version>-<5 characters>, and the same version always gets the same middle part.
_VERSION = re.compile(r"[a-z0-9]{5,10}")
_CUT_AT = 58  # Kubernetes cuts the part before the last dash here, so the version may be missing from a longer name


def same_version(pod_a: Optional[str], pod_b: Optional[str], owner_a: Optional[Owner], owner_b: Optional[Owner]) -> bool:
    """Whether two different pods certainly run the same version of one Deployment. False also when that can't be told:
    an owner nobody reported, another kind of workload, or a name too long to contain the version."""
    if not pod_a or not pod_b or pod_a == pod_b or owner_a is None or owner_a != owner_b or owner_a[0] != "Deployment":
        return False
    version = pod_a.rpartition("-")[0]
    start = f"{owner_a[1]}-"
    if version != pod_b.rpartition("-")[0] or len(version) >= _CUT_AT or not version.startswith(start):
        return False
    return _VERSION.fullmatch(version[len(start):]) is not None


def workload_of(pod_name: str, owner: Optional[Owner] = None) -> Optional[Owner]:
    """The workload a fix on this pod changes; a Deployment named after the pod when the owner isn't known, and None
    when the owner is known and no fix can change it."""
    if owner is None:
        return ("Deployment", infer_deployment_name(pod_name)) if pod_name else None
    return owner if owner[0] in FIXABLE_KINDS and owner[1] else None


def workload_revisions(reported: Optional[Iterable[Any]]) -> dict[tuple[str, str, str], str]:
    """(kind, namespace, name) -> version, from the agent's `deployments` and `workload_revisions` lists. An entry
    without a kind is a Deployment."""
    out: dict[tuple[str, str, str], str] = {}
    for entry in reported or []:
        if not isinstance(entry, dict):
            continue
        name, revision = entry.get("name"), entry.get("revision")
        if name and revision not in (None, ""):
            out[(str(entry.get("kind") or "Deployment"), str(entry.get("namespace") or "default"), str(name))] = str(revision)
    return out
