"""A memory fix says which limit it sets before somebody approves it (agent 1.24.0).

The agent reports the limit of the container that ran out of memory and the most memory a node can give, so the server
works out the same new limit as the agent does when the fix runs. Before, the approver read "--limits=memory=<new limit>".
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.agent.push_agent as agent
from app.db.database import SessionLocal
from app.db.models import ClusterDB, RemediationActionDB, RunbookDB
from app.main import app
from app.services import remediation_policy
from app.services.fix_planner import OOM_KILLED, plan_fix
from app.services.remediation_policy import upsert_cluster_policy
from app.services.remediation_preview import build_preview, build_rollback_plan
from app.services.self_healing import compute_scaled_memory_limit, execute_self_healing
from tests.agent_fakes import FakeCluster, container_status
from tests.db_cleanup import purge_clusters

client = TestClient(app)
NS = "shop"
OOM = container_status("web", restarts=3, waiting="CrashLoopBackOff", last_reason="OOMKilled")
UNDO = "Put the old memory limit{} back by rolling {} back to the revision before the fix."


def agent_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _container(name="web", limit="32Mi"):
    return {"name": name, "image": f"shop/{name}:1", "resources": {"limits": {"memory": limit}} if limit else {}}


def _pod(*containers, statuses=(OOM,), kind="ReplicaSet", owner="web-7b89f5d69", name="web-7b89f5d69-x92kl", **spec):
    owned = {"ownerReferences": [{"kind": kind, "name": owner, "controller": True}], "labels": {"pod-template-hash": "7b89f5d69"}}
    return {"metadata": {"name": name, "namespace": NS, "uid": "u1", **owned}, "spec": {"containers": list(containers or [_container()]), **spec},
            "status": {"phase": "Running", "containerStatuses": list(statuses)}}


def _node(name, memory):
    return {"metadata": {"name": name}, "spec": {}, "status": {"allocatable": {"cpu": "4", "memory": memory}, "conditions": [{"type": "Ready", "status": "True"}]}}


@pytest.fixture
def scan(monkeypatch):
    """scan(pods, nodes): what the agent reports for a cluster with these."""
    monkeypatch.setenv("ZELQORA_TRIVY_SCAN", "false")
    monkeypatch.setattr(agent, "_failing_pods", {})
    monkeypatch.setattr(agent, "fetch_pod_metrics", lambda: {})
    monkeypatch.setattr(agent, "fetch_pod_logs", lambda *a, **k: "")
    monkeypatch.setattr(agent, "fetch_pod_events", lambda *a, **k: [])
    for reads_kubectl in ("collect_deployment_revisions", "collect_pvc_claims", "collect_configmap_hashes", "collect_workload_revisions"):
        monkeypatch.setattr(agent, reads_kubectl, lambda *a, **k: [])
    monkeypatch.setattr(agent, "collect_trivy_operator_reports", lambda: None)

    def _scan(*pods, nodes=(_node("small", "2Gi"), _node("large", "8Gi"))):
        lists = {("get", "pods", "-A"): pods, ("get", "nodes"): nodes}
        monkeypatch.setattr(agent, "run_kubectl_json", lambda args: {"items": list(lists.get(tuple(args), ()))})
        return agent.collect_cluster_telemetry("memory")

    return _scan


@pytest.fixture
def cluster(monkeypatch):
    """A cluster whose fixes wait for approval, with ZELQORA proposing them by itself."""
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda *a, **k: {"enabled": True, "auto_heal": True})
    data = client.post("/api/v1/clusters", json={"name": f"mem-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid, headers = data["cluster_id"], {"X-Zelqora-Agent-Token": data["agent_token"]}
    with SessionLocal() as db:
        made = db.get(ClusterDB, cid)
        made.is_mock, made.connection_mode, org = False, "agent-push", made.org_id
        # Runbooks that other tests left there would be proposed in place of the built-in fixes.
        db.query(RunbookDB).filter(RunbookDB.org_id == org).update({"triggers_json": None})
        db.commit()
        upsert_cluster_policy(db, cid, org, mode="approve", allowed_actions=["*"], allowed_namespaces=["*"], max_actions_per_hour=100)

    def push(report):
        res = client.post("/api/v1/telemetry/push", json={**report, "cluster_id": cid}, headers=headers)
        assert res.status_code == 200, res.text
        return res.json()

    def issue():
        [found] = client.get(f"/api/v1/clusters/{cid}").json()["issues"]
        return found

    def waiting():
        """The fixes that wait for approval: the list has them first."""
        shown = client.get("/api/v1/remediations/approvals", params={"status": "PENDING_APPROVAL"}).json()["approvals"]
        return [a for a in shown if a["cluster_id"] == cid]

    yield SimpleNamespace(id=cid, push=push, issue=issue, waiting=waiting)
    with SessionLocal() as db:
        purge_clusters(db, cid)
        db.commit()


# ------------------------------------------------------------------------------------------------ what is reported


def test_the_agent_reports_the_limit_and_what_the_largest_node_can_give(scan):
    [issue] = scan(_pod())["issues"]
    assert (issue["status"], issue["memory_limit_mb"], issue["largest_node_memory_mb"]) == ("CrashLoopBackOff", 32.0, 8192.0)
    # Between two crashes the container runs: the problem stays reported, with its numbers.
    runs = {**container_status("web", restarts=4, last_reason="OOMKilled"), "state": {"running": {"startedAt": agent_now()}}}
    again = _pod(_container(limit="64Mi"), statuses=[runs])
    [issue] = scan(again)["issues"]
    assert issue["running_again"] is True and issue["memory_limit_mb"] == 64.0


@pytest.mark.parametrize("pod, expected", [
    (_pod(_container(limit="1Gi")), {"memory_limit_mb": 1024.0}),
    (_pod(_container(limit=None)), {"memory_limit_mb": 0.0}),
    (_pod(_container(limit="lots")), {}),
    (_pod(_container(limit=None), resources={"limits": {"memory": "1Gi"}}), {}),  # the whole pod's limit
    (_pod(_container(limit="1Gi"), resources={"limits": {"memory": "2Gi"}}), {"memory_limit_mb": 1024.0}),
    # The fix raises the limit of the container that was out of memory, not of the one that is reported.
    (_pod(_container("proxy", "64Mi"), _container(), statuses=[container_status("proxy", last_reason="OOMKilled"), OOM]), {}),
    (_pod(_container("proxy", "64Mi"), _container(), statuses=[container_status("proxy", restarts=9), OOM]), {"memory_limit_mb": 32.0}),
    (_pod(_container("other"), statuses=[OOM]), {}),
    ({"metadata": {}, "spec": None, "status": None}, {}),
], ids=["a limit", "none", "unreadable", "of the pod", "of both", "another container", "a healthy sidecar", "not in the spec", "no pod"])
def test_only_a_limit_that_the_fix_would_raise_is_reported(pod, expected):
    assert agent.memory_facts(pod, "web", None) == expected
    assert agent.memory_facts(pod, "web", 900.0) == ({**expected, "largest_node_memory_mb": 900.0} if expected else {})
    assert agent.memory_facts(pod, None, None) == {}


def test_nodes_that_cant_be_read_are_left_out(scan):
    [issue] = scan(_pod(), nodes=())["issues"]
    assert issue["memory_limit_mb"] == 32.0 and "largest_node_memory_mb" not in issue
    assert agent.largest_node_memory_mb([_node("n", "soon")]) is None


@pytest.mark.parametrize("limit", ["32Mi", "100M", "511Mi", "512Mi", "513Mi", "700.5Mi", "1Gi", "1500Mi", "134217728", "2Gi"])
@pytest.mark.parametrize("largest", [None, 90.0, 300.7, 512.0, 1500.2, 65536.0])
def test_the_server_works_out_the_same_limit_as_the_agent(limit, largest):
    now = agent.parse_k8s_memory_mb(limit)
    workload = {"spec": {"template": {"spec": {"containers": [_container(limit=limit)]}}}}
    sets, _container_name, _note = agent.plan_memory_increase(workload, "web", None, largest)
    assert compute_scaled_memory_limit(now, largest) == sets
    # Sent along with the fix, it changes nothing.
    assert agent.plan_memory_increase(workload, "web", sets, largest)[0] == sets


# ------------------------------------------------------------------------------------------------ what is proposed


def _issue(**fields):
    return {"pod_name": "web-7b89f5d69-x92kl", "namespace": NS, "status": "OOMKilled", "last_reason": "OOMKilled", "container_name": "web",
            "owner_kind": "Deployment", "owner_name": "web", **fields}


def test_the_plan_names_both_limits():
    plan = plan_fix(_issue(memory_limit_mb=32.0, largest_node_memory_mb=8192.0))
    assert plan["fix"] == "Raise the memory limit of container 'web' from 32Mi to 288Mi, then replace the pods one at a time."
    assert (plan["action"], plan["target_size"]) == ("scale_memory", "288Mi")
    assert plan["command"] == "kubectl set resources deployment/web -n shop -c web --limits=memory=288Mi"
    capped = plan_fix(_issue(memory_limit_mb=1024.0, largest_node_memory_mb=1200.9))
    assert "from 1024Mi to 1200Mi" in capped["fix"] and capped["target_size"] == "1200Mi"


@pytest.mark.parametrize("limit", [None, "32", True, -1, float("nan"), float("inf"), 1e300, [32]])
def test_a_limit_that_isnt_known_isnt_made_up(limit):
    plan = plan_fix(_issue(memory_limit_mb=limit))
    assert (plan["action"], plan["target_size"]) == ("scale_memory", None)
    assert "by 50%, and by at least 256Mi" in plan["fix"] and plan["command"].endswith("--limits=memory=<new limit>")
    assert compute_scaled_memory_limit(limit) is None


def test_a_raise_that_cant_work_isnt_offered():
    none = plan_fix(_issue(memory_limit_mb=0.0, largest_node_memory_mb=8192.0))
    assert (none["kind"], none["action"], none["automatic"]) == (OOM_KILLED, None, False)
    assert "has no memory limit" in none["problem"] and "a memory request and a limit" in none["fix"]
    most = plan_fix(_issue(memory_limit_mb=2048.0, largest_node_memory_mb=2048.5))
    assert (most["kind"], most["action"]) == (OOM_KILLED, None)
    assert "Its limit is 2048Mi, as much memory as the largest node can give" in most["fix"]
    assert most["command"] == "kubectl top pod web-7b89f5d69-x92kl -n shop --containers"


def test_the_command_is_what_the_agent_runs():
    """The agent never changes the memory request: the command doesn't say so any more."""
    shown = execute_self_healing("c", "web-7b89f5d69-x92kl", NS, "scale_memory", dry_run=True, current_memory_mb=512)
    assert shown["proposed_command"] == "kubectl set resources deployment/web -n shop --limits=memory=768Mi"


