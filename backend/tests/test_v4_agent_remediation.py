"""Roadmap item 23, part B: the agent runs exactly the approved fix on the pod's real owner, and only reports success
when the original error is gone. Runs against an in-memory cluster (tests/agent_fakes.py)."""

import itertools
import json
import subprocess
import threading

import pytest

from app.agent import push_agent as pa
from tests.action_keys import AGENT_TOKEN, signed
from tests.agent_fakes import FakeCluster, container_status, proc


@pytest.fixture
def k8s(monkeypatch):
    fake = FakeCluster()
    monkeypatch.setattr(pa.subprocess, "run", fake)
    monkeypatch.setattr(pa.time, "sleep", lambda s: None)
    monkeypatch.setenv("VERIFY_SETTLE_SECONDS", "0")
    monkeypatch.setenv("ROLLOUT_VERIFY_TIMEOUT", "5")
    return fake


def run(task):
    """Runs `task` as the server would send it: signed for this agent's token."""
    return pa.execute_and_verify_remediation(signed(task), "c1", token=AGENT_TOKEN)


_ids = itertools.count(1)


def task(action, pod, ns="prod", **extra):
    # A new id each time, as the server gives every fix: the agent refuses a fix it has already received.
    return {"action_id": f"a-{action}-{next(_ids)}", "action_type": action, "pod_name": pod, "namespace": ns, **extra}


# --------------------------------------------------------------------------- owner lookup


def test_owner_is_read_from_owner_references(k8s):
    dep_pod = k8s.workload("checkout")
    sts_pod = k8s.workload("postgres", kind="StatefulSet")
    k8s.pod("debug-shell")
    assert pa.resolve_workload(dep_pod, "prod") == ("deployment", "checkout")
    assert pa.resolve_workload(sts_pod, "prod") == ("statefulset", "postgres")
    assert pa.resolve_workload("debug-shell", "prod") == (None, None)
    # A workload name, or a pod replaced since the report, falls back to the Deployment of that name.
    assert pa.resolve_workload("checkout", "prod") == ("deployment", "checkout")
    assert pa.resolve_workload("gone-7b89f5d69-abcde", "prod") == (None, None)


def test_statefulset_pods_are_restarted_through_their_statefulset(k8s):
    pod = k8s.workload("postgres", kind="StatefulSet")
    ack = run(task("restart", pod))
    assert ack["status"] == "COMPLETED" and ack["verified"] is True
    assert ack["executed_command"] == "kubectl rollout restart statefulset/postgres -n prod"


# --------------------------------------------------------------------------- no silent substitutes


def test_pod_without_a_controller_is_left_alone(k8s):
    k8s.pod("debug-shell")
    for action in ("restart", "rollback", "scale_memory", "delete"):
        ack = run(task(action, "debug-shell"))
        assert ack["status"] == "FAILED" and ack["verified"] is False
        assert "isn't managed by a Deployment, StatefulSet or DaemonSet" in ack["verification_details"]
    assert not k8s.ran("delete pod") and not k8s.ran("rollout")


def test_failed_rollback_is_reported_not_replaced_by_a_pod_delete(k8s):
    pod = k8s.workload("checkout")
    k8s.fail.append(("rollout undo", proc(1, "", "error: no rollout history found for deployment \"checkout\"")))
    ack = run(task("rollback", pod))
    assert ack["status"] == "FAILED"
    assert "no rollout history" in ack["stderr"]
    assert not k8s.ran("delete pod")


def test_kubectl_crash_is_reported_as_failed(k8s):
    pod = k8s.workload("checkout")
    k8s.fail.append(("rollout restart", subprocess.TimeoutExpired("kubectl", 15)))
    ack = run(task("restart", pod))
    assert ack["status"] == "FAILED" and "timed out" in ack["stderr"]


# --------------------------------------------------------------------------- verification


def test_restart_is_verified_when_new_pods_run_without_the_error(k8s):
    pod = k8s.workload("checkout", pod_statuses=[container_status(waiting="CrashLoopBackOff", restarts=4)])
    k8s.after_rollout = lambda: k8s.set_pod_statuses("prod", "checkout", [container_status()])
    ack = run(task("restart", pod))
    assert ack["status"] == "COMPLETED" and ack["verified"] is True
    assert "running without the error" in ack["verification_details"]
    assert k8s.ran("--timeout=5s")


