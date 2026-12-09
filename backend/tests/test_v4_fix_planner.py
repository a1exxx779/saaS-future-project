"""Roadmap item 23: the self-heal button applies the fix that matches the error, and reports what really happened.

One case per error type: what the plan says is wrong, which action (if any) runs, and that no automatic fix is
offered where none would help. Then the API, the agent-result handling and the policy rules around it.
"""

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.db.database import SessionLocal
from app.db.models import ClusterDB, ClusterTokenDB, IncidentDB, RemediationActionDB, UserDB
from app.main import app
from app.services.ai_copilot import diagnose_pod_issue
from app.services.fix_planner import (
    AGENT_DISCONNECTED,
    CLUSTER_UNREACHABLE,
    CONFIG_MISSING,
    CRASH_AFTER_ROLLOUT,
    CRASH_LOOP,
    IMAGE_ACCESS_DENIED,
    IMAGE_NOT_FOUND,
    NODE_LOST,
    NOT_A_DEPLOYMENT,
    OOM_KILLED,
    PROBE_FAILING,
    STUCK_TERMINATING,
    UNRECOGNIZED,
    UNSCHEDULABLE,
    classify_agent_result,
    plan_fix,
    same_workload,
)
from app.services.remediation_policy import evaluate_and_queue_remediation, upsert_cluster_policy
from app.services.self_healing import compute_scaled_memory_limit, execute_self_healing

client = TestClient(app)
POD = "checkout-api-7b89f5d69-x92kl"


def _dep(replicas=2, ready=2, revision="3", updated=None, name="checkout-api", namespace="prod"):
    return {
        "name": name,
        "namespace": namespace,
        "replicas": replicas,
        "ready_replicas": ready,
        "updated_replicas": replicas if updated is None else updated,
        "revision": revision,
        "strategy": "RollingUpdate",
    }


def _issue(status, **kw):
    return {"pod_name": POD, "namespace": "prod", "status": status, "container_name": "app", **kw}


@pytest.mark.parametrize(
    "issue, deployments, kind, action",
    [
        # Out of memory: the agent reports exit 137 as status OOMKilled.
        (_issue("OOMKilled", last_reason="Exit code 137", message="Exit code 137: OOMKilled"), [_dep()], OOM_KILLED, "scale_memory"),
        # A crash loop whose last exit was an OOM kill.
        (_issue("CrashLoopBackOff", last_reason="OOMKilled", restart_count=5), [_dep()], OOM_KILLED, "scale_memory"),
        # Exit 137 from a failed liveness probe is not an OOM: more memory wouldn't help.
        (_issue("OOMKilled", last_reason="Exit code 137", message="Exit code 137: Error",
                recent_events=["Liveness probe failed: HTTP probe failed with statuscode: 500"]), [_dep()], PROBE_FAILING, None),
        # Crash loop while a new revision rolls out and older copies still run: roll back.
        (_issue("CrashLoopBackOff", restart_count=6), [_dep(replicas=3, ready=2, updated=1)], CRASH_AFTER_ROLLOUT, "rollback"),
        # Plain crash loop: a restart is all that can run, and the plan says it may not help.
        (_issue("CrashLoopBackOff", restart_count=6), [_dep()], CRASH_LOOP, "restart"),
        (_issue("ErrImagePull", message='failed to pull image "x:v9": manifest unknown'), [_dep()], IMAGE_NOT_FOUND, "rollback"),
        (_issue("ImagePullBackOff", message="pull access denied, repository does not exist or may require authorization: unauthorized"),
         [_dep()], IMAGE_ACCESS_DENIED, None),
        # A bad image on the first revision: there is nothing to roll back to.
        (_issue("ErrImagePull", message="manifest unknown"), [_dep(revision="1")], IMAGE_NOT_FOUND, None),
        (_issue("CreateContainerConfigError", message='secret "db-password" not found'), [_dep()], CONFIG_MISSING, None),
        (_issue("Pending", recent_events=["0/3 nodes are available: 3 Insufficient memory."]), [_dep()], UNSCHEDULABLE, None),
        (_issue("Terminating"), [_dep()], STUCK_TERMINATING, "clear_finalizers"),
        # "Unknown" means the node stopped reporting, not a stuck finalizer.
        (_issue("Unknown"), [_dep()], NODE_LOST, None),
        # "502" in a message used to mean "reload CoreDNS".
        (_issue("Degraded", message="upstream returned 502"), [_dep()], UNRECOGNIZED, None),
        # Pods outside any reported Deployment (StatefulSet, DaemonSet): the agent can only change Deployments.
        ({**_issue("CrashLoopBackOff", restart_count=3), "pod_name": "postgres-0"}, [_dep()], NOT_A_DEPLOYMENT, None),
        ({"pod_name": "k8s-api-server", "namespace": "kube-system", "status": "Unreachable"}, [], CLUSTER_UNREACHABLE, None),
        ({"pod_name": "outbound-daemon", "namespace": "zelqora-agent", "status": "HeartbeatLost"}, [], AGENT_DISCONNECTED, None),
    ],
)
def test_each_error_gets_the_fix_that_matches_it(issue, deployments, kind, action):
    plan = plan_fix(issue, deployments)
    assert plan["kind"] == kind
    assert plan["action"] == action
    assert plan["automatic"] is (action is not None)
    assert plan["problem"] and plan["fix"] and plan["command"]
    if action in ("restart", "rollback", "scale_memory"):
        assert "deployment/checkout-api -n prod" in plan["command"]