# ------------------------------------------------------------------------------------------------ from report to fix


def test_the_approver_sees_the_limit_that_is_then_set(scan, cluster, monkeypatch):
    cluster.push(scan(_pod()))
    [fix] = cluster.waiting()
    assert fix["proposed_command"] == "kubectl set resources deployment/web -n shop -c web --limits=memory=288Mi"
    assert fix["target_memory_limit"] == "288Mi" and "to 288Mi" in fix["preview"]["change"]
    assert cluster.issue()["fix_plan"]["target_size"] == "288Mi"
    assert fix["rollback_plan"]["undo"] == UNDO.format(" (32Mi)", "web")

    assert client.post(f"/api/v1/remediations/{fix['action_id']}/approve").status_code == 200
    [task] = cluster.push(scan(_pod()))["pending_actions"]
    kube = FakeCluster()
    kube.node_memory = ["2Gi", "8Gi"]
    kube.workload("web", NS, containers=[_container()], pod_statuses=[OOM], pod_name=fix["pod_name"])
    kube.after_rollout = lambda: kube.set_pod_statuses(NS, "web", [container_status("web")])
    monkeypatch.setattr(agent.subprocess, "run", kube)
    monkeypatch.setattr(agent, "time", SimpleNamespace(sleep=lambda s: None, monotonic=agent.time.monotonic, time=agent.time.time))
    monkeypatch.setattr(agent, "ACK_RETRY_DELAYS", (), raising=False)
    monkeypatch.setenv("VERIFY_SETTLE_SECONDS", "0")
    assert (task["action_type"], task["target_memory_limit"]) == ("scale_memory", "288Mi")
    kind, name = agent.resolve_workload(fix["pod_name"], NS)
    ran = []
    agent.apply_workload_change(
        "scale_memory", kind, name, NS, fix["pod_name"], kube.objects[("pod", NS, fix["pod_name"])], task["target_memory_limit"],
        lambda args: ran.append("kubectl " + " ".join(args)) or kube(["kubectl", *args]).returncode == 0, lambda note: None, 1,
    )
    assert ran[0] == fix["proposed_command"] and kube.limit("web", NS, container="web") == "288Mi"