def test_pods_still_failing_after_the_rollout_are_not_verified(k8s):
    pod = k8s.workload("checkout")
    k8s.after_rollout = lambda: k8s.set_pod_statuses(
        "prod", "checkout", [container_status(restarts=1, last_reason="OOMKilled")]
    )
    ack = run(task("restart", pod))
    assert ack["status"] == "COMPLETED" and ack["verified"] is False
    assert "OOMKilled again" in ack["verification_details"]


def test_crash_loop_between_restarts_is_not_verified(k8s):
    # Seen in KinD: with no readiness probe the rollout "finishes" the moment the container starts, and when the
    # agent looks, the container has just exited (state terminated, not yet waiting in CrashLoopBackOff).
    pod = k8s.workload("crasher")
    k8s.after_rollout = lambda: k8s.set_pod_statuses(
        "prod", "crasher", [container_status(restarts=1, terminated=("Error", 1), last_reason="Error")]
    )
    ack = run(task("restart", pod))
    assert ack["status"] == "COMPLETED" and ack["verified"] is False
    assert "Error (exit code 1)" in ack["verification_details"]


def test_a_crash_after_the_change_is_not_verified_but_an_old_one_is_ignored(k8s):
    now = pa.datetime.now(pa.timezone.utc).isoformat().replace("+00:00", "Z")
    pod = k8s.workload("api")
    k8s.after_rollout = lambda: k8s.set_pod_statuses(
        "prod", "api", [container_status(restarts=2, last_reason="Error", finished_at=now)]
    )
    ack = run(task("restart", pod))
    assert ack["verified"] is False and "Error again (exit code 1)" in ack["verification_details"]

    pod = k8s.workload("web")
    k8s.after_rollout = lambda: k8s.set_pod_statuses(
        "prod", "web", [container_status(restarts=3, last_reason="Error", finished_at="2020-01-01T00:00:00Z")]
    )
    ack = run(task("restart", pod))
    assert ack["status"] == "COMPLETED" and ack["verified"] is True


def test_a_container_that_finished_cleanly_is_not_a_failure():
    done = {"metadata": {"name": "p"}, "status": {"containerStatuses": [container_status(terminated=("Completed", 0))]}}
    assert pa.pod_failure(done) is None


def test_rollout_that_never_gets_ready_is_undone(k8s):
    pod = k8s.workload("checkout")
    k8s.fail.append(("rollout status", proc(1, "", "error: timed out waiting for the condition")))
    ack = run(task("restart", pod))
    assert ack["status"] == "FAILED" and ack["rolled_back"] is True and ack["verified"] is False
    assert "didn't become ready" in ack["verification_details"]
    assert k8s.ran("rollout undo deployment/checkout -n prod")


def test_a_rollback_whose_old_version_fails_too_is_not_undone(k8s):
    pod = k8s.workload("checkout")
    k8s.fail.append(("rollout status", proc(1, "", "timed out")))
    ack = run(task("rollback", pod))
    assert ack["status"] == "FAILED" and ack["rolled_back"] is False
    # Undoing the rollback would bring the broken version back.
    assert [c for c in k8s.calls if c[1:3] == ["rollout", "undo"]] == [["kubectl", "rollout", "undo", "deployment/checkout", "-n", "prod"]]


def test_rollout_check_error_is_reported(k8s):
    pod = k8s.workload("checkout")
    k8s.fail.append(("rollout status", subprocess.TimeoutExpired("kubectl", 15)))
    ack = run(task("restart", pod))
    assert ack["status"] == "FAILED" and "Couldn't check the rollout" in ack["verification_details"]


# --------------------------------------------------------------------------- memory


