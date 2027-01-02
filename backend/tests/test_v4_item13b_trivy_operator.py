"""Issue #75, item 13 part B: the agent reads Trivy Operator's vulnerability, configuration audit and compliance
reports in the customer's cluster, the server validates them, and the audit shows each with its real scanner or
framework."""

import json
import math
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agent import push_agent
from app.agent.push_agent import (
    MAX_TRIVY_FAILED_CHECKS,
    MAX_TRIVY_IMAGES,
    collect_trivy_operator_reports,
    read_trivy_operator_resource,
    summarize_compliance_reports,
    summarize_config_audit_reports,
    summarize_vulnerability_reports,
    trivy_operator_interval,
)
from app.api.telemetry_routes import TelemetryPushPayload
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.main import app
from app.services.security_audit import run_cluster_security_audit
from app.services.trivy_operator import TRIVY_CONFIG_AUDIT, TRIVY_VULNERABILITY_SCAN, TrivyOperatorSummary
from tests.db_cleanup import purge_clusters

client = TestClient(app)
REPO = Path(__file__).resolve().parents[2]


# --- Trivy Operator's resources, as it writes them -----------------------------------------------------------------


def _labels(kind="Deployment", name="api", ns="prod", container=None):
    labels = {
        "trivy-operator.resource.kind": kind,
        "trivy-operator.resource.name": name,
        "trivy-operator.resource.namespace": ns,
    }
    if container:
        labels["trivy-operator.container.name"] = container
    return labels


def _vuln_report(name="api", critical=0, high=0, medium=0, low=0, vulns=(), repo="library/nginx", tag="1.25"):
    return {
        "metadata": {"name": f"replicaset-{name}", "namespace": "prod", "labels": _labels(name=name, container="app")},
        "report": {
            "registry": {"server": "index.docker.io"},
            "artifact": {"repository": repo, "tag": tag},
            "summary": {"criticalCount": critical, "highCount": high, "mediumCount": medium, "lowCount": low, "unknownCount": 0},
            "vulnerabilities": list(vulns),
        },
    }


def _cve(cve_id, severity, score=5.0, fixed="1.2.3"):
    return {
        "vulnerabilityID": cve_id,
        "resource": "openssl",
        "installedVersion": "1.1.1",
        "fixedVersion": fixed,
        "severity": severity,
        "title": f"{cve_id} title",
        "primaryLink": f"https://avd.aquasec.com/nvd/{cve_id.lower()}",
        "score": score,
    }


def _audit_report(name="api", checks=()):
    return {"metadata": {"name": f"replicaset-{name}", "namespace": "prod", "labels": _labels(name=name)}, "report": {"checks": list(checks)}}


def _check(check_id, severity, success=False, **extra):
    return {"checkID": check_id, "title": f"{check_id} title", "category": "Kubernetes Security Check", "severity": severity,
            "success": success, "messages": [f"{check_id} failed"], **extra}


def _compliance(spec_id="k8s-cis-1.23", title="CIS Kubernetes Benchmarks v1.23", version="1.23", counts_key="totalCounts"):
    return {
        "metadata": {"name": spec_id},
        "spec": {"compliance": {"id": spec_id, "title": title, "version": version}, "reportType": "summary"},
        "status": {
            counts_key: {"passCount": 40, "failCount": 3},
            "summaryReport": {
                "controlCheck": [
                    {"id": "5.2.2", "name": "Minimize the admission of privileged containers", "severity": "HIGH", "totalFail": 2},
                    {"id": "5.7.3", "name": "Apply Security Context", "severity": "LOW", "totalFail": 7},
                    {"id": "1.1.1", "name": "API server pod spec permissions", "severity": "CRITICAL", "totalFail": 0},
                    {"id": "5.1.1", "name": "Restrict cluster-admin", "severity": "CRITICAL", "totalFail": 1},
                ]
            },
        },
    }


# --- Reading the resources -----------------------------------------------------------------------------------------


