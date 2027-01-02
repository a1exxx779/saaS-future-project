"""How an incident is matched to a failing pod: by namespace and pod name (roadmap item 26, part D).

Pod names repeat across namespaces (`redis-0` in team-a and team-b). Matched by name alone, both pods shared one
incident: one recovering left it open for the other, and the second never got an alert.
"""

from __future__ import annotations

import re
import shlex
from typing import Any, Optional

from sqlalchemy import and_, or_

from app.db.models import IncidentDB

# The issues that aren't a failing pod's (agent 1.19.0+), and what kubectl calls the thing their `pod_name` names.
# Routes: an Ingress or a Gateway API route that points to a missing Service or port (agent 1.27.0+).
ROUTES = {"IngressWithoutService": "ingress", "HTTPRouteWithoutService": "httproute", "GRPCRouteWithoutService": "grpcroute"}
# A certificate that expires (agent 1.28.0+): cert-manager's, or the one an Ingress or Gateway shows. Istio and Knative have a
# "gateway" and a "certificate" too, so kubectl needs the full names.
CERTIFICATES = {
    "CertificateNotRenewed": "certificates.cert-manager.io",
    "IngressCertificateExpires": "ingress",
    "GatewayCertificateExpires": "gateways.gateway.networking.k8s.io",
}
NOT_PODS = {"JobFailed": "job", "CronJobFailed": "cronjob", "VolumeAlmostFull": "pvc", "ServiceWithoutPods": "service", **ROUTES, **CERTIFICATES}


_WORDS = {
    "JobFailed": "Job", "CronJobFailed": "Scheduled job", "VolumeAlmostFull": "Volume", "ServiceWithoutPods": "Service",
    "IngressWithoutService": "Ingress", "HTTPRouteWithoutService": "HTTP route", "GRPCRouteWithoutService": "gRPC route",
    "CertificateNotRenewed": "Certificate", "IngressCertificateExpires": "Ingress", "GatewayCertificateExpires": "Gateway",
}


def what_fails(issue_type: Optional[str]) -> str:
    """What an issue is about, as the start of a sentence: "Pod", or for example "Job", "Volume" or "Ingress"."""
    return _WORDS.get(issue_type or "", "Pod")


def another_thing(issue_type: Optional[str], status: Optional[str]) -> bool:
    """Whether an open incident of this type is about something else than an issue with this status under the same name, such
    as a Service and its Ingress, or an Ingress and its certificate. Not when either may be a pod: an alert opens incidents
    with types of its own."""
    return issue_type in NOT_PODS and status in NOT_PODS and issue_type != status


_DIAGNOSIS = re.compile(r"\s*\[AI Root Cause: ([\s\S]*)\]\s*$")


def split_message(message: Optional[str]) -> tuple[str, Optional[str]]:
    """An incident's message and its likely cause, which is stored at the end of it: `Back-off [AI Root Cause: …]`."""
    text = message or ""
    found = _DIAGNOSIS.search(text)
    if not found:
        return text.strip(), None
    cause = found.group(1).strip()
    return text[: found.start()].strip(), cause if cause and cause != "None" else None


def look_command(issue_type: Optional[str], name: str, namespace: Optional[str]) -> str:
    """The kubectl command that shows what an issue is about. It changes nothing."""
    kind, ns = NOT_PODS.get(issue_type or "", "pod"), shlex.quote(namespace_of(namespace))
    return f"kubectl get cronjobs -n {ns}" if kind == "cronjob" else f"kubectl describe {kind} {shlex.quote(name)} -n {ns}"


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