def test_memory_is_raised_for_the_container_that_ran_out_from_its_live_limit(k8s):
    containers = [
        {"name": "sidecar", "resources": {"limits": {"memory": "64Mi"}}},
        {"name": "app", "resources": {"limits": {"memory": "2Gi"}}},
    ]
    statuses = [container_status("sidecar"), container_status("app", restarts=3, waiting="CrashLoopBackOff", last_reason="OOMKilled")]
    pod = k8s.workload("worker", containers=containers, pod_statuses=statuses)
    k8s.after_rollout = lambda: k8s.set_pod_statuses("prod", "worker", [container_status("sidecar"), container_status("app")])
    ack = run(task("oom_remediate", pod, target_memory_limit="512Mi"))
    assert ack["status"] == "COMPLETED" and ack["verified"] is True
    assert k8s.limit("worker", container="app") == "3072Mi"  # 2Gi x 1.5, never down to the 512Mi hint
    assert k8s.limit("worker", container="sidecar") == "64Mi"
    assert ack["executed_command"] == "kubectl set resources deployment/worker -n prod -c app --limits=memory=3072Mi"
    assert "raised from 2Gi to 3072Mi" in ack["verification_details"]


def test_a_higher_server_target_is_used(k8s):
    pod = k8s.workload("worker")
    run(task("scale_memory", pod, target_memory_limit="1024Mi"))
    assert k8s.limit("worker") == "1024Mi"


def test_container_without_a_memory_limit_is_not_changed(k8s):
    pod = k8s.workload("worker", containers=[{"name": "app", "resources": {}}])
    ack = run(task("scale_memory", pod))
    assert ack["status"] == "FAILED"
    assert "has no memory limit" in ack["verification_details"]
    assert not k8s.ran("set resources")


def test_plan_memory_increase_edge_cases():
    assert pa.plan_memory_increase({}, "app")[0] is None
    two = {"spec": {"template": {"spec": {"containers": [{"name": "a"}, {"name": "b"}]}}}}
    assert "Couldn't find container" in pa.plan_memory_increase(two, None)[2]
    one = {"spec": {"template": {"spec": {"containers": [{"name": "a", "resources": {"limits": {"memory": "100Mi"}}}]}}}}
    assert pa.plan_memory_increase(one, None, "xMi")[:2] == ("356Mi", "a")


def test_pick_crashing_container():
    assert pa.pick_crashing_container({"spec": {"containers": [{"name": "only"}]}}) == "only"
    pod = {"status": {"containerStatuses": [container_status("a", restarts=1), container_status("b", restarts=7)]}}
    assert pa.pick_crashing_container(pod) == "b"
    assert pa.pick_crashing_container(None) is None


# --------------------------------------------------------------------------- other actions


def test_clear_finalizers_is_verified_when_the_pod_is_gone(k8s):
    k8s.pod("stuck-0", finalizers=["kubernetes.io/pvc-protection"])
    ack = run(task("clear_finalizers", "stuck-0"))
    assert ack["status"] == "COMPLETED" and ack["verified"] is True
    assert ack["executed_command"] == 'kubectl patch pod stuck-0 -n prod --type=merge -p {"metadata":{"finalizers":null}}'


def test_clear_finalizers_not_verified_while_the_pod_remains(k8s, monkeypatch):
    k8s.pod("stuck-0", finalizers=["example.com/hold"])
    k8s.finalizers_stick = True
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(pa.time, "monotonic", lambda: next(clock))
    ack = run(task("purge_finalizers", "stuck-0"))
    assert ack["status"] == "COMPLETED" and ack["verified"] is False
    assert "still exists" in ack["verification_details"]


def test_delete_replaces_a_controlled_pod_and_checks_the_replacement(k8s):
    pod = k8s.workload("checkout")
    ack = run(task("delete_pod", pod))
    assert ack["executed_command"].startswith(f"kubectl delete pod {pod} -n prod")
    assert ack["status"] == "COMPLETED"


def test_coredns_reload_and_unknown_actions(k8s):
    k8s.workload("coredns", ns="kube-system")
    ack = run(task("dns_fix", "coredns", ns="kube-system"))
    assert ack["executed_command"] == "kubectl rollout restart deployment/coredns -n kube-system"
    assert ack["verified"] is True
    ack = run(task("drain_node", "x"))
    assert ack["status"] == "FAILED" and "Unknown action" in ack["verification_details"]


# --------------------------------------------------------------------------- agent loop