def _done(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


GROUP = json.dumps({"kind": "APIGroup", "preferredVersion": {"groupVersion": "aquasecurity.github.io/v1alpha1", "version": "v1alpha1"}})


def _api(pages):
    """A fake `kubectl get --raw`: the API group, then `pages` (path prefix -> list of page dicts) in order."""
    calls = []

    def kubectl(args, timeout=15):
        assert args[:2] == ["get", "--raw"] and timeout <= 30
        path = args[2]
        calls.append(path)
        if path == "/apis/aquasecurity.github.io":
            return _done(0, stdout=GROUP)
        for prefix, queue in pages.items():
            if path.startswith(prefix):
                return _done(0, stdout=json.dumps(queue.pop(0)))
        return _done(1, stderr="Error from server (NotFound): the server could not find the requested resource")

    return kubectl, calls


@pytest.mark.parametrize(
    "stderr, status",
    [
        ("Error from server (NotFound): the server could not find the requested resource", "not_installed"),
        ('Error from server (Forbidden): vulnerabilityreports.aquasecurity.github.io is forbidden: User "x" cannot list', "forbidden"),
        ("Unable to connect to the server: dial tcp: i/o timeout", "error"),
    ],
)
def test_a_failed_read_says_why(stderr, status):
    def kubectl(args, timeout=15):
        if args[2] == "/apis/aquasecurity.github.io":
            return _done(0, stdout=GROUP)
        return _done(1, stderr=stderr)

    with patch.object(push_agent, "_kubectl", side_effect=kubectl):
        assert read_trivy_operator_resource("vulnerabilityreports") == ([], status)


def test_without_the_api_group_trivy_operator_is_not_installed():
    missing = _done(1, stderr="Error from server (NotFound): the server could not find the requested resource")
    with patch.object(push_agent, "_kubectl", return_value=missing) as kubectl:
        assert read_trivy_operator_resource("vulnerabilityreports") == ([], "not_installed")
    assert kubectl.call_count == 1


def test_a_read_that_times_out_or_cannot_run_is_an_error():
    with patch.object(push_agent, "_kubectl", side_effect=subprocess.TimeoutExpired("kubectl", 30)):
        assert read_trivy_operator_resource("configauditreports") == ([], "error")
    with patch.object(push_agent, "_kubectl", side_effect=FileNotFoundError("kubectl")):
        assert read_trivy_operator_resource("configauditreports") == ([], "error")


def test_unreadable_output_is_an_error():
    def kubectl(args, timeout=15):
        return _done(0, stdout=GROUP if args[2] == "/apis/aquasecurity.github.io" else "not json")

    with patch.object(push_agent, "_kubectl", side_effect=kubectl):
        assert read_trivy_operator_resource("vulnerabilityreports") == ([], "error")


def test_reports_are_read_a_page_at_a_time_in_the_preferred_version():
    pages = {
        "/apis/aquasecurity.github.io/v1alpha1/configauditreports?": [
            {"items": [_audit_report("a", [_check("KSV001", "HIGH"), _check("KSV002", "LOW", success=True)])], "metadata": {"continue": "tok/1+="}},
            {"items": [_audit_report("b"), "junk"], "metadata": {}},
        ]
    }
    kubectl, calls = _api(pages)
    with patch.object(push_agent, "_kubectl", side_effect=kubectl):
        items, status = read_trivy_operator_resource("configauditreports")
    assert status == "ok"
    assert [i["metadata"]["name"] for i in items] == ["replicaset-a", "replicaset-b"]
    assert calls[1] == "/apis/aquasecurity.github.io/v1alpha1/configauditreports?limit=20"
    # The continue token is passed back encoded.
    assert calls[2] == "/apis/aquasecurity.github.io/v1alpha1/configauditreports?limit=20&continue=tok%2F1%2B%3D"


def test_each_report_keeps_only_what_the_summary_uses():
    cves = [{"vulnerabilityID": f"CVE-{i}", "severity": "LOW", "score": i, "description": "x" * 1000} for i in range(40)]
    cves.append({"vulnerabilityID": "CVE-WORST", "severity": "CRITICAL", "score": 9.8})
    vuln = {
        "metadata": {"name": "r", "namespace": "shop", "labels": {"trivy-operator.container.name": "api"}},
        "report": {"artifact": {"repository": "shop/api", "tag": "1"}, "registry": {"server": "ghcr.io"},
                   "summary": {"criticalCount": 1, "lowCount": 40}, "vulnerabilities": cves, "os": {"family": "debian"}},
    }
    compliance = {**_compliance(), "status": {**_compliance()["status"], "detailReport": {"results": [{"big": "x" * 5000}]}}}
    pages = {
        "/apis/aquasecurity.github.io/v1alpha1/vulnerabilityreports?": [{"items": [vuln]}],
        "/apis/aquasecurity.github.io/v1alpha1/configauditreports?": [{"items": [_audit_report("a", [_check("KSV001", "HIGH"), _check("KSV002", "LOW", success=True)])]}],
        "/apis/aquasecurity.github.io/v1alpha1/clustercompliancereports?": [{"items": [compliance]}],
    }
    kubectl, _ = _api(pages)
    with patch.object(push_agent, "_kubectl", side_effect=kubectl):
        [slim_vuln], _ = read_trivy_operator_resource("vulnerabilityreports")
        [slim_audit], _ = read_trivy_operator_resource("configauditreports")
        [slim_compliance], _ = read_trivy_operator_resource("clustercompliancereports")
    kept = slim_vuln["report"]["vulnerabilities"]
    assert len(kept) == push_agent.MAX_TRIVY_CVES_PER_IMAGE and kept[0]["vulnerabilityID"] == "CVE-WORST"
    assert "os" not in slim_vuln["report"]
    assert all(c["success"] is False for c in slim_audit["report"]["checks"])
    assert "detailReport" not in slim_compliance["status"]
    # The summaries read from the trimmed reports are the same as from the full ones.
    assert summarize_vulnerability_reports([slim_vuln]) == summarize_vulnerability_reports([vuln])
    assert summarize_compliance_reports([slim_compliance]) == summarize_compliance_reports([compliance])


def test_a_read_that_never_ends_is_dropped():
    endless = {"items": [], "metadata": {"continue": "more"}}

    def kubectl(args, timeout=15):
        return _done(0, stdout=GROUP if args[2] == "/apis/aquasecurity.github.io" else json.dumps(endless))

    with patch.object(push_agent, "_kubectl", side_effect=kubectl), patch.object(push_agent, "TRIVY_MAX_PAGES", 3):
        assert read_trivy_operator_resource("vulnerabilityreports") == ([], "error")


# --- Summaries -----------------------------------------------------------------------------------------------------


def test_vulnerabilities_are_totalled_and_the_worst_images_and_cves_come_first():
    items = [
        _vuln_report("web", medium=2, low=1, vulns=[_cve("CVE-3", "MEDIUM")]),
        _vuln_report("api", critical=1, high=1, vulns=[_cve("CVE-2", "HIGH", 9.0), _cve("CVE-1", "CRITICAL", 7.0)] + [
            _cve(f"CVE-L{i}", "LOW") for i in range(6)
        ]),
    ]
    summary = summarize_vulnerability_reports(items)
    assert summary["reports"] == 2
    assert summary["totals"] == {"critical": 1, "high": 1, "medium": 2, "low": 1, "unknown": 0}
    api = summary["images"][0]
    assert (api["resource_name"], api["resource_kind"], api["namespace"], api["container"]) == ("api", "Deployment", "prod", "app")
    assert api["image"] == "index.docker.io/library/nginx:1.25"
    assert [v["id"] for v in api["vulnerabilities"]] == ["CVE-1", "CVE-2", "CVE-L0", "CVE-L1", "CVE-L2"]
    assert api["vulnerabilities"][0]["fixed_version"] == "1.2.3"


def test_vulnerable_images_are_capped_and_the_totals_still_count_every_one():
    items = [_vuln_report(f"w{i}", low=1) for i in range(MAX_TRIVY_IMAGES + 5)] + [_vuln_report("bad", critical=3)]
    summary = summarize_vulnerability_reports(items)
    assert len(summary["images"]) == MAX_TRIVY_IMAGES
    assert summary["images"][0]["resource_name"] == "bad"
    assert summary["totals"]["low"] == MAX_TRIVY_IMAGES + 5


def test_only_failed_config_checks_are_sent_most_severe_first_and_capped():
    passing = [_check("KSV001", "CRITICAL", success=True)]
    failing = [_check(f"KSV1{i:02d}", "LOW") for i in range(MAX_TRIVY_FAILED_CHECKS)]
    items = [_audit_report("api", passing + failing), _audit_report("db", [_check("KSV017", "HIGH", remediation="Drop privileged")])]
    summary = summarize_config_audit_reports(items)
    assert summary["reports"] == 2
    assert summary["failed_total"] == MAX_TRIVY_FAILED_CHECKS + 1
    assert len(summary["failed_checks"]) == MAX_TRIVY_FAILED_CHECKS
    first = summary["failed_checks"][0]
    assert (first["check_id"], first["severity"], first["resource_name"], first["remediation"]) == ("KSV017", "HIGH", "db", "Drop privileged")
    assert "KSV001" not in {c["check_id"] for c in summary["failed_checks"]}


@pytest.mark.parametrize("counts_key", ["totalCounts", "summary"])
def test_compliance_keeps_the_framework_name_and_only_failing_controls(counts_key):
    report = summarize_compliance_reports([_compliance(counts_key=counts_key)])["reports"][0]
    assert (report["framework_id"], report["title"], report["version"]) == ("k8s-cis-1.23", "CIS Kubernetes Benchmarks v1.23", "1.23")
    assert (report["pass_count"], report["fail_count"]) == (40, 3)
    assert [c["id"] for c in report["failed_controls"]] == ["5.1.1", "5.2.2", "5.7.3"]


def test_long_and_odd_values_are_cut_to_size():
    vuln = _cve("CVE-9", "weird", score="n/a")
    vuln["title"] = "x" * 5000
    summary = summarize_vulnerability_reports([_vuln_report(critical="lots", vulns=[vuln, _cve("CVE-8", "LOW", score=None)])])
    image = summary["images"][0]
    assert image["critical"] == 0
    odd = {v["id"]: v for v in image["vulnerabilities"]}["CVE-9"]
    assert odd["severity"] == "UNKNOWN"
    assert len(odd["title"]) == push_agent.MAX_TRIVY_TEXT
    assert [v["id"] for v in image["vulnerabilities"]] == ["CVE-8", "CVE-9"]  # LOW before UNKNOWN


# --- Reading every few minutes -------------------------------------------------------------------------------------


@pytest.mark.parametrize("raw, expected", [("300", 300), ("5", 60), ("99999", 3600), ("soon", 300)])
def test_the_read_interval_is_bounded(monkeypatch, raw, expected):
    monkeypatch.setenv("TRIVY_OPERATOR_INTERVAL", raw)
    assert trivy_operator_interval() == expected


def test_reports_are_read_again_only_after_the_interval(monkeypatch):
    calls = []

    def fake_read(plural):
        calls.append(plural)
        return ([_compliance()] if plural == "clustercompliancereports" else []), "ok"

    monkeypatch.setattr(push_agent, "read_trivy_operator_resource", fake_read)
    first = collect_trivy_operator_reports(now=1000.0)
    assert calls == ["vulnerabilityreports", "configauditreports", "clustercompliancereports"]
    assert collect_trivy_operator_reports(now=1299.0) is first
    assert len(calls) == 3
    collect_trivy_operator_reports(now=1300.0)
    assert len(calls) == 6
    assert first["compliance"]["status"] == "ok"
    assert first["compliance"]["reports"][0]["title"] == "CIS Kubernetes Benchmarks v1.23"


def test_without_trivy_operator_every_part_says_not_installed():
    # The conftest reader stands for a cluster without Trivy Operator's resources.
    summary = collect_trivy_operator_reports(now=5.0)
    assert {summary[k]["status"] for k in ("vulnerabilities", "config_audit", "compliance")} == {"not_installed"}


def _agent_summary():
    return {
        "collected_at": "2026-12-13T10:00:00+00:00",
        "vulnerabilities": {"status": "ok", **summarize_vulnerability_reports([
            _vuln_report("api", critical=1, high=2, vulns=[_cve("CVE-1", "CRITICAL"), _cve("CVE-2", "HIGH", fixed="")]),
            _vuln_report("clean"),
        ])},
        "config_audit": {"status": "ok", **summarize_config_audit_reports([
            _audit_report("api", [_check("KSV012", "MEDIUM"), _check("KSV020", "LOW"), _check("KSV999", "UNKNOWN")]),
        ])},
        "compliance": {"status": "ok", **summarize_compliance_reports([
            _compliance(),
            _compliance("k8s-nsa-1.0", "National Security Agency - Kubernetes Hardening Guidance v1.0", "1.0"),
        ])},
    }


def test_the_agents_summary_passes_the_servers_validation():
    TelemetryPushPayload.model_validate({"cluster_name": "c1", "trivy_operator": _agent_summary()})


def test_the_agent_sends_the_summary_with_each_push():
    nodes = {"items": [{"metadata": {"name": "n1"}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}]}
    with (
        patch("app.agent.push_agent.run_kubectl_json", side_effect=[nodes, {"items": []}, {"items": []}, {"items": []}, {"items": []}, *[{"items": []}] * 3]),
        patch("app.agent.push_agent.fetch_pod_metrics", return_value={}),
    ):
        telemetry = push_agent.collect_cluster_telemetry("c1")
    assert telemetry["agent_version"] == "1.27.0"
    assert telemetry["trivy_operator"]["vulnerabilities"]["status"] == "not_installed"


# --- The server's validation ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s["vulnerabilities"].update(images=[s["vulnerabilities"]["images"][0]] * 51),
        lambda s: s["config_audit"].update(failed_checks=[s["config_audit"]["failed_checks"][0]] * 201),
        lambda s: s["compliance"].update(reports=[s["compliance"]["reports"][0]] * 11),
        lambda s: s["vulnerabilities"]["images"][0].update(vulnerabilities=[s["vulnerabilities"]["images"][0]["vulnerabilities"][0]] * 6),
        lambda s: s["config_audit"]["failed_checks"][0].update(severity="SEVERE"),
        lambda s: s["vulnerabilities"].update(status="maybe"),
        lambda s: s["vulnerabilities"]["totals"].update(critical=-1),
        lambda s: s["config_audit"]["failed_checks"][0].update(message="x" * 501),
    ],
)
def test_the_server_refuses_a_summary_out_of_bounds(mutate):
    summary = _agent_summary()
    mutate(summary)
    with pytest.raises(ValidationError):
        TrivyOperatorSummary.model_validate(summary)