def test_plan_names_what_is_missing_or_blocking():
    assert "db-password" in plan_fix(_issue("CreateContainerConfigError", message='secret "db-password" not found'))["problem"]
    assert "Insufficient memory" in plan_fix(_issue("Pending", recent_events=["0/3 nodes are available: 3 Insufficient memory."]))["problem"]
    crash = plan_fix(_issue("CrashLoopBackOff", restart_count=2, log_tail="starting\npanic: dial tcp 10.0.0.5:5432: connect refused"))
    assert "panic: dial tcp" in crash["problem"]
    assert crash["may_not_help"] is True


def test_finalizers_need_a_persons_ok_and_memory_targets_the_crashing_container():
    assert plan_fix(_issue("Terminating"))["needs_approval"] is True
    assert "-c app" in plan_fix(_issue("OOMKilled", last_reason="Exit code 137"), [_dep()])["command"]


def test_without_deployment_data_the_pod_name_is_used():
    plan = plan_fix(_issue("OOMKilled", last_reason="Exit code 137"), [])
    assert plan["action"] == "scale_memory"
    assert "deployment/checkout-api" in plan["command"]


def test_owner_reported_by_the_agent_decides_the_target():
    # Agents from 1.2 send the pod's controller: a StatefulSet is fixed through the StatefulSet.
    sts = _issue("CrashLoopBackOff", last_reason="OOMKilled", owner_kind="StatefulSet", owner_name="postgres")
    plan = plan_fix({**sts, "pod_name": "postgres-0"}, [])
    assert plan["kind"] == OOM_KILLED and plan["action"] == "scale_memory"
    assert "statefulset/postgres -n prod" in plan["command"]
    # A pod with no controller can't be fixed by changing a workload, whatever the deployment report says.
    bare = plan_fix(_issue("CrashLoopBackOff", restart_count=4, owner_kind="", owner_name=""), [_dep()])
    assert bare["kind"] == NOT_A_DEPLOYMENT and bare["action"] is None
    assert "Deployment, StatefulSet or DaemonSet" in bare["problem"] + bare["fix"]
    # An Argo Rollout's pods are reported as their ReplicaSet: no Deployment to restart, so no button that fails.
    argo = plan_fix(_issue("CrashLoopBackOff", restart_count=4, owner_kind="ReplicaSet", owner_name="checkout-api-6d5f8"), [_dep()])
    assert argo["kind"] == NOT_A_DEPLOYMENT and argo["action"] is None
    # The reported Deployment wins over a guess from the pod name.
    dep = plan_fix(_issue("CrashLoopBackOff", restart_count=4, owner_kind="Deployment", owner_name="checkout-api"), [])
    assert dep["action"] == "restart" and "deployment/checkout-api -n prod" in dep["command"]
    odd = _issue("ImagePullBackOff", message="manifest unknown: not found", owner_kind="Deployment", owner_name="web", pod_name="web-6c5d-abcde")
    plan = plan_fix(odd, [{"name": "web", "namespace": "prod", "revision": 2}])
    assert plan["action"] == "rollback" and "deployment/web -n prod" in plan["command"]


