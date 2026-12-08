"""PR G-6: push agent coverage for the remote-remediation path (signature checks, kubectl
dispatch, fallbacks, rollout verification / auto-rollback, ACK delivery) and the kubectl
helpers it relies on. `subprocess.run` and `urllib.request.urlopen` are faked; nothing
here touches a real cluster or network.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from app.agent import push_agent as pa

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
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return {**task, "signature": pa.compute_action_signature(task, token_hash)}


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
    task = _signed({"action_id": "a1", "action_type": "restart", "namespace": "prod", "pod_name": "api-7b89f5d69-x92kl"})
    assert pa.verify_action_signature(task, TOKEN)
    assert pa.verify_action_signature(task, f"  {TOKEN}  ")  # token is stripped consistently
    assert not pa.verify_action_signature({**task, "namespace": "kube-system"}, TOKEN)
    assert not pa.verify_action_signature({**task, "action_type": "delete"}, TOKEN)
    assert not pa.verify_action_signature(task, "other-token")
    assert not pa.verify_action_signature({k: v for k, v in task.items() if k != "signature"}, TOKEN)
    assert not pa.verify_action_signature(task, "   ")


def test_unsigned_action_is_rejected_and_acked_without_running_kubectl(kubectl, urlopen):
    task = {"action_id": "a1", "action_type": "delete", "namespace": "prod", "pod_name": "api-abcde"}
    ack = pa.execute_and_verify_remediation(task, "c1", PUSH_URL, TOKEN, cluster_id="cl-1")
    assert ack["status"] == "FAILED" and ack["verified"] is False
    assert "HMAC" in ack["stderr"]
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


def _rollout_ok(kubectl: FakeKubectl):
    kubectl.rules.insert(0, ("rollout status", _proc(0, "deployment successfully rolled out")))


def test_restart_uses_rollout_and_verifies(kubectl, urlopen, monkeypatch):
    monkeypatch.setenv("ROLLOUT_VERIFY_TIMEOUT", "7")
    _rollout_ok(kubectl)
    task = _signed({"action_id": "a3", "action_type": "restart", "namespace": "prod", "pod_name": "payment-api-7b89f5d69-x92kl"})
    ack = pa.execute_and_verify_remediation(task, "c1", PUSH_URL, TOKEN)
    assert ack["status"] == "COMPLETED" and ack["verified"] is True and ack["rolled_back"] is False
    assert ack["executed_command"] == "kubectl rollout restart deployment/payment-api -n prod"
    assert "rolled out" in ack["verification_details"]
    assert kubectl.ran("--timeout=7s")
    assert urlopen.payloads()[-1]["status"] == "COMPLETED"


def test_failed_rollout_triggers_auto_rollback(kubectl, urlopen):
    kubectl.rules[:0] = [
        ("rollout status", _proc(1, "", "timed out waiting for the condition")),
        ("rollout undo", _proc(0, "deployment.apps/payment-api rolled back")),
    ]
    task = _signed({"action_id": "a4", "action_type": "restart", "namespace": "prod", "pod_name": "payment-api-7b89f5d69-x92kl"})
    ack = pa.execute_and_verify_remediation(task, "c1", PUSH_URL, TOKEN)
    assert ack["status"] == "FAILED"
    assert ack["rolled_back"] is True and ack["verified"] is False
    assert "timed out" in ack["verification_details"] and "rolled back" in ack["verification_details"]
    assert kubectl.ran("rollout undo deployment/payment-api -n prod")


def test_rollout_status_error_is_reported_not_raised(kubectl):
    kubectl.rules.insert(0, ("rollout status", subprocess.TimeoutExpired("kubectl", 5)))
    task = _signed({"action_id": "a5", "action_type": "restart", "namespace": "prod", "pod_name": "web-12345"})
    ack = pa.execute_and_verify_remediation(task, "c1", None, TOKEN)
    assert ack["status"] == "COMPLETED"
    assert "skipped/errored" in ack["verification_details"]


def test_restart_falls_back_to_pod_delete_and_checks_pod(kubectl):
    healthy = json.dumps({"status": {"containerStatuses": [{"state": {"running": {}}}]}})
    kubectl.rules[:0] = [
        ("rollout restart", _proc(1, "", "deployments.apps not found")),
        ("delete pod", _proc(0, "pod deleted")),
        ("get pod", _proc(0, healthy)),
    ]
    task = _signed({"action_id": "a6", "action_type": "restart", "namespace": "prod", "pod_name": "standalone-pod"})
    ack = pa.execute_and_verify_remediation(task, "c1", None, TOKEN)
    assert ack["executed_command"] == "kubectl delete pod -n prod -- standalone-pod"
    assert ack["status"] == "COMPLETED" and ack["verified"] is True


def test_pod_still_crashing_is_not_verified(kubectl):
    crashing = json.dumps({"status": {"containerStatuses": [{"state": {"waiting": {"reason": "CrashLoopBackOff"}}}]}})
    kubectl.rules[:0] = [("get pod", _proc(0, crashing))]
    task = _signed({"action_id": "a7", "action_type": "delete_pod", "namespace": "prod", "pod_name": "api-abcde"})
    ack = pa.execute_and_verify_remediation(task, "c1", None, TOKEN)
    assert ack["status"] == "COMPLETED" and ack["verified"] is False


def test_pod_gone_after_delete_counts_as_verified(kubectl):
    kubectl.rules[:0] = [("get pod", _proc(1, "", "NotFound"))]
    task = _signed({"action_id": "a8", "action_type": "delete", "namespace": "prod", "pod_name": "api-abcde"})
    assert pa.execute_and_verify_remediation(task, "c1", None, TOKEN)["verified"] is True


def test_pod_check_parse_error_keeps_exec_result(kubectl):
    kubectl.rules[:0] = [("get pod", _proc(0, "not-json"))]
    task = _signed({"action_id": "a9", "action_type": "delete", "namespace": "prod", "pod_name": "api-abcde"})
    assert pa.execute_and_verify_remediation(task, "c1", None, TOKEN)["verified"] is True


def test_scale_memory_sets_resources_then_restarts(kubectl):
    _rollout_ok(kubectl)
    task = _signed({
        "action_id": "b1", "action_type": "oom_remediate", "namespace": "prod",
        "pod_name": "worker-7b89f5d69-x92kl", "target_memory_limit": "768Mi",
    })
    ack = pa.execute_and_verify_remediation(task, "c1", None, TOKEN)
    assert ack["status"] == "COMPLETED"
    assert kubectl.ran("set resources deployment/worker -n prod --limits=memory=768Mi --requests=memory=384Mi")
    assert "rollout restart deployment/worker" in ack["executed_command"]


def test_scale_memory_falls_back_to_pod_delete(kubectl):
    kubectl.rules[:0] = [
        ("get deployment", _proc(1)),
        ("rollout restart", _proc(1, "", "not found")),
        ("get pod", _proc(1)),
    ]
    task = _signed({"action_id": "b2", "action_type": "scale_memory", "namespace": "prod", "pod_name": "worker-abcde"})
    ack = pa.execute_and_verify_remediation(task, "c1", None, TOKEN)
    assert ack["executed_command"] == "kubectl delete pod -n prod -- worker-abcde"
    assert kubectl.ran("--limits=memory=512Mi")  # default 256Mi -> max(384, 512)


@pytest.mark.parametrize(
    "action,expected",
    [
        ("rollback", "kubectl rollout undo deployment/api -n prod"),
        ("clear_finalizers", 'kubectl patch pod -n prod -- api-abcde -p {"metadata":{"finalizers":null}}'),
        ("dns_reload", "kubectl rollout restart deployment/coredns -n kube-system"),
    ],
)
def test_other_action_types_run_the_mapped_command(kubectl, action, expected):
    kubectl.rules[:0] = [("get pod", _proc(1))]
    task = _signed({"action_id": "c1", "action_type": action, "namespace": "prod", "pod_name": "api-abcde"})
    ack = pa.execute_and_verify_remediation(task, "c1", None, TOKEN)
    assert ack["executed_command"] == expected
    assert ack["status"] == "COMPLETED"


def test_rollback_falls_back_to_pod_delete(kubectl):
    kubectl.rules[:0] = [("rollout undo", _proc(1, "", "no rollout history")), ("get pod", _proc(1))]
    task = _signed({"action_id": "c2", "action_type": "image_pull_fix", "namespace": "prod", "pod_name": "api-abcde"})
    ack = pa.execute_and_verify_remediation(task, "c1", None, TOKEN)
    assert ack["executed_command"] == "kubectl delete pod -n prod -- api-abcde"


def test_kubectl_crash_is_reported_as_failed(kubectl):
    kubectl.rules[:0] = [("delete pod", subprocess.TimeoutExpired("kubectl", 8))]
    task = _signed({"action_id": "c3", "action_type": "delete", "namespace": "prod", "pod_name": "api-abcde"})
    ack = pa.execute_and_verify_remediation(task, "c1", None, TOKEN)
    assert ack["status"] == "FAILED" and ack["verified"] is False
    assert "timed out" in ack["stderr"]


def test_ack_delivery_failure_does_not_raise(kubectl, monkeypatch):
    monkeypatch.setattr(pa.urllib.request, "urlopen", FakeUrlopen(fail=True))
    kubectl.rules[:0] = [("get pod", _proc(1))]
    task = _signed({"action_id": "c4", "action_type": "delete", "namespace": "prod", "pod_name": "api-abcde"})
    assert pa.execute_and_verify_remediation(task, "c1", PUSH_URL, TOKEN)["status"] == "COMPLETED"
    # Rejection ACKs swallow delivery errors too.
    assert pa.execute_and_verify_remediation({"action_id": "c5"}, "c1", PUSH_URL, TOKEN)["status"] == "FAILED"


# --------------------------------------------------------------------------- kubectl helpers


def test_compute_scaled_memory_reads_live_limit(kubectl):
    dep = {"spec": {"template": {"spec": {"containers": [{"resources": {"limits": {"memory": "1Gi"}}}]}}}}
    kubectl.rules[:0] = [("get deployment", _proc(0, json.dumps(dep)))]
    assert pa.compute_scaled_memory_for_deployment("api", "prod") == ("1536Mi", "768Mi")
    assert pa.compute_scaled_memory_for_deployment("api", "prod", "100Mi") == ("256Mi", "128Mi")
    # An unparsable hint falls back to the live spec.
    assert pa.compute_scaled_memory_for_deployment("api", "prod", "xMi") == ("1536Mi", "768Mi")


def test_run_kubectl_json(monkeypatch):
    monkeypatch.setattr(pa.subprocess, "run", FakeKubectl(default=_proc(0, '{"items": [1]}')))
    assert pa.run_kubectl_json(["get", "pods"]) == {"items": [1]}

    def boom(*a, **k):
        raise subprocess.CalledProcessError(1, "kubectl", stderr="forbidden\n")

    monkeypatch.setattr(pa.subprocess, "run", boom)
    assert pa.run_kubectl_json(["get", "pods"]) == {"items": []}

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
    kubectl.rules[:0] = [("top pods", _proc(0, "prod api-1 250m 128Mi\nbad-line\n"))]
    assert pa.fetch_pod_metrics() == {("prod", "api-1"): (0.25, 128.0)}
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


def test_main_pushes_telemetry_and_executes_signed_actions(monkeypatch, kubectl):
    task = _signed({"action_id": "m1", "action_type": "delete", "namespace": "prod", "pod_name": "api-abcde"})
    bad = {"action_id": "m2", "action_type": "delete", "namespace": "prod", "pod_name": "api-fghij", "signature": "nope"}
    fake = FakeUrlopen(body=json.dumps({"cluster_id": "cl-9", "pending_actions": [task, bad]}).encode())
    monkeypatch.setattr(pa.urllib.request, "urlopen", fake)
    kubectl.rules[:0] = [("get pod", _proc(1))]

    _run_main(monkeypatch, ["--url", "zelqora.example/", "--token", TOKEN, "--cluster", "c1"], [_telemetry(), KeyboardInterrupt()])

    push, *acks = fake.requests
    assert push.full_url == PUSH_URL
    assert push.get_header("X-zelqora-agent-token") == TOKEN
    assert [a.full_url for a in acks] == [ACK_URL, ACK_URL]
    results = {p["action_id"]: p for p in fake.payloads()[1:]}
    assert results["m1"]["status"] == "COMPLETED" and results["m1"]["cluster_id"] == "cl-9"
    assert results["m2"]["status"] == "FAILED"
    assert kubectl.ran("delete pod -n prod -- api-abcde")
    assert not kubectl.ran("api-fghij")


def test_main_survives_push_failure_and_bad_response(monkeypatch):
    monkeypatch.setattr(pa.urllib.request, "urlopen", FakeUrlopen(fail=True))
    _run_main(monkeypatch, ["--url", "https://zelqora.example", "--token", TOKEN, "--cluster-id", "cl-1"], [_telemetry(), KeyboardInterrupt()])

    monkeypatch.setattr(pa.urllib.request, "urlopen", FakeUrlopen(body=b"<html>bad gateway</html>"))
    _run_main(monkeypatch, ["--url", "https://zelqora.example", "--token", TOKEN], [_telemetry(), KeyboardInterrupt()])
