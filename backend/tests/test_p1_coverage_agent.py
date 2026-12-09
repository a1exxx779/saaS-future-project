"""Targeted unit/integration coverage tests for agent/main.py (P1-8)."""

import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from tests.agent_fakes import FakeCluster, proc

# Load agent/main.py directly so coverage tracks agent/main.py regardless of PYTHONPATH
_AGENT_MAIN_PATH = Path(__file__).resolve().parents[2] / "agent" / "main.py"
_spec = importlib.util.spec_from_file_location("agent.main", _AGENT_MAIN_PATH)
assert _spec is not None and _spec.loader is not None
agent_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agent_mod)


def test_agent_quantity_parsers_and_redaction():
    assert agent_mod.parse_k8s_cpu_cores("250m") == pytest.approx(0.25)
    assert agent_mod.parse_k8s_cpu_cores("500000u") == pytest.approx(0.5)
    assert agent_mod.parse_k8s_cpu_cores("1000000000n") == pytest.approx(1.0)
    assert agent_mod.parse_k8s_cpu_cores("2") == pytest.approx(2.0)
    assert agent_mod.parse_k8s_cpu_cores(None) == 0.0
    assert agent_mod.parse_k8s_cpu_cores("bad") == 0.0

    assert agent_mod.parse_k8s_memory_mb("1024Ki") == pytest.approx(1.0)
    assert agent_mod.parse_k8s_memory_mb("256Mi") == pytest.approx(256.0)
    assert agent_mod.parse_k8s_memory_mb("2Gi") == pytest.approx(2048.0)
    assert agent_mod.parse_k8s_memory_mb("1Ti") == pytest.approx(1024.0 * 1024.0)
    assert agent_mod.parse_k8s_memory_mb("1000K") == pytest.approx(1.0)
    assert agent_mod.parse_k8s_memory_mb("1048576") == pytest.approx(1.0)
    assert agent_mod.parse_k8s_memory_mb("") == 0.0
    assert agent_mod.parse_k8s_memory_mb("bad") == 0.0

    redacted = agent_mod.redact_sensitive_strings("password=hunter2 Bearer abc.def.ghi token: xyz")
    assert "hunter2" not in redacted
    assert "abc.def.ghi" not in redacted
    assert "xyz" not in redacted
    assert agent_mod.redact_sensitive_strings("") == ""


def test_agent_kubectl_helpers_and_metrics():
    ok_res = MagicMock(returncode=0, stdout='{"items": [{"metadata": {"name": "n1"}}]}', stderr="")
    with patch("subprocess.run", return_value=ok_res):
        assert agent_mod.run_kubectl_json(["get", "nodes"])["items"][0]["metadata"]["name"] == "n1"

    with patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "kubectl", stderr="boom")):
        assert agent_mod.run_kubectl_json(["get", "nodes"]) == {"items": []}

    with patch("subprocess.run", side_effect=FileNotFoundError()):
        with pytest.raises(SystemExit):
            agent_mod.run_kubectl_json(["get", "nodes"])

    # fetch_pod_logs: --previous fails, live succeeds
    prev_fail = MagicMock(returncode=1, stdout="", stderr="no prev")
    live_ok = MagicMock(returncode=0, stdout="secret=topsecret line1", stderr="")
    with patch("subprocess.run", side_effect=[prev_fail, live_ok]):
        logs = agent_mod.fetch_pod_logs("p1", "default", "app")
        assert "topsecret" not in logs
        assert "line1" in logs

    # fetch_pod_events
    ev_ok = MagicMock(returncode=0, stdout="LAST SEEN   TYPE\n1m   Warning   BackOff\n", stderr="")
    with patch("subprocess.run", return_value=ev_ok):
        evs = agent_mod.fetch_pod_events("p1", "default")
        assert evs == ["1m   Warning   BackOff"]

    # fetch_pod_metrics
    top_ok = MagicMock(returncode=0, stdout="default p1 100m 256Mi\n", stderr="")
    with patch("subprocess.run", return_value=top_ok):
        m = agent_mod.fetch_pod_metrics()
        assert m[("default", "p1")] == pytest.approx((0.1, 256.0))