def test_built_in_diagnosis_is_the_plan():
    diag = diagnose_pod_issue(pod_name=POD, namespace="prod", status="Pending",
                              recent_events=["0/3 nodes are available: 3 Insufficient cpu."])
    assert diag["action_type"] is None
    assert diag["fix_plan"]["kind"] == UNSCHEDULABLE
    assert diag["blast_radius"] == []


def test_memory_is_never_lowered_to_a_guessed_value():
    # Unknown current limit: no fixed target, so the agent raises the live limit instead of setting 512Mi.
    assert compute_scaled_memory_limit(None) == (None, None)
    assert compute_scaled_memory_limit(0) == (None, None)
    assert compute_scaled_memory_limit(2048) == ("3072Mi", "1536Mi")
    preview = execute_self_healing("c", POD, "prod", "scale_memory", dry_run=True)
    assert "512Mi" not in preview["proposed_command"]
    assert "current limit x 1.5" in preview["proposed_command"]


@pytest.mark.parametrize(
    "action, status, verified, rolled_back, cmd, expected",
    [
        ("restart", "COMPLETED", True, False, "kubectl rollout restart deployment/a -n p", "COMPLETED"),
        ("restart", "COMPLETED", False, False, "kubectl rollout restart deployment/a -n p", "UNVERIFIED"),
        # Older agents replace a failed rollback with a pod delete and still say COMPLETED.
        ("rollback", "COMPLETED", True, False, "kubectl delete pod -n p -- a-1", "UNVERIFIED"),
        ("scale_memory", "COMPLETED", True, False, "kubectl delete pod -n p -- a-1", "UNVERIFIED"),
        ("delete", "COMPLETED", True, False, "kubectl delete pod -n p -- a-1", "COMPLETED"),
        # Agents from 1.3 replace the pod of an OnDelete StatefulSet after the change: that is the fix, not a fallback.
        ("scale_memory", "COMPLETED", True, False,
         "kubectl set resources statefulset/db -n p -c app --limits=memory=304Mi && kubectl delete pod db-0 -n p --wait=false",
         "COMPLETED"),
        ("rollback", "COMPLETED", True, False,
         "kubectl rollout undo statefulset/db -n p && kubectl delete pod db-0 -n p --wait=false", "COMPLETED"),
        ("restart", "COMPLETED", True, True, "kubectl rollout restart deployment/a -n p", "FAILED"),
        ("restart", "FAILED", False, False, "", "FAILED"),
    ],
)
def test_agent_results_count_as_fixed_only_when_verified(action, status, verified, rolled_back, cmd, expected):
    assert classify_agent_result(action, status, verified, rolled_back, cmd)[0] == expected


def test_same_workload_matches_pods_of_one_deployment_only():
    assert same_workload("api-7b89f5d69-x92kl", "api-7b89f5d69-zz9qq")
    assert not same_workload("api-7b89f5d69-x92kl", "api-gateway-6c9d8f7b5-ab12c")
    assert not same_workload(None, "api")