def test_changes_to_one_workload_run_one_at_a_time(k8s, monkeypatch):
    pod = k8s.workload("api")
    other = k8s.workload("web")
    real_verify = pa.verify_workload
    inside: dict[str, int] = {}
    overlapped: list[str] = []
    both_started = threading.Barrier(2, timeout=5)

    def slow_verify(kind, name, ns, timeout, replaced=None):
        inside[name] = inside.get(name, 0) + 1
        if inside[name] > 1:
            overlapped.append(name)
        threading.Event().wait(0.3)  # time.sleep is stubbed out by the fixture
        inside[name] -= 1
        return real_verify(kind, name, ns, timeout, replaced)

    monkeypatch.setattr(pa, "verify_workload", slow_verify)
    results = {}

    def go(key, t):
        both_started.wait()
        results[key] = run(t)

    jobs = [
        threading.Thread(target=go, args=("restart", task("restart", pod))),
        threading.Thread(target=go, args=("memory", {**task("scale_memory", pod), "action_id": "a-mem"})),
    ]
    for j in jobs:
        j.start()
    for j in jobs:
        j.join(10)
    assert overlapped == []
    assert results["restart"]["status"] == results["memory"]["status"] == "COMPLETED"
    assert k8s.limit("api") == "512Mi"  # one raise from 256Mi, read after the restart finished

    # Different workloads don't wait for each other.
    assert pa._workload_lock("prod/deployment/api") is not pa._workload_lock("prod/deployment/web")
    assert run(task("restart", other))["status"] == "COMPLETED"


def test_actions_run_in_the_background_once(monkeypatch):
    started = threading.Event()
    release = threading.Event()
    runs = []

    def slow(task, *a, **k):
        runs.append(task["action_id"])
        started.set()
        release.wait(5)

    monkeypatch.setattr(pa, "execute_and_verify_remediation", slow)
    t = {"action_id": "bg-1"}
    assert pa.start_remediation_task(t, "c1", None, "tok", None) is True
    assert started.wait(5)
    assert pa.start_remediation_task(t, "c1", None, "tok", None) is False  # already running
    release.set()
    for th in threading.enumerate():
        if th.name == "remediation-bg-1":
            th.join(5)
    assert runs == ["bg-1"]
    assert pa.start_remediation_task(t, "c1", None, "tok", None) is True


# --------------------------------------------------------------------------- what the agent reports


def test_collection_reports_oom_inside_crash_loops_pending_and_stuck_pods(monkeypatch):
    pods = {
        "items": [
            {
                "metadata": {"name": "api-7b89f5d69-x92kl", "namespace": "prod", "labels": {"pod-template-hash": "7b89f5d69"},
                             "ownerReferences": [{"kind": "ReplicaSet", "name": "api-7b89f5d69", "controller": True}]},
                "spec": {"containers": [{"name": "app"}]},
                "status": {"phase": "Running", "containerStatuses": [
                    container_status("app", restarts=5, waiting="CrashLoopBackOff", last_reason="OOMKilled")]},
            },
            {
                "metadata": {"name": "batch-1", "namespace": "jobs"},
                "spec": {"containers": [{"name": "w"}]},
                "status": {"phase": "Pending", "conditions": [
                    {"type": "PodScheduled", "status": "False", "reason": "Unschedulable", "lastTransitionTime": "2020-01-01T00:00:00Z",
                     "message": "0/3 nodes are available: 3 Insufficient memory."}]},
            },
            {
                "metadata": {"name": "db-0", "namespace": "data", "deletionTimestamp": "2020-01-01T00:00:00Z",
                             "finalizers": ["kubernetes.io/pvc-protection"],
                             "ownerReferences": [{"kind": "StatefulSet", "name": "db", "controller": True}]},
                "spec": {"containers": [{"name": "db"}]},
                "status": {"phase": "Running", "containerStatuses": [container_status("db")]},
            },
        ]
    }

    def fake_json(args):
        return pods if args[:2] == ["get", "pods"] else {"items": []}

    monkeypatch.setattr(pa, "run_kubectl_json", fake_json)
    monkeypatch.setattr(pa.subprocess, "run", lambda *a, **k: proc(1, "", "n/a"))
    issues = {i["pod_name"]: i for i in pa.collect_cluster_telemetry("c1")["issues"]}

    api = issues["api-7b89f5d69-x92kl"]
    assert api["status"] == "CrashLoopBackOff"
    assert api["last_reason"] == "OOMKilled (exit code 137)"
    assert (api["owner_kind"], api["owner_name"]) == ("Deployment", "api")

    pending = issues["batch-1"]
    assert pending["status"] == "Pending" and "Insufficient memory" in pending["message"]
    assert pending["owner_kind"] == ""

    stuck = issues["db-0"]
    assert stuck["status"] == "Terminating" and "pvc-protection" in stuck["message"]
    assert stuck["owner_kind"] == "StatefulSet"