@pytest.mark.parametrize("link", ["javascript:alert(1)", "data:text/html,x", "//evil.example", ""])
def test_only_web_links_are_kept(link):
    summary = _agent_summary()
    summary["vulnerabilities"]["images"][0]["vulnerabilities"][0]["link"] = link
    parsed = TrivyOperatorSummary.model_validate(summary)
    assert parsed.vulnerabilities.images[0].vulnerabilities[0].link == ""


# --- The audit -----------------------------------------------------------------------------------------------------


def _cluster(name="prod-cluster", trivy=None, is_mock=False):
    raw = {"security_findings": []}
    if trivy is not None:
        raw["trivy_operator"] = trivy
    return SimpleNamespace(name=name, raw_telemetry_json=json.dumps(raw), issues=[], total_pods=4, is_mock=is_mock)


def test_the_audit_shows_trivy_operator_results_under_their_own_scanner():
    audit = run_cluster_security_audit([_cluster(trivy=_agent_summary())])
    by_check = {f["check_id"]: f for f in audit["findings"]}

    image = by_check["TRIVY_OPERATOR_VULNERABILITIES"]
    assert (image["standard"], image["severity"], image["resource"]) == (TRIVY_VULNERABILITY_SCAN, "CRITICAL", "deployment/api")
    assert image["title"] == "index.docker.io/library/nginx:1.25 has 1 critical, 2 high vulnerabilities"
    assert "CVE-2 (HIGH)" in image["description"] and "no fix yet" in image["description"]
    assert image["remediation"] == "Rebuild the image with openssl 1.2.3"
    assert image["references"] == ["https://avd.aquasec.com/nvd/cve-1", "https://avd.aquasec.com/nvd/cve-2"]
    assert sum(1 for f in audit["findings"] if f["check_id"] == "TRIVY_OPERATOR_VULNERABILITIES") == 1  # the clean image isn't one

    ksv = by_check["KSV012"]
    assert (ksv["standard"], ksv["severity"], ksv["title"]) == (TRIVY_CONFIG_AUDIT, "MEDIUM", "KSV012 title on deployment/api")
    assert by_check["KSV999"]["severity"] == "LOW"
    assert all("CIS" not in f["standard"] for f in audit["findings"])

    assert audit["low_severity_count"] == 2
    assert audit["scanner_mode"] == "PSS_RBAC_AND_TRIVY"
    # One critical (10), one medium (2) and two low (0.5 each) checks, each on one resource.
    assert audit["security_score"] == round(100 * math.exp(-(10 + 2 + 0.5 + 0.5) / 100)) == 88