def test_agent_pvc_trivy_and_collect_cluster_telemetry(monkeypatch):
    nodes_json = {
        "items": [
            {
                "metadata": {"name": "cp-1", "labels": {"node-role.kubernetes.io/control-plane": ""}, "creationTimestamp": "2026-01-01T00:00:00Z"},
                "status": {"conditions": [{"type": "Ready", "status": "True"}], "nodeInfo": {"kubeletVersion": "v1.30"}, "capacity": {"cpu": "4", "memory": "16Gi"}},
            },
            {
                "metadata": {"name": "w-1", "labels": {}},
                "status": {"conditions": [{"type": "Ready", "status": "False"}]},
            },
        ]
    }
    pods_json = {
        "items": [
            {
                "metadata": {"name": "job-done", "namespace": "batch"},
                "spec": {"containers": [{"name": "c", "image": "busybox"}]},
                "status": {"phase": "Succeeded"},
            },
            {
                "metadata": {"name": "crash-app-7b9c-xyz", "namespace": "default"},
                "spec": {
                    "hostNetwork": True,
                    "volumes": [{"persistentVolumeClaim": {"claimName": "used-pvc"}}],
                    "containers": [
                        {
                            "name": "web",
                            "image": "nginx:latest",
                            "securityContext": {"privileged": True, "runAsUser": 0},
                            "resources": {"requests": {"cpu": "100m", "memory": "128Mi"}},
                        }
                    ],
                },
                "status": {
                    "phase": "Running",
                    "containerStatuses": [
                        {
                            "name": "web",
                            "restartCount": 5,
                            "state": {"waiting": {"reason": "CrashLoopBackOff", "message": "back-off"}},
                        }
                    ],
                    "initContainerStatuses": [],
                },
            },
            {
                "metadata": {"name": "oom-pod", "namespace": "default"},
                "spec": {"containers": [{"name": "worker", "image": "app:1.0"}]},
                "status": {
                    "phase": "Running",
                    "containerStatuses": [
                        {
                            "name": "worker",
                            "restartCount": 2,
                            "state": {"terminated": {"reason": "OOMKilled", "exitCode": 137}},
                        }
                    ],
                    "initContainerStatuses": [],
                },
            },
            {
                "metadata": {"name": "pend-pod", "namespace": "default"},
                "spec": {"containers": [{"name": "c", "image": "app:1.0"}]},
                "status": {
                    "phase": "Pending",
                    "conditions": [{"type": "PodScheduled", "status": "False", "reason": "Unschedulable", "lastTransitionTime": "2020-01-01T00:00:00Z", "message": "0/2 nodes available"}],
                    "containerStatuses": [],
                },
            },
        ]
    }
    pvcs_json = {
        "items": [
            {"metadata": {"name": "used-pvc", "namespace": "default"}, "spec": {"resources": {"requests": {"storage": "1Gi"}}}, "status": {"phase": "Bound"}},
            {"metadata": {"name": "orphan-pvc", "namespace": "default"}, "spec": {"resources": {"requests": {"storage": "2Gi"}}}, "status": {"phase": "Pending"}},
        ]
    }
    deps_json = {
        "items": [
            {
                "metadata": {"name": "crash-app", "namespace": "default"},
                "spec": {"replicas": 2, "template": {"spec": {"containers": [{"image": "nginx:latest"}]}}},
                "status": {"readyReplicas": 1},
            }
        ]
    }

    def _fake_kubectl(args):
        if args == ["get", "nodes"]:
            return nodes_json
        if args == ["get", "pods", "-A"]:
            return pods_json
        if args == ["get", "pvc", "-A"]:
            return pvcs_json
        if args == ["get", "deployments", "-A"]:
            return deps_json
        return {"items": []}

    monkeypatch.setenv("ZELQORA_TRIVY_SCAN", "false")
    with (
        patch.object(agent_mod, "run_kubectl_json", side_effect=_fake_kubectl),
        patch.object(agent_mod, "fetch_pod_metrics", return_value={("default", "oom-pod"): (0.2, 200.0)}),
        patch.object(agent_mod, "fetch_pod_logs", return_value="crash log"),
        patch.object(agent_mod, "fetch_pod_events", return_value=["BackOff"]),
    ):
        tel = agent_mod.collect_cluster_telemetry("test-cluster")
        assert tel["total_nodes"] == 2
        assert tel["ready_nodes"] == 1
        assert tel["overall_status"] in ("Warning", "Critical")
        assert len(tel["issues"]) == 3
        unschedulable = [i for i in tel["issues"] if i.get("last_reason") == "Unschedulable"]
        assert len(unschedulable) == 1 and unschedulable[0]["owner_kind"] == ""
        assert len(tel["security_findings"]) >= 1
        assert isinstance(tel["pvcs"], list)