def _pending(name, reason="Unschedulable", since="2020-01-01T00:00:00Z"):
    return {
        "metadata": {"name": name, "namespace": "jobs", "creationTimestamp": since},
        "spec": {"containers": [{"name": "w"}]},
        "status": {"phase": "Pending", "conditions": [
            {"type": "PodScheduled", "status": "False", "reason": reason, "lastTransitionTime": since,
             "message": "0/3 nodes are available: 3 Insufficient memory."}]},
    }


def _collect(monkeypatch, pods):
    monkeypatch.setattr(pa, "run_kubectl_json", lambda args: {"items": pods} if args[:2] == ["get", "pods"] else {"items": []})
    monkeypatch.setattr(pa.subprocess, "run", lambda *a, **k: proc(1, "", "n/a"))
    events = []
    monkeypatch.setattr(pa, "fetch_pod_events", lambda pod, ns, limit=3: events.append(pod) or ["FailedScheduling"])
    return {i["pod_name"]: i for i in pa.collect_cluster_telemetry("c1")["issues"]}, events


def test_pods_waiting_briefly_or_held_on_purpose_are_not_problems(monkeypatch):
    just_now = pa.datetime.now(pa.timezone.utc).isoformat().replace("+00:00", "Z")
    issues, _ = _collect(monkeypatch, [
        _pending("autoscaling-wait", since=just_now),  # the autoscaler may still add a node
        _pending("gated", reason="SchedulingGated"),
        _pending("stuck"),
    ])
    assert set(issues) == {"stuck"}


def test_event_lookups_for_pending_pods_are_capped(monkeypatch):
    many = [_pending(f"batch-{i}") for i in range(pa.MAX_PENDING_EVENT_FETCHES + 15)]
    issues, events = _collect(monkeypatch, many)
    assert len(issues) == len(many)
    assert len(events) == pa.MAX_PENDING_EVENT_FETCHES


def test_only_real_deployment_pods_are_reported_as_deployment_pods():
    rs = {"kind": "ReplicaSet", "name": "shop-6d5f8c9b7", "controller": True}
    deployment_pod = {"labels": {"pod-template-hash": "6d5f8c9b7"}, "ownerReferences": [rs]}
    argo_pod = {"labels": {"rollouts-pod-template-hash": "6d5f8c9b7"}, "ownerReferences": [rs]}
    plain_rs_pod = {"labels": {"app": "shop"}, "ownerReferences": [rs]}
    assert pa._pod_owner(deployment_pod) == {"owner_kind": "Deployment", "owner_name": "shop"}
    assert pa._pod_owner(argo_pod) == {"owner_kind": "ReplicaSet", "owner_name": "shop-6d5f8c9b7"}
    assert pa._pod_owner(plain_rs_pod) == {"owner_kind": "ReplicaSet", "owner_name": "shop-6d5f8c9b7"}
    assert pa._pod_owner({}) == {"owner_kind": "", "owner_name": ""}


def test_both_agent_copies_match():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    assert (root / "agent" / "main.py").read_text(encoding="utf-8") == json.loads(json.dumps(
        (root / "backend" / "app" / "agent" / "push_agent.py").read_text(encoding="utf-8")))


# --------------------------------------------------------------------------- item 24: memory ceiling, OnDelete