def test_the_audit_lists_each_compliance_framework_by_its_name():
    audit = run_cluster_security_audit([_cluster(trivy=_agent_summary())])
    frameworks = {c["framework"]: c for c in audit["compliance"]}
    assert set(frameworks) == {"CIS Kubernetes Benchmarks v1.23", "National Security Agency - Kubernetes Hardening Guidance v1.0"}
    cis = frameworks["CIS Kubernetes Benchmarks v1.23"]
    assert (cis["cluster_name"], cis["pass_count"], cis["fail_count"]) == ("prod-cluster", 40, 3)
    assert [c["id"] for c in cis["failed_controls"]] == ["5.1.1", "5.2.2", "5.7.3"]


def test_the_audit_says_when_trivy_operator_is_missing_or_the_agent_is_old():
    missing = {k: {"status": "not_installed"} for k in ("vulnerabilities", "config_audit", "compliance")}
    audit = run_cluster_security_audit([_cluster("new", trivy=missing), _cluster("old"), _cluster("demo", is_mock=True)])
    status = {t["cluster_name"]: t for t in audit["trivy_operator"]}
    assert status["new"]["reported"] is True and status["new"]["vulnerabilities"] == "not_installed"
    assert status["old"] == {"cluster_name": "old", "reported": False}
    assert "demo" not in status  # it has no agent that could be old
    assert audit["compliance"] == [] and audit["scanner_mode"] == "PSS_AND_RBAC_POSTURE"