@pytest.mark.parametrize("report, command", [
    ({"memory_limit_mb": 32.0}, "statefulset/web -n shop -c web --limits=memory=288Mi"),
    ({}, "statefulset/web -n shop -c web --limits=memory=<new limit>"),  # agents before 1.24
], ids=["reported", "an older agent"])
def test_a_fix_somebody_starts_says_it_too(cluster, monkeypatch, report, command):
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda *a, **k: {"enabled": False})
    failing = {**_issue(pod_name="web-0", owner_kind="StatefulSet"), **report}
    cluster.push({"cluster_name": "mem", "agent_version": "1.24.0", "problematic_pods_count": 1, "issues": [failing], "deployments": []})
    assert cluster.waiting() == []
    res = client.post(f"/api/v1/clusters/{cluster.id}/self-heal", params={"pod_name": "web-0", "namespace": NS, "action": "scale_memory"})
    assert res.status_code == 200, res.text
    [fix] = cluster.waiting()
    assert fix["proposed_command"] == f"kubectl set resources {command}"
    assert fix["target_memory_limit"] == ("288Mi" if report else None)
    assert fix["rollback_plan"]["undo"] == UNDO.format(" (32Mi)" if report else "", "web")


@pytest.mark.parametrize("dry_run", [None, {"state": "PASSED", "workload": "deployment/web", "container": "web", "memory_limit": "288Mi"}], ids=["no dry run", "dry run passed"])
@pytest.mark.parametrize("issues, named", [
    ([{"memory_limit_mb": 32.0}], " (32Mi)"),
    ([{"memory_limit_mb": 1000.7}], " (1001Mi)"),
    ([{"memory_limit_mb": 64.0, "pod_name": "web-7b89f5d69-other"}, {"memory_limit_mb": 32.0}], " (32Mi)"),
    ([{"memory_limit_mb": 64.0, "namespace": "billing"}, {"memory_limit_mb": 32.0}], " (32Mi)"),
    ([{"memory_limit_mb": 0}], ""),
    ([{"memory_limit_mb": "a lot"}], ""),
    ([{}], ""),
    ([], ""),
    ("nonsense", ""),
    (["nonsense"], ""),
])
def test_the_undo_names_the_old_limit_and_never_the_new_one(issues, named, dry_run):
    reported = [_issue(**i) if isinstance(i, dict) else i for i in issues] if isinstance(issues, list) else issues
    running = [{"name": "web", "namespace": NS, "replicas": 1, "ready_replicas": 0, "revision": "1"}]
    report = ClusterDB(id="c", name="c", org_id="o", raw_telemetry_json=json.dumps({"deployments": running, "issues": reported}))
    act = RemediationActionDB(id="a", cluster_id="c", org_id="o", action_type="scale_memory", pod_name="web-7b89f5d69-x92kl", namespace=NS,
                              status="PENDING_APPROVAL", target_memory_limit="288Mi")
    plan = build_rollback_plan(act, build_preview(act, report), dry_run)
    assert plan["undo"] == UNDO.format(named, "deployment/web")
    assert plan["undo_commands"] == ["kubectl rollout undo deployment/web -n shop --to-revision=1"]


