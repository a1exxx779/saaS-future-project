"""PR G-6: push agent coverage for the remote-remediation path (signature checks, kubectl
dispatch, fallbacks, rollout verification / auto-rollback, ACK delivery) and the kubectl
helpers it relies on. `subprocess.run` and `urllib.request.urlopen` are faked; nothing
here touches a real cluster or network.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from app.agent import push_agent as pa
from tests.action_keys import TEST_PUBLIC_KEY, signed
from tests.agent_fakes import FakeCluster

TOKEN = "zq_agent_token_for_tests"
PUSH_URL = "https://zelqora.example/api/v1/telemetry/push"
ACK_URL = "https://zelqora.example/api/v1/telemetry/remediation-ack"


def _proc(returncode: int = 0, stdout: str = "", stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


class FakeKubectl:
    """Records every command and answers by the first matching rule (substring of the joined argv)."""

    def __init__(self, rules: list[tuple[str, object]] | None = None, default=None):
        self.rules = rules or []
        self.default = default if default is not None else _proc(0, "ok")
        self.calls: list[list[str]] = []

    def __call__(self, cmd, *args, **kwargs):
        self.calls.append(list(cmd))
        joined = " ".join(cmd)
        for needle, result in self.rules:
            if needle in joined:
                if isinstance(result, BaseException):
                    raise result
                return result(cmd) if callable(result) else result
        return self.default

    def ran(self, needle: str) -> bool:
        return any(needle in " ".join(c) for c in self.calls)


class FakeUrlopen:
    def __init__(self, body: bytes = b"{}", fail: bool = False):
        self.body = body
        self.fail = fail
        self.requests: list = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        if self.fail:
            raise OSError("connection refused")
        body = self.body

        class _Resp:
            status = 200

            def read(self):
                return body

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return _Resp()

    def payloads(self) -> list[dict]:
        return [json.loads(r.data.decode("utf-8")) for r in self.requests]


def _signed(task: dict, token: str = TOKEN) -> dict:
    return signed(task, token)


@pytest.fixture
def kubectl(monkeypatch):
    fake = FakeKubectl()
    monkeypatch.setattr(pa.subprocess, "run", fake)
    return fake


@pytest.fixture
def urlopen(monkeypatch):
    fake = FakeUrlopen()
    monkeypatch.setattr(pa.urllib.request, "urlopen", fake)
    return fake


# --------------------------------------------------------------------------- signatures


def test_signature_roundtrip_and_tamper_detection():
    keys = pa.load_action_public_keys(TEST_PUBLIC_KEY)
    task = _signed({"action_id": "a1", "action_type": "restart", "namespace": "prod", "pod_name": "api-7b89f5d69-x92kl"})
    assert pa.verify_action_ed25519(task, f"  {TOKEN}  ", keys) is None  # token is stripped consistently
    assert pa.verify_action_ed25519({**task, "namespace": "kube-system"}, TOKEN, keys) is not None
    assert pa.verify_action_ed25519({**task, "action_type": "delete"}, TOKEN, keys) is not None
    assert pa.verify_action_ed25519(task, "other-token", keys) is not None
    assert pa.verify_action_ed25519({k: v for k, v in task.items() if k != "signature_ed25519"}, TOKEN, keys) is not None
    assert pa.verify_action_ed25519(task, "   ", keys) is not None


def test_unsigned_action_is_rejected_and_acked_without_running_kubectl(kubectl, urlopen):
    task = {"action_id": "a1", "action_type": "delete", "namespace": "prod", "pod_name": "api-abcde"}
    ack = pa.execute_and_verify_remediation(task, "c1", PUSH_URL, TOKEN, cluster_id="cl-1")
    assert ack["status"] == "FAILED" and ack["verified"] is False
    assert "not signed with a key this agent trusts" in ack["stderr"]
    assert kubectl.calls == []
    assert urlopen.requests[0].full_url == ACK_URL
    assert urlopen.requests[0].get_header("X-zelqora-agent-token") == TOKEN
    assert urlopen.payloads()[0]["cluster_id"] == "cl-1"


def test_forged_signature_without_token_is_rejected(kubectl):
    ack = pa.execute_and_verify_remediation({"action_id": "a1", "pod_name": "api", "signature": "deadbeef"}, "c1")
    assert ack["status"] == "FAILED"
    assert kubectl.calls == []


@pytest.mark.parametrize("pod,ns", [("--all", "default"), ("api", "-n=kube-system"), ("Bad_Name", "default"), ("", "default")])
def test_flag_injection_and_invalid_names_are_blocked(kubectl, urlopen, pod, ns):
    task = _signed({"action_id": "a2", "action_type": "delete", "namespace": ns, "pod_name": pod})
    ack = pa.execute_and_verify_remediation(task, "c1", PUSH_URL, TOKEN)
    assert ack["status"] == "FAILED"
    assert ack["stderr"].startswith("Security Guard:")
    assert kubectl.calls == []
    assert len(urlopen.requests) == 1


def test_validate_k8s_name_rules():
    assert pa.validate_k8s_name("  payment-api.v2 ") == "payment-api.v2"
    for bad in [None, "", "-x", "a" * 254, "UPPER", "has space", "ends-"]:
        with pytest.raises(ValueError):
            pa.validate_k8s_name(bad)


# --------------------------------------------------------------------------- dispatch
# Per-action behavior is covered in test_v4_agent_remediation.py; these check the signed task end to end.


@pytest.fixture
def cluster(monkeypatch):
    fake = FakeCluster()
    monkeypatch.setattr(pa.subprocess, "run", fake)
    return fake


def test_signed_restart_runs_on_the_owner_and_acks_the_verified_result(cluster, urlopen):
    pod = cluster.workload("payment-api")
    task = _signed({"action_id": "a3", "action_type": "restart", "namespace": "prod", "pod_name": pod})
    ack = pa.execute_and_verify_remediation(task, "c1", PUSH_URL, TOKEN)
    assert ack["status"] == "COMPLETED" and ack["verified"] is True and ack["rolled_back"] is False
    assert ack["executed_command"] == "kubectl rollout restart deployment/payment-api -n prod"
    sent = urlopen.payloads()[-1]
    assert urlopen.requests[-1].full_url == ACK_URL
    assert sent["status"] == "COMPLETED" and sent["verified"] is True and sent["pod_name"] == pod


def test_ack_delivery_failure_does_not_raise(cluster, monkeypatch):
    down = FakeUrlopen(fail=True)
    monkeypatch.setattr(pa.urllib.request, "urlopen", down)
    monkeypatch.setattr(pa.time, "sleep", lambda s: None)
    pod = cluster.workload("api")
    task = _signed({"action_id": "c4", "action_type": "restart", "namespace": "prod", "pod_name": pod})
    assert pa.execute_and_verify_remediation(task, "c1", PUSH_URL, TOKEN)["status"] == "COMPLETED"
    assert len(down.requests) == 1 + len(pa.ACK_RETRY_DELAYS)  # resent before giving up
    # Rejection ACKs swallow delivery errors too.
    assert pa.execute_and_verify_remediation({"action_id": "c5"}, "c1", PUSH_URL, TOKEN)["status"] == "FAILED"


class FlakyUrlopen(FakeUrlopen):
    """Fails with each of `errors` in turn (an HTTP status or None for a dropped connection), then succeeds."""

    def __init__(self, errors):
        super().__init__()
        self.errors = list(errors)

    def __call__(self, req, timeout=None):
        if self.errors:
            self.requests.append(req)
            code = self.errors.pop(0)
            if code is None:
                raise OSError("connection reset")
            raise pa.urllib.error.HTTPError(req.full_url, code, "error", {}, None)
        return super().__call__(req, timeout)


@pytest.mark.parametrize("errors", [[None], [503, None], [429]])
def test_a_lost_result_report_is_resent(monkeypatch, errors):
    sleeps = []
    fake = FlakyUrlopen(errors)
    monkeypatch.setattr(pa.urllib.request, "urlopen", fake)
    monkeypatch.setattr(pa.time, "sleep", sleeps.append)
    assert pa._post_remediation_ack(PUSH_URL, {"action_id": "r1", "status": "COMPLETED"}, TOKEN) is True
    assert len(fake.requests) == len(errors) + 1
    assert sleeps == list(pa.ACK_RETRY_DELAYS[: len(errors)])
    assert all(p == {"action_id": "r1", "status": "COMPLETED"} for p in fake.payloads())  # the same report


def test_a_refused_result_report_is_not_resent_and_is_logged(monkeypatch, caplog):
    fake = FlakyUrlopen([403])
    monkeypatch.setattr(pa.urllib.request, "urlopen", fake)
    monkeypatch.setattr(pa.time, "sleep", lambda s: None)
    with caplog.at_level("WARNING"):
        assert pa._post_remediation_ack(PUSH_URL, {"action_id": "r2"}, TOKEN) is False
    assert len(fake.requests) == 1
    assert "Could not report the result of action r2" in caplog.text and "HTTP 403" in caplog.text
    assert TOKEN not in caplog.text


# --------------------------------------------------------------------------- kubectl helpers


def test_run_kubectl_json(monkeypatch):
    monkeypatch.setattr(pa.subprocess, "run", FakeKubectl(default=_proc(0, '{"items": [1]}')))
    assert pa.run_kubectl_json(["get", "pods"]) == {"items": [1]}

    def boom(*a, **k):
        raise subprocess.CalledProcessError(1, "kubectl", stderr="forbidden\n")

    monkeypatch.setattr(pa.subprocess, "run", boom)
    # Not an empty list: reported as no pods, a failed list closed every incident (QA-025).
    with pytest.raises(pa.ClusterUnreadable, match="kubectl get pods failed: forbidden"):
        pa.run_kubectl_json(["get", "pods"])

    def missing(*a, **k):
        raise FileNotFoundError("kubectl")

    monkeypatch.setattr(pa.subprocess, "run", missing)
    with pytest.raises(SystemExit):
        pa.run_kubectl_json(["get", "pods"])


def test_redaction_masks_secrets_and_bearer_tokens():
    out = pa.redact_sensitive_strings("password=hunter2 api_key: abc123 Authorization: Bearer eyJhbGci.x.y")
    assert "hunter2" not in out and "abc123" not in out and "eyJhbGci" not in out
    assert pa.redact_sensitive_strings("") == ""


def test_fetch_pod_logs_prefers_previous_then_live(kubectl):
    kubectl.rules[:0] = [("--previous", _proc(0, "panic: token=s3cr3t"))]
    assert "s3cr3t" not in pa.fetch_pod_logs("api", "prod", "app")
    assert kubectl.ran("-c app")

    kubectl.rules[:] = [("--previous", _proc(1)), ("logs", _proc(0, "live line"))]
    assert pa.fetch_pod_logs("api", "prod") == "live line"

    kubectl.rules[:] = [("logs", OSError("boom"))]
    assert pa.fetch_pod_logs("api", "prod") == ""


def test_fetch_pod_events(kubectl):
    kubectl.rules[:0] = [("get events", _proc(0, "LAST SEEN TYPE REASON\n1m Warning BackOff\n2m Warning Failed\n"))]
    assert pa.fetch_pod_events("api", "prod", limit=1) == ["2m Warning Failed"]
    kubectl.rules[:] = [("get events", OSError("boom"))]
    assert pa.fetch_pod_events("api", "prod") == []


@pytest.mark.parametrize(
    "raw,cores",
    [("250m", 0.25), ("2", 2.0), ("500000u", 0.5), ("100000000n", 0.1), ("", 0.0), (None, 0.0), (" ", 0.0), ("abc", 0.0)],
)
def test_parse_cpu(raw, cores):
    assert pa.parse_k8s_cpu_cores(raw) == pytest.approx(cores)


@pytest.mark.parametrize(
    "raw,mib",
    [
        ("512Ki", 0.5), ("128Mi", 128.0), ("2Gi", 2048.0), ("1Ti", 1024.0 * 1024.0),
        ("1000k", 1.0), ("1M", 1_000_000 / 1048576), ("1G", 1e9 / 1048576), ("1T", 1e12 / 1048576),
        ("1048576", 1.0), ("", 0.0), (None, 0.0), (" ", 0.0), ("lots", 0.0),
    ],
)
def test_parse_memory(raw, mib):
    assert pa.parse_k8s_memory_mb(raw) == pytest.approx(mib)


def test_fetch_pod_metrics(kubectl):
    kubectl.rules[:0] = [("top pods", _proc(0, "prod api-1 app 250m 128Mi\nprod api-1 proxy 10m 32Mi\nbad-line\n"))]
    assert pa.fetch_pod_metrics() == {("prod", "api-1"): {"app": (0.25, 128.0), "proxy": (0.01, 32.0)}}
    kubectl.rules[:] = [("top pods", OSError("metrics-server missing"))]
    assert pa.fetch_pod_metrics() == {}


def test_collect_pvc_claims_flags_orphans(kubectl):
    pvcs = {"items": [
        {"metadata": {"name": "data", "namespace": "prod"}, "spec": {"storageClassName": "gp3"}, "status": {"phase": "Bound", "capacity": {"storage": "20Gi"}}},
        {"metadata": {"name": "old", "namespace": "prod"}, "spec": {}, "status": {"phase": "Bound"}},
        {"metadata": {"name": "pending", "namespace": "prod"}, "spec": {}, "status": {"phase": "Pending"}},
        {"metadata": {}},
    ]}
    kubectl.rules[:0] = [("get pvc", _proc(0, json.dumps(pvcs)))]
    pods = [
        {"metadata": {"namespace": "prod"}, "spec": {"volumes": [{"persistentVolumeClaim": {"claimName": "data"}}, "junk"]}},
        "not-a-pod",
    ]
    out = {p["name"]: p for p in pa.collect_pvc_claims(pods)}
    assert set(out) == {"data", "old", "pending"}
    assert out["data"]["is_orphaned"] is False and out["data"]["capacity_gb"] == 20.0 and out["data"]["storage_class"] == "gp3"
    assert out["old"]["is_orphaned"] is True and out["old"]["capacity_gb"] == 10.0
    assert out["pending"]["is_orphaned"] is True

    kubectl.rules[:] = [("get pvc", _proc(1))]
    assert pa.collect_pvc_claims([]) == []
    kubectl.rules[:] = [("get pvc", _proc(0, "not-json"))]
    assert pa.collect_pvc_claims([]) == []


def test_trivy_scan_is_opt_in_and_dedupes_images(kubectl, monkeypatch):
    workloads = [{"image": "nginx:1.25", "pod_name": "web", "namespace": "prod"}, {"image": "nginx:1.25"}, "junk", {"image": ""}]
    monkeypatch.delenv("ENABLE_TRIVY_SCAN", raising=False)
    assert pa.scan_images_with_trivy(workloads) == []

    monkeypatch.setenv("ENABLE_TRIVY_SCAN", "true")
    monkeypatch.setattr(pa.shutil, "which", lambda name: None)
    assert pa.scan_images_with_trivy(workloads) == []

    monkeypatch.setattr(pa.shutil, "which", lambda name: "/usr/bin/trivy")
    report = {"Results": [{"Vulnerabilities": [
        {"VulnerabilityID": "CVE-2024-1", "Severity": "CRITICAL", "PkgName": "openssl", "FixedVersion": "3.0.14"},
        {"VulnerabilityID": "CVE-2024-2", "Severity": "MEDIUM"},
    ]}]}
    kubectl.rules[:0] = [("trivy image", _proc(0, json.dumps(report)))]
    findings = pa.scan_images_with_trivy(workloads)
    assert [f["title"] for f in findings] == ["CVE-2024-1 in nginx:1.25", "CVE-2024-2 in nginx:1.25"]
    assert findings[0]["severity"] == "CRITICAL" and findings[1]["severity"] == "HIGH"
    assert "3.0.14" in findings[0]["recommendation"]
    assert sum(1 for c in kubectl.calls if c[0] == "trivy") == 1

    kubectl.rules[:] = [("trivy image", subprocess.TimeoutExpired("trivy", 10))]
    assert pa.scan_images_with_trivy(workloads) == []


def test_infer_deployment_name():
    assert pa.infer_deployment_name("payment-api-7b89f5d69-x92kl") == "payment-api"
    assert pa.infer_deployment_name("web-abcde") == "web"
    assert pa.infer_deployment_name("db-0") == "db"
    assert pa.infer_deployment_name("standalone") == "standalone"


# --------------------------------------------------------------------------- main loop


def _telemetry(issues=None):
    return {"total_nodes": 1, "ready_nodes": 1, "total_pods": 3, "problematic_pods_count": len(issues or []), "issues": issues or []}


def _run_main(monkeypatch, argv, telemetry_iterations):
    calls = iter(telemetry_iterations)

    def collect(_name):
        item = next(calls)
        if isinstance(item, BaseException):
            raise item
        return item

    monkeypatch.setattr(pa, "collect_cluster_telemetry", collect)
    monkeypatch.setattr(pa.time, "sleep", lambda s: None)
    monkeypatch.setattr(sys, "argv", ["push_agent.py", *argv])
    pa.main()


def test_main_requires_token_when_pushing(monkeypatch):
    monkeypatch.delenv("CLUSTER_TOKEN", raising=False)
    monkeypatch.delenv("AGENT_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["push_agent.py", "--url", "https://zelqora.example"])
    with pytest.raises(SystemExit):
        pa.main()


def test_main_standalone_mode_and_collection_errors(monkeypatch):
    monkeypatch.delenv("SAAS_URL", raising=False)
    monkeypatch.delenv("SERVER_URL", raising=False)
    issue = {"namespace": "prod", "pod_name": "api", "status": "CrashLoopBackOff", "message": "boom"}
    _run_main(monkeypatch, ["--interval", "1"], [_telemetry([issue]), RuntimeError("api down"), KeyboardInterrupt()])


def test_main_pushes_telemetry_and_executes_signed_actions(monkeypatch, cluster):
    pod = cluster.workload("api")
    task = _signed({"action_id": "m1", "action_type": "restart", "namespace": "prod", "pod_name": pod})
    bad = {"action_id": "m2", "action_type": "delete", "namespace": "prod", "pod_name": "api-fghij", "signature": "nope"}
    fake = FakeUrlopen(body=json.dumps({"cluster_id": "cl-9", "pending_actions": [task, bad]}).encode())
    monkeypatch.setattr(pa.urllib.request, "urlopen", fake)

    _run_main(monkeypatch, ["--url", "zelqora.example/", "--token", TOKEN, "--cluster", "c1"], [_telemetry(), KeyboardInterrupt()])
    # Actions run in background threads so a slow rollout never holds up telemetry.
    for th in threading.enumerate():
        if th.name.startswith("remediation-m"):
            th.join(10)

    push, *acks = fake.requests
    assert push.full_url == PUSH_URL
    assert push.get_header("X-zelqora-agent-token") == TOKEN
    assert [a.full_url for a in acks] == [ACK_URL, ACK_URL]
    results = {p["action_id"]: p for p in fake.payloads()[1:]}
    assert results["m1"]["status"] == "COMPLETED" and results["m1"]["cluster_id"] == "cl-9"
    assert results["m2"]["status"] == "FAILED"
    assert cluster.ran("rollout restart deployment/api -n prod")
    assert not cluster.ran("api-fghij")


def test_main_survives_push_failure_and_bad_response(monkeypatch):
    monkeypatch.setattr(pa.urllib.request, "urlopen", FakeUrlopen(fail=True))
    _run_main(monkeypatch, ["--url", "https://zelqora.example", "--token", TOKEN, "--cluster-id", "cl-1"], [_telemetry(), KeyboardInterrupt()])

    monkeypatch.setattr(pa.urllib.request, "urlopen", FakeUrlopen(body=b"<html>bad gateway</html>"))
    _run_main(monkeypatch, ["--url", "https://zelqora.example", "--token", TOKEN], [_telemetry(), KeyboardInterrupt()])