def test_a_stored_summary_that_no_longer_validates_is_ignored():
    bad = _agent_summary()
    bad["config_audit"]["failed_checks"][0]["severity"] = "SEVERE"
    audit = run_cluster_security_audit([_cluster(trivy=bad)])
    assert audit["trivy_operator"] == [{"cluster_name": "prod-cluster", "reported": False}]
    assert not [f for f in audit["findings"] if "Trivy Operator" in f.get("standard", "")]


# --- End to end through the API ------------------------------------------------------------------------------------


@pytest.fixture
def cluster():
    reg = client.post("/api/v1/clusters", json={"name": f"item13b-{uuid.uuid4().hex[:6]}", "is_mock": True})
    assert reg.status_code == 200, reg.text
    data = reg.json()
    yield {"id": data["cluster_id"], "token": data["agent_token"], "name": reg.json().get("name")}
    with SessionLocal() as db:
        purge_clusters(db, data["cluster_id"])


def _push(cluster, trivy):
    payload = {"cluster_id": cluster["id"], "cluster_name": "item13b", "agent_version": "1.9.0", "issues": [], "trivy_operator": trivy}
    return client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": cluster["token"]})


def test_a_pushed_summary_is_stored_and_reaches_the_audit(cluster):
    res = _push(cluster, _agent_summary())
    assert res.status_code == 200, res.text
    with SessionLocal() as db:
        stored = json.loads(db.query(ClusterDB).filter(ClusterDB.id == cluster["id"]).first().raw_telemetry_json)
    assert stored["trivy_operator"]["compliance"]["reports"][0]["framework_id"] == "k8s-cis-1.23"

    audit = client.get("/api/v1/security-audit").json()
    assert any(f.get("check_id") == "KSV012" and f.get("standard") == TRIVY_CONFIG_AUDIT for f in audit["findings"])
    assert any(c["framework"] == "CIS Kubernetes Benchmarks v1.23" for c in audit["compliance"])


def test_a_push_with_a_summary_out_of_bounds_is_refused(cluster):
    summary = _agent_summary()
    summary["vulnerabilities"]["images"] = summary["vulnerabilities"]["images"] * 26
    assert _push(cluster, summary).status_code == 422


# --- The chart -----------------------------------------------------------------------------------------------------


def test_the_chart_lets_the_agent_only_read_trivy_operator_reports():
    rbac = (REPO / "charts" / "zelqora-agent" / "templates" / "rbac.yaml").read_text()
    rule = rbac.split('- apiGroups: ["aquasecurity.github.io"]', 1)[1].split("{{-", 1)[0]
    assert 'resources: ["vulnerabilityreports", "configauditreports", "clustercompliancereports"]' in rule
    assert 'verbs: ["get", "list"]' in rule