def test_numbers_that_arent_any_do_no_harm(cluster):
    """What an agent sends is stored and shown to people: nonsense must not break the page of the cluster."""
    for bad in ("lots", [1], {"a": 1}, -5, 1e300, True):
        cluster.push({"cluster_name": "mem", "agent_version": "1.24.0", "problematic_pods_count": 1, "deployments": [],
                      "issues": [_issue(memory_limit_mb=bad, largest_node_memory_mb=bad)]})
        shown = cluster.issue()
        assert (shown["memory_limit_mb"], shown["largest_node_memory_mb"], shown["fix_plan"]["target_size"]) == (None, None, None)


def test_a_memory_fix_for_another_problem_keeps_its_own_words(cluster, monkeypatch):
    """Somebody can raise the memory of an app that fails for another reason: the plan of that problem says nothing about it."""
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda *a, **k: {"enabled": False})
    crash = _issue(status="CrashLoopBackOff", last_reason="Error (exit code 1)", memory_limit_mb=32.0)
    cluster.push({"cluster_name": "mem", "agent_version": "1.24.0", "problematic_pods_count": 1, "issues": [crash], "deployments": []})
    pod = crash["pod_name"]
    assert client.post(f"/api/v1/clusters/{cluster.id}/self-heal", params={"pod_name": pod, "namespace": NS, "action": "scale_memory"}).status_code == 200
    [fix] = cluster.waiting()
    assert "kubectl set resources deployment/web -n shop" in fix["proposed_command"] and "rollout" not in fix["proposed_command"]


def test_nothing_waits_for_approval_that_cant_work(scan, cluster):
    cluster.push(scan(_pod(_container(limit=None))))
    assert cluster.waiting() == []
    shown = cluster.issue()
    assert shown["fix_plan"]["automatic"] is False and "has no memory limit" in shown["fix_plan"]["problem"]