def test_agent_remediation_actions_and_verification(monkeypatch):
    assert agent_mod.infer_deployment_name("web-7f8d9b4c5d-abcde") == "web"
    assert agent_mod.validate_k8s_name("web-pod-1") == "web-pod-1"
    with pytest.raises(ValueError):
        agent_mod.validate_k8s_name("--bad-flag")

    token = "secret-agent-tok"
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

    # Invalid HMAC signature rejected
    bad_sig_res = agent_mod.execute_and_verify_remediation(
        {"action_id": "a1", "pod_name": "p1", "namespace": "default", "signature": "bad"},
        "c1",
        token=token,
    )
    assert bad_sig_res["status"] == "FAILED"
    assert "Invalid or missing HMAC" in bad_sig_res["stderr"]

    # Invalid RFC 1123 pod name rejected
    bad_name_task = {"action_id": "a2", "pod_name": "bad;rm", "namespace": "default", "action_type": "restart"}
    bad_name_task["signature"] = agent_mod.compute_action_signature(bad_name_task, token_hash)
    bad_name_res = agent_mod.execute_and_verify_remediation(bad_name_task, "c1", token=token)
    assert bad_name_res["status"] == "FAILED"
    assert "Security Guard" in bad_name_res["stderr"]

    # scale_memory -> rollout never gets ready -> undone + ACK posted
    monkeypatch.setenv("ROLLOUT_VERIFY_TIMEOUT", "1")
    fake_resp = MagicMock(status=200)
    fake_resp.__enter__ = lambda s: s
    fake_resp.__exit__ = lambda s, *a: None

    cluster = FakeCluster()
    api_pod = cluster.workload("api", ns="default")
    cluster.fail.append(("rollout status", proc(1, "", "rollout timed out")))
    scale_task = {"action_id": "a3", "pod_name": api_pod, "namespace": "default", "action_type": "scale_memory", "target_memory_limit": "512Mi"}
    scale_task["signature"] = agent_mod.compute_action_signature(scale_task, token_hash)
    with (
        patch("subprocess.run", cluster),
        patch("urllib.request.urlopen", return_value=fake_resp) as mock_ack,
    ):
        res_scale = agent_mod.execute_and_verify_remediation(
            scale_task,
            "c1",
            target_push_url="http://localhost:8000/api/v1/telemetry/push",
            token=token,
        )
        assert res_scale["rolled_back"] is True
        assert res_scale["status"] == "FAILED"
        assert mock_ack.called

    # rollback, coredns_reload, delete and restart on a Deployment's pod are verified
    for act_type in ["rollback", "coredns_reload", "delete", "restart"]:
        cluster = FakeCluster()
        web_pod = cluster.workload("web", ns="default")
        cluster.workload("coredns", ns="kube-system")
        t = {"action_id": f"a-{act_type}", "pod_name": web_pod, "namespace": "default", "action_type": act_type}
        t["signature"] = agent_mod.compute_action_signature(t, token_hash)
        with patch("subprocess.run", cluster):
            res = agent_mod.execute_and_verify_remediation(t, "c1", token=token)
            assert res["status"] == "COMPLETED", (act_type, res)
            assert res["verified"] is True

    # clear_finalizers on a stuck pod is verified once the pod is gone
    cluster = FakeCluster()
    cluster.pod("stuck-0", ns="default", finalizers=["example.com/hold"])
    t = {"action_id": "a-fin", "pod_name": "stuck-0", "namespace": "default", "action_type": "clear_finalizers"}
    t["signature"] = agent_mod.compute_action_signature(t, token_hash)
    with patch("subprocess.run", cluster), patch("time.sleep"):
        res = agent_mod.execute_and_verify_remediation(t, "c1", token=token)
    assert res["status"] == "COMPLETED" and res["verified"] is True