def _ack_setup(db, action_type, pod="checkout-api-7b89f5d69-x92kl"):
    cid = f"c-fp-{uuid.uuid4().hex[:8]}"
    raw = f"tok_fp_{uuid.uuid4().hex}"
    db.add_all([
        ClusterDB(id=cid, name="FP", org_id="org-default", connection_mode="agent-push"),
        ClusterTokenDB(cluster_id=cid, token_hash=hashlib.sha256(raw.encode()).hexdigest(), token_prefix=raw[:8], is_revoked=False),
        IncidentDB(cluster_id=cid, org_id="org-default", cluster_name="FP", issue_type="CrashLoopBackOff",
                   namespace="prod", pod_name=pod, status="ACTIVE"),
        # Another app whose name starts the same way must not be resolved by this fix.
        IncidentDB(cluster_id=cid, org_id="org-default", cluster_name="FP", issue_type="CrashLoopBackOff",
                   namespace="prod", pod_name="checkout-api-gateway-6c9d8f7b5-ab12c", status="ACTIVE"),
        RemediationActionDB(id=f"act-{cid}", cluster_id=cid, org_id="org-default", action_type=action_type,
                            pod_name=pod, namespace="prod", status="DISPATCHED"),
    ])
    db.commit()
    return cid, raw


def _cleanup(db, cid):
    db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).delete()
    db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).delete()
    db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id == cid).delete()
    db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
    db.commit()


@pytest.mark.parametrize(
    "verified, cmd, expected_status, resolved",
    [
        (True, "kubectl rollout undo deployment/checkout-api -n prod", "COMPLETED", True),
        (True, "kubectl delete pod -n prod -- checkout-api-7b89f5d69-x92kl", "UNVERIFIED", False),
        (False, "kubectl rollout undo deployment/checkout-api -n prod", "UNVERIFIED", False),
    ],
)
def test_ack_resolves_incidents_only_for_a_verified_fix(verified, cmd, expected_status, resolved):
    db = SessionLocal()
    cid, raw = _ack_setup(db, "rollback")
    try:
        res = client.post(
            "/api/v1/telemetry/remediation-ack",
            headers={"X-Zelqora-Agent-Token": raw},
            json={"action_id": f"act-{cid}", "cluster_id": cid, "cluster_name": "FP", "pod_name": POD,
                  "namespace": "prod", "action_type": "rollback", "status": "COMPLETED", "verified": verified,
                  "rolled_back": False, "executed_command": cmd},
        )
        assert res.status_code == 200
        db.expire_all()
        act = db.query(RemediationActionDB).filter(RemediationActionDB.id == f"act-{cid}").first()
        assert act.status == expected_status
        incs = {i.pod_name: i.status for i in db.query(IncidentDB).filter(IncidentDB.cluster_id == cid)}
        assert incs[POD] == ("RESOLVED" if resolved else "ACTIVE")
        assert incs["checkout-api-gateway-6c9d8f7b5-ab12c"] == "ACTIVE"
        if expected_status == "UNVERIFIED":
            assert "couldn't confirm" in act.verification_details or "deleted the pod instead" in act.verification_details
    finally:
        _cleanup(db, cid)
        db.close()


def _push(raw, cid, issues=()):
    return client.post(
        "/api/v1/telemetry/push",
        headers={"X-Zelqora-Agent-Token": raw},
        json={"cluster_id": cid, "cluster_name": "FP", "overall_status": "Healthy", "total_nodes": 1, "ready_nodes": 1,
              "total_pods": 3, "problematic_pods_count": len(issues), "issues": list(issues)},
    )