def test_memory_raise_stops_at_the_largest_node(k8s):
    pod = k8s.workload("api", containers=[{"name": "app", "resources": {"limits": {"memory": "1Gi"}}}])
    k8s.node_memory = ["1200Mi", "1400Mi"]
    ack = run(task("scale_memory", pod))
    assert ack["status"] == "COMPLETED"
    assert k8s.limit("api") == "1400Mi"
    assert "capped at the largest node" in ack["verification_details"]

    # Already at the ceiling: nothing to raise, nothing changed.
    k8s.calls.clear()
    ack = run(task("scale_memory", pod))
    assert ack["status"] == "FAILED" and ack["verified"] is False
    assert "as much memory as the largest node" in ack["verification_details"]
    assert not k8s.ran("set resources")
    assert k8s.limit("api") == "1400Mi"


def test_memory_raise_without_readable_nodes_is_not_capped(k8s):
    pod = k8s.workload("api")
    assert run(task("scale_memory", pod))["status"] == "COMPLETED"
    assert k8s.limit("api") == "512Mi"


def test_on_delete_statefulset_gets_its_failing_pod_replaced(k8s):
    pod = k8s.workload(
        "db", kind="StatefulSet", update_strategy="OnDelete",
        pod_statuses=[container_status("app", restarts=4, waiting="CrashLoopBackOff", last_reason="OOMKilled")],
    )
    old_uid = k8s.objects[("pod", "prod", pod)]["metadata"]["uid"]
    k8s.replacement_statuses = [container_status("app")]
    ack = run(task("scale_memory", pod))
    assert ack["status"] == "COMPLETED" and ack["verified"] is True, ack["verification_details"]
    assert k8s.limit("db", kind="statefulset") == "512Mi"
    assert f"kubectl delete pod {pod} -n prod --wait=false" in ack["executed_command"]
    assert not k8s.ran("rollout status")  # OnDelete workloads have no rollout to wait for
    assert k8s.objects[("pod", "prod", pod)]["metadata"]["uid"] != old_uid
    assert "OnDelete" in ack["verification_details"]
    # The server must not mistake the pod replacement for the old "deleted the pod instead" fallback.
    from app.services.fix_planner import classify_agent_result

    assert classify_agent_result(
        "scale_memory", ack["status"], ack["verified"], ack["rolled_back"], ack["executed_command"]
    )[0] == "COMPLETED"


def test_on_delete_daemonset_restart_checks_the_pod_on_the_same_node(k8s):
    pod = k8s.workload("agent", kind="DaemonSet", update_strategy="OnDelete", pod_name="agent-abcde")
    k8s.replacement_statuses = [container_status("app")]
    ack = run(task("restart", pod))
    assert ack["status"] == "COMPLETED" and ack["verified"] is True, ack["verification_details"]
    assert ("pod", "prod", "agent-abcde-new") in k8s.objects


def test_on_delete_replacement_that_crashes_again_is_not_verified(k8s):
    from datetime import datetime, timezone

    pod = k8s.workload("db", kind="StatefulSet", update_strategy="OnDelete")
    k8s.replacement_statuses = [
        container_status("app", restarts=1, last_reason="OOMKilled", finished_at=datetime.now(timezone.utc).isoformat())
    ]
    ack = run(task("scale_memory", pod))
    assert ack["verified"] is False
    assert "still fail" in ack["verification_details"]


def test_on_delete_replacement_never_ready_is_rolled_back(k8s, monkeypatch):
    monkeypatch.setenv("ROLLOUT_VERIFY_TIMEOUT", "0")
    pod = k8s.workload("db", kind="StatefulSet", update_strategy="OnDelete")
    k8s.replacement_statuses = [container_status("app", waiting="CrashLoopBackOff")]
    ack = run(task("scale_memory", pod))
    assert ack["status"] == "FAILED" and ack["rolled_back"] is True
    assert "didn't become ready" in ack["verification_details"]
    # The template change is undone, then the replacement is replaced again to pick the old template back up.
    commands = ack["executed_command"].split(" && ")
    assert commands[-2:] == ["kubectl rollout undo statefulset/db -n prod", f"kubectl delete pod {pod} -n prod --wait=false"]


def test_rolling_update_statefulset_is_not_treated_as_on_delete(k8s):
    pod = k8s.workload("db", kind="StatefulSet")
    ack = run(task("restart", pod))
    assert ack["executed_command"] == "kubectl rollout restart statefulset/db -n prod"
    assert k8s.ran("rollout status")