def test_agent_trivy_scan_and_main_loop(monkeypatch):
    monkeypatch.setenv("ENABLE_TRIVY_SCAN", "true")
    trivy_json = json.dumps(
        {
            "Results": [
                {
                    "Vulnerabilities": [
                        {"VulnerabilityID": "CVE-2026-0001", "Severity": "CRITICAL", "PkgName": "openssl", "InstalledVersion": "1.0", "FixedVersion": "1.1", "Title": "Overflow"}
                    ]
                }
            ]
        }
    )
    trivy_ok = MagicMock(returncode=0, stdout=trivy_json, stderr="")
    with (
        patch("shutil.which", return_value="/usr/bin/trivy"),
        patch("subprocess.run", return_value=trivy_ok),
    ):
        findings = agent_mod.scan_images_with_trivy([{"image": "nginx:1.25", "pod_name": "web-1", "namespace": "default"}])
        assert len(findings) == 1
        assert findings[0]["check_id"] == "TRIVY_CVE"

    # Exercise plan_memory_increase & _post_remediation_ack
    dep = {"spec": {"template": {"spec": {"containers": [{"name": "app", "resources": {"limits": {"memory": "256Mi"}}}]}}}}
    assert agent_mod.plan_memory_increase(dep, "app")[:2] == ("512Mi", "app")

    ack_resp = MagicMock(status=200)
    ack_resp.__enter__ = lambda s: s
    ack_resp.__exit__ = lambda s, *a: None
    with patch("urllib.request.urlopen", return_value=ack_resp) as mock_ack_post:
        agent_mod._post_remediation_ack("http://localhost:8000/api/v1/telemetry/push", {"action_id": "a1"}, "tok-1")
        assert mock_ack_post.called

    # Exercise main() single iteration: pushes telemetry, executes pending action, exits on KeyboardInterrupt
    fake_tel = {
        "cluster_name": "c-main",
        "overall_status": "Healthy",
        "total_nodes": 1,
        "ready_nodes": 1,
        "total_pods": 2,
        "problematic_pods_count": 0,
        "issues": [],
    }
    push_resp = MagicMock(status=200)
    push_resp.read.return_value = json.dumps({"pending_actions": [{"action_id": "act-m", "pod_name": "web-1", "namespace": "default", "action_type": "restart"}]}).encode("utf-8")
    push_resp.__enter__ = lambda s: s
    push_resp.__exit__ = lambda s, *a: None

    monkeypatch.setattr("sys.argv", ["agent", "--cluster", "c-main", "--url", "http://localhost:8000/api/v1/telemetry/push", "--token", "tok-1", "--interval", "1"])
    with (
        patch.object(agent_mod, "collect_cluster_telemetry", return_value=fake_tel),
        patch("urllib.request.urlopen", return_value=push_resp),
        patch.object(agent_mod, "start_remediation_task") as mock_exec,
        patch("time.sleep", side_effect=KeyboardInterrupt()),
    ):
        with pytest.raises(KeyboardInterrupt):
            agent_mod.main()
        assert mock_exec.called