def test_a_fix_is_never_marked_done_because_its_pod_name_disappeared():
    # The restarted pod gets a new name, so its old name drops out of the issues while the agent is still
    # checking the new pods. That alone must not count as a fix.
    from app.api.telemetry_routes import UNREPORTED_ACTION_TIMEOUT_SECONDS

    db = SessionLocal()
    cid, raw = _ack_setup(db, "restart")
    act_id = f"act-{cid}"
    try:
        act = db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).first()
        act.dispatched_at = datetime.now(timezone.utc).isoformat()
        db.commit()
        assert _push(raw, cid).status_code == 200
        db.expire_all()
        assert db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).first().status == "DISPATCHED"

        # No report at all after the timeout: not confirmed, and never COMPLETED.
        act = db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).first()
        act.dispatched_at = (datetime.now(timezone.utc) - timedelta(seconds=UNREPORTED_ACTION_TIMEOUT_SECONDS + 60)).isoformat()
        db.commit()
        assert _push(raw, cid).status_code == 200
        db.expire_all()
        act = db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).first()
        assert act.status == "UNVERIFIED"
        assert "didn't report a result" in act.verification_details

        # A late report from the agent still decides the outcome.
        res = client.post(
            "/api/v1/telemetry/remediation-ack",
            headers={"X-Zelqora-Agent-Token": raw},
            json={"action_id": act_id, "cluster_id": cid, "cluster_name": "FP", "pod_name": POD, "namespace": "prod",
                  "action_type": "restart", "status": "COMPLETED", "verified": True, "rolled_back": False,
                  "executed_command": "kubectl rollout restart deployment/checkout-api -n prod"},
        )
        assert res.status_code == 200
        db.expire_all()
        assert db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).first().status == "COMPLETED"
    finally:
        _cleanup(db, cid)
        db.close()


def _with_user(org_id):
    user = UserDB(id=f"u-{uuid.uuid4().hex[:8]}", email=f"fp-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x",
                  role="admin", org_id=org_id)
    app.dependency_overrides[require_current_user] = lambda: user
    return user


def test_cluster_api_returns_one_plan_per_issue_and_demo_fixes_say_simulated():
    org_id = f"org-fp-{uuid.uuid4().hex[:6]}"
    cid = f"c-fp-{uuid.uuid4().hex[:6]}"
    telemetry = {
        "issues": [
            _issue("OOMKilled", last_reason="Exit code 137", restart_count=3),
            {**_issue("Pending", recent_events=["0/3 nodes are available: 3 Insufficient memory."]),
             "pod_name": "worker-6c9d8f7b5-ab12c"},
        ],
        "deployments": [_dep(), _dep(name="worker")],
    }
    prev = dict(app.dependency_overrides)
    _with_user(org_id)
    db = SessionLocal()
    try:
        db.add(ClusterDB(id=cid, org_id=org_id, name="FP", overall_status="Warning", is_mock=True,
                         raw_telemetry_json=json.dumps(telemetry)))
        db.commit()
        issues = {i["pod_name"]: i for i in client.get(f"/api/v1/clusters/{cid}").json()["issues"]}
        oom, pending = issues[POD], issues["worker-6c9d8f7b5-ab12c"]
        assert oom["fix_plan"]["action"] == oom["action_type"] == "scale_memory"
        assert oom["kubectl_fix_cmd"] == oom["fix_plan"]["command"]
        assert oom["restart_impact"]["level"] == "no_interruption_expected"
        assert pending["fix_plan"]["automatic"] is False and pending["action_type"] is None
        assert pending["restart_impact"] is None

        res = client.post(f"/api/v1/clusters/{cid}/self-heal?pod_name={POD}&namespace=prod&action=scale_memory").json()
        assert res["verification_state"] == "SIMULATED"
        assert "simulated" in res["message"].lower()
        act = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).first()
        db.refresh(act)
        assert act.status == "SIMULATED"
    finally:
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()
        db.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_kubeconfig_cluster_gets_the_command_instead_of_a_queue_that_never_runs():
    org_id = f"org-fp-{uuid.uuid4().hex[:6]}"
    cid = f"c-fp-{uuid.uuid4().hex[:6]}"
    prev = dict(app.dependency_overrides)
    _with_user(org_id)
    db = SessionLocal()
    try:
        db.add(ClusterDB(id=cid, org_id=org_id, name="Direct", overall_status="Warning", is_mock=False,
                         connection_mode="kubeconfig", kubeconfig_content="encrypted"))
        db.commit()
        res = client.post(f"/api/v1/clusters/{cid}/self-heal?pod_name={POD}&namespace=prod&action=restart").json()
        assert res["status"] == "MANUAL_REQUIRED"
        assert res["verification_state"] == "NEEDS_AGENT"
        assert res["suggested_fix"] == "kubectl rollout restart deployment/checkout-api -n prod"
        assert db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).count() == 0
    finally:
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()
        db.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_auto_heal_never_clears_finalizers_without_approval():
    db = SessionLocal()
    cid = f"c-fp-{uuid.uuid4().hex[:8]}"
    try:
        db.add(ClusterDB(id=cid, name="FP", org_id="org-default", is_mock=True))
        db.commit()
        upsert_cluster_policy(db, cluster_id=cid, org_id="org-default", mode="auto", allowed_actions=["*"],
                              allowed_namespaces=["*"], max_actions_per_hour=50)
        common = dict(db=db, cluster_id=cid, org_id="org-default", namespace="prod", respect_ai_toggle=False)
        by_ai = evaluate_and_queue_remediation(pod_name="stuck-1", action_type="clear_finalizers", **common)
        assert by_ai["status"] == "PENDING_APPROVAL"
        by_human = evaluate_and_queue_remediation(pod_name="stuck-2", action_type="clear_finalizers",
                                                  initiated_by="human", **common)
        assert by_human["status"] == "PENDING"
    finally:
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()
        db.close()


