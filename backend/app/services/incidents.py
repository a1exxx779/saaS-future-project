"""How an incident is matched to a failing pod: by namespace and pod name (roadmap item 26, part D).

Pod names repeat across namespaces (`redis-0` in team-a and team-b). Matched by name alone, both pods shared one
incident: one recovering left it open for the other, and the second never got an alert.
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import and_, or_

from app.db.models import IncidentDB

# The issues that aren't a failing pod's (agent 1.19.0+), and what kubectl calls the thing their `pod_name` names.
NOT_PODS = {"JobFailed": "job", "CronJobFailed": "cronjob", "VolumeAlmostFull": "pvc"}


_WORDS = {"JobFailed": "Job", "CronJobFailed": "Scheduled job", "VolumeAlmostFull": "Volume"}


def what_fails(issue_type: Optional[str]) -> str:
    """What an issue is about, as the start of a sentence: "Pod", or "Job", "Scheduled job" or "Volume"."""
    return _WORDS.get(issue_type or "", "Pod")


_OWNER_WORDS = {"Job": "job", "CronJob": "scheduled job", "PersistentVolumeClaim": "volume"}


def what_is_fixed(owner_kind: Optional[str]) -> str:
    """What a fix acts on, in a sentence: "pod", or "job", "scheduled job" or "volume"."""
    return _OWNER_WORDS.get(owner_kind or "", "pod")


def namespace_of(namespace: Optional[str]) -> str:
    """The namespace an issue, incident or fix is in: "default" when none was recorded."""
    return namespace or "default"


def pod_key(namespace: Optional[str], pod_name: Optional[str]) -> tuple[str, Optional[str]]:
    """One failing pod: (namespace, pod name)."""
    return namespace_of(namespace), pod_name


def same_pod(namespace: Optional[str], pod_name: Optional[str]) -> Any:
    """SQL condition for the incidents of this pod. An incident recorded without a namespace counts as "default"."""
    ns = namespace_of(namespace)
    in_namespace = or_(IncidentDB.namespace == ns, IncidentDB.namespace.is_(None)) if ns == "default" else IncidentDB.namespace == ns
    return and_(IncidentDB.pod_name == pod_name, in_namespace)
