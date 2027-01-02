"""Roadmap item 13, part A: the agent's root check catches containers that may run as root, and every check is
labelled with the standard it really comes from (none of them is a CIS Benchmark control)."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.agent.push_agent import (
    MAX_SECURITY_FINDINGS,
    _extract_pod_security_findings,
    collect_cluster_telemetry,
    most_severe_findings,
)
from app.services.security_audit import BEST_PRACTICE, PSS_BASELINE, PSS_RESTRICTED, classify_check, run_cluster_security_audit

SAFE_IMAGE = "registry.example/app:1.2.3"
LIMITS = {"limits": {"cpu": "500m", "memory": "256Mi"}}


def _container(name="app", security_context=None, **extra):
    c = {"name": name, "image": SAFE_IMAGE, "resources": LIMITS, **extra}
    if security_context is not None:
        c["securityContext"] = security_context
    return c


def _root_findings(spec):
    return [
        f for f in _extract_pod_security_findings("p", "ns", spec, spec.get("containers", []))
        if f["check_id"] == "PSS-RUN-AS-NON-ROOT"
    ]


@pytest.mark.parametrize(
    "pod_sc, container_sc, expected",
    [
        # Neither setting: runs as the image's user, often root. Missed before item 13.
        (None, None, "MEDIUM"),
        ({}, {}, "MEDIUM"),
        # Explicit root.
        (None, {"runAsUser": 0}, "HIGH"),
        ({"runAsUser": 0}, None, "HIGH"),
        # runAsNonRoot: false alone allows root but doesn't force it: the image decides.
        (None, {"runAsNonRoot": False}, "MEDIUM"),
        # Safe: Kubernetes refuses to start the container as root, or it runs as a non-zero UID.
        (None, {"runAsNonRoot": True}, None),
        ({"runAsNonRoot": True}, None, None),
        (None, {"runAsUser": 1000}, None),
        ({"runAsUser": 1000}, None, None),
        # The container's setting wins over the pod's, both ways.
        ({"runAsNonRoot": True}, {"runAsNonRoot": False}, "MEDIUM"),
        ({"runAsUser": 1000}, {"runAsUser": 0}, "HIGH"),
        ({"runAsUser": 0}, {"runAsUser": 1000}, None),
        ({"runAsUser": 0, "runAsNonRoot": True}, {"runAsUser": 1000}, None),
    ],
)
def test_root_check(pod_sc, container_sc, expected):
    spec = {"containers": [_container(security_context=container_sc)]}
    if pod_sc is not None:
        spec["securityContext"] = pod_sc
    found = _root_findings(spec)
    assert [f["severity"] for f in found] == ([expected] if expected else [])
    for f in found:
        assert f["standard"] == PSS_RESTRICTED
        assert ("may run as root" in f["description"]) == (expected == "MEDIUM")


def test_windows_pods_are_not_given_the_linux_root_check():
    spec = {"os": {"name": "windows"}, "containers": [_container()]}
    assert _root_findings(spec) == []


def test_every_check_names_its_standard_and_none_claims_cis():
    spec = {
        "hostNetwork": True,
        "hostPID": True,
        "containers": [{"name": "api", "image": "nginx:latest", "securityContext": {"privileged": True, "runAsUser": 0}}],
    }
    findings = _extract_pod_security_findings("p", "ns", spec, spec["containers"])
    assert {f["check_id"]: f["standard"] for f in findings} == {
        "PSS-HOST-NET": PSS_BASELINE,
        "PSS-HOST-PID": PSS_BASELINE,
        "PSS-PRIVILEGED": PSS_BASELINE,
        "PSS-RUN-AS-NON-ROOT": PSS_RESTRICTED,
        "ZQ-RESOURCE-LIMITS": BEST_PRACTICE,
        "ZQ-IMAGE-TAG": BEST_PRACTICE,
    }
    assert "CIS" not in json.dumps(findings)


def _pod(name, containers, init_containers=None):
    spec = {"containers": containers}
    if init_containers:
        spec["initContainers"] = init_containers
    return {"metadata": {"name": name, "namespace": "prod"}, "spec": spec, "status": {"phase": "Running", "containerStatuses": []}}


def _telemetry(pods):
    nodes = {"items": [{"metadata": {"name": "n1"}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}]}
    with (
        patch("app.agent.push_agent.run_kubectl_json", side_effect=[nodes, {"items": pods}, {"items": []}, {"items": []}, {"items": []}, *[{"items": []}] * 5]),
        patch("app.agent.push_agent.fetch_pod_metrics", return_value={}),
    ):
        return collect_cluster_telemetry("c1")


def test_init_containers_are_checked():
    safe = {"runAsNonRoot": True}
    pod = _pod(
        "migrator",
        [_container(security_context=safe)],
        init_containers=[_container("setup", security_context={"privileged": True, "runAsNonRoot": True})],
    )
    findings = _telemetry([pod])["security_findings"]
    assert [(f["container_name"], f["check_id"]) for f in findings] == [("setup", "PSS-PRIVILEGED")]


def test_the_cap_keeps_the_most_severe_findings():
    # Many pods that may run as root (MEDIUM) come first; the one privileged pod comes last.
    pods = [_pod(f"web-{i}", [_container()]) for i in range(MAX_SECURITY_FINDINGS + 10)]
    pods.append(_pod("priv", [_container(security_context={"privileged": True, "runAsNonRoot": True})]))
    findings = _telemetry(pods)["security_findings"]
    assert len(findings) == MAX_SECURITY_FINDINGS
    assert findings[0]["pod_name"] == "priv" and findings[0]["severity"] == "CRITICAL"


def test_most_severe_findings_keeps_order_within_a_severity():
    findings = [{"id": i, "severity": s} for i, s in enumerate(["MEDIUM", "HIGH", "MEDIUM", "CRITICAL", "HIGH", "odd"])]
    assert [f["id"] for f in most_severe_findings(findings, limit=5)] == [3, 1, 4, 0, 2]


# --- The server's report ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sent, shown",
    [
        # Ids sent by agents before 1.8.0, two of which claimed CIS Benchmark sections.
        ("CIS-5.2.1", ("PSS-PRIVILEGED", PSS_BASELINE)),
        ("CIS-5.2.6", ("PSS-RUN-AS-NON-ROOT", PSS_RESTRICTED)),
        ("CIS-5.1", ("ZQ-RESOURCE-LIMITS", BEST_PRACTICE)),
        ("PSS-IMG-TAG", ("ZQ-IMAGE-TAG", BEST_PRACTICE)),
        # Current ids.
        ("PSS-HOST-NET", ("PSS-HOST-NET", PSS_BASELINE)),
        ("ZQ-IMAGE-TAG", ("ZQ-IMAGE-TAG", BEST_PRACTICE)),
        ("TRIVY_CVE", ("TRIVY_CVE", "Trivy image scan")),
        # Unknown or missing: never shown as a standard it isn't.
        ("SOMETHING-NEW", ("SOMETHING-NEW", BEST_PRACTICE)),
        (None, ("UNKNOWN", BEST_PRACTICE)),
    ],
)
def test_report_shows_the_real_id_and_standard(sent, shown):
    assert classify_check(sent) == shown


def test_report_from_an_older_agent_claims_no_cis():
    raw = {
        "security_findings": [
            {"pod_name": "api", "namespace": "prod", "severity": "HIGH", "check_id": "CIS-5.2.6", "category": "Root User Execution"},
            {"pod_name": "api", "namespace": "prod", "severity": "MEDIUM", "check_id": "CIS-5.1", "category": "Missing Resource Limits"},
        ]
    }
    cluster = SimpleNamespace(name="old-agent", total_pods=1, issues=[], raw_telemetry_json=json.dumps(raw))
    report = run_cluster_security_audit([cluster])
    assert [(f["check_id"], f["standard"]) for f in report["findings"]] == [
        ("PSS-RUN-AS-NON-ROOT", PSS_RESTRICTED),
        ("ZQ-RESOURCE-LIMITS", BEST_PRACTICE),
    ]
    assert report["findings"][0]["title"] == "Root User Execution on api"
    assert "CIS" not in json.dumps(report)