def test_one_open_fix_per_workload_but_per_pod_for_pod_actions():
    db = SessionLocal()
    cid = f"c-fp-{uuid.uuid4().hex[:8]}"
    try:
        db.add(ClusterDB(id=cid, name="FP", org_id="org-default", connection_mode="agent-push"))
        db.commit()
        common = dict(db=db, cluster_id=cid, org_id="org-default", namespace="prod", initiated_by="human",
                      respect_ai_toggle=False)
        first = evaluate_and_queue_remediation(pod_name="checkout-api-7b89f5d69-x92kl", action_type="restart", **common)
        assert first["status"] == "PENDING" and not first.get("deduplicated")
        # Another replica of the same Deployment: the open restart already covers it.
        twin = evaluate_and_queue_remediation(pod_name="checkout-api-7b89f5d69-q7rtz", action_type="scale_memory", **common)
        assert twin.get("deduplicated") and twin["action_id"] == first["action_id"]
        # A different app whose name starts the same way is a different workload.
        other = evaluate_and_queue_remediation(pod_name="checkout-api-gateway-6c9d8f7b5-ab12c", action_type="restart", **common)
        assert not other.get("deduplicated")
        # Pod-level fixes only collide with the same pod.
        stuck_a = evaluate_and_queue_remediation(pod_name="db-0", action_type="clear_finalizers", **common)
        stuck_b = evaluate_and_queue_remediation(pod_name="db-1", action_type="clear_finalizers", **common)
        assert not stuck_a.get("deduplicated") and not stuck_b.get("deduplicated")
        again = evaluate_and_queue_remediation(pod_name="db-0", action_type="purge_finalizers", **common)
        assert again.get("deduplicated") and again["action_id"] == stuck_a["action_id"]
    finally:
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()
        db.close()


def _chat(text, pods):
    import asyncio

    from app.services.ai_gateway import call_copilot_chat

    ctx = {"total_clusters": 1, "total_pods": 10, "crashing_pods": pods, "clusters_summary": "c (Warning)"}
    reply = asyncio.run(call_copilot_chat([{"role": "user", "content": text}], fleet_context=ctx,
                                          org_id=f"org-chat-{uuid.uuid4().hex[:6]}"))
    return reply["content"]


def test_copilot_proposes_the_same_fix_as_the_heal_button():
    pods = [
        {"pod_name": "worker-6c9d8f7b5-ab12c", "namespace": "jobs", "status": "Pending"},
        {"pod_name": POD, "namespace": "prod", "status": "CrashLoopBackOff", "restart_count": 4},
    ]
    content = _chat("why is checkout-api crashing?", pods)
    assert f"`{POD}`" in content
    assert "kubectl rollout restart deployment/checkout-api -n prod" in content
    assert "only helps if the cause was temporary" in content

    # No pod is out of memory: no made-up command against a made-up deployment.
    content = _chat("how do I fix an OOMKilled pod?", pods)
    assert "```" not in content
    assert "1024Mi" not in content
