"""Roadmap item 19, part A: a fix waiting for approval shows what it would change (preview) and whether Kubernetes
would accept it (the agent's server-side dry run). A dry run's signature never lets an agent make the change."""

import copy
import hashlib
import itertools
import json
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.agent import push_agent as pa
from app.api.auth import require_current_user
from app.core.action_signing import DRY_RUN_MESSAGE_PREFIX, MESSAGE_PREFIX, action_message, ed25519_signature_fields
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, RemediationActionDB, UserDB
from app.main import app
from app.services import remediation_preview as rp
from app.services.remediation_policy import evaluate_and_queue_remediation
from tests.action_keys import AGENT_TOKEN, signed
from tests.agent_fakes import FakeCluster, proc

client = TestClient(app)
NS = "shop"
POD = "web-7d9f8b6c5d-abcde"
_ids = itertools.count(1)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def dry_signed(task: dict, token: str = AGENT_TOKEN) -> dict:
    """`task` signed as the server signs a dry run."""
    return {**task, **ed25519_signature_fields(task, _hash(token), dry_run=True)}


def task(action, pod, ns="prod", **extra):
    return {"action_id": f"a-dry-{action}-{next(_ids)}", "action_type": action, "pod_name": pod, "namespace": ns,
            "requested_at": "2026-12-13T10:00:00+00:00", **extra}


# =========================================================================== the agent


@pytest.fixture
def k8s(monkeypatch):
    fake = FakeCluster()
    monkeypatch.setattr(pa.subprocess, "run", fake)
    monkeypatch.setattr(pa.time, "sleep", lambda s: None)
    return fake


@pytest.fixture
def reports(monkeypatch):
    """The reports the agent sends, as (endpoint, payload)."""
    sent = []
    monkeypatch.setattr(pa, "_post_agent_report", lambda url, endpoint, payload, token, what: sent.append((endpoint, payload)) or True)
    return sent


def restart_cmd(target: str, ns: str) -> str:
    """The dry run of a restart, as a pattern: the patch `kubectl rollout restart` makes (it has no --dry-run flag)."""
    annotations = '{"spec":{"template":{"metadata":{"annotations":{"kubectl.kubernetes.io/restartedAt":"'
    return (re.escape(f"kubectl patch {target} -n {ns} --type=merge -p {annotations}")
            + r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ" + re.escape('"}}}}} --dry-run=server'))


def matches(commands, patterns) -> bool:
    return len(commands) == len(patterns) and all(re.fullmatch(p, c) for p, c in zip(patterns, commands))


def dry_run(t):
    return pa.dry_run_remediation(dry_signed(t), "c1", "https://zelqora.example/api/v1/telemetry/push", token=AGENT_TOKEN)


def _changes(fake: FakeCluster) -> list[list[str]]:
    """The commands that would change something (anything but reads)."""
    return [c for c in fake.calls if c[1] in pa._MUTATING_VERBS]


def test_a_restart_is_checked_with_a_server_side_dry_run_and_nothing_changes(k8s, reports):
    pod = k8s.workload("checkout")
    before = copy.deepcopy(k8s.objects)
    report = dry_run(task("restart", pod))
    assert report["status"] == "PASSED"
    assert report["workload"] == "deployment/checkout"
    assert matches(report["commands"], [restart_cmd("deployment/checkout", "prod")]), report["commands"]
    assert "Nothing was changed" in report["details"]
    assert k8s.objects == before
    assert all("--dry-run=server" in c for c in _changes(k8s))
    assert reports == [("dry-run-result", report)]


def test_a_restart_is_checked_as_the_patch_kubectl_makes_not_with_rollout_restart(k8s, reports):
    """kubectl rollout restart has no --dry-run flag (found by the KinD job): a dry run with it always fails."""
    pod = k8s.workload("checkout")
    for action in ("restart", "coredns_reload"):
        assert dry_run(task(action, pod))["status"] == "PASSED"
    assert not k8s.ran("rollout restart")
    assert k8s.ran("kubectl.kubernetes.io/restartedAt")


def test_every_action_sends_only_dry_run_changes(k8s, reports):
    k8s.node_memory = ["8Gi"]
    dep_pod = k8s.workload("checkout")
    k8s.pod("stuck-0", finalizers=["kubernetes.io/pvc-protection"])
    before = copy.deepcopy(k8s.objects)
    expected = {
        "rollback": re.escape("kubectl rollout undo deployment/checkout -n prod --dry-run=server"),
        "delete": re.escape(f"kubectl delete pod {dep_pod} -n prod --wait=false --dry-run=server"),
        "scale_memory": re.escape("kubectl set resources deployment/checkout -n prod -c app --limits=memory=512Mi --dry-run=server"),
        "coredns_reload": restart_cmd("deployment/coredns", "kube-system"),
    }
    for action, pattern in expected.items():
        report = dry_run(task(action, dep_pod))
        assert report["status"] == "PASSED", (action, report)
        assert matches(report["commands"], [pattern]), (action, report["commands"])
    report = dry_run(task("clear_finalizers", "stuck-0"))
    assert report["commands"] == [
        'kubectl patch pod stuck-0 -n prod --type=merge -p {"metadata":{"finalizers":null}} --dry-run=server'
    ]
    assert k8s.objects == before
    assert all("--dry-run=server" in c for c in _changes(k8s))


def test_a_memory_raise_reports_the_limit_it_would_set(k8s, reports):
    k8s.node_memory = ["8Gi"]
    pod = k8s.workload("checkout")
    report = dry_run(task("scale_memory", pod))
    assert (report["memory_limit"], report["container"]) == ("512Mi", "app")
    assert k8s.limit("checkout") == "256Mi"


def test_a_memory_raise_with_no_limit_to_raise_fails_without_a_change(k8s, reports):
    pod = k8s.workload("checkout", containers=[{"name": "app"}])
    report = dry_run(task("scale_memory", pod))
    assert report["status"] == "FAILED"
    assert "has no memory limit" in report["details"]
    assert _changes(k8s) == []


def test_an_on_delete_statefulset_also_checks_replacing_the_pod(k8s, reports):
    pod = k8s.workload("postgres", kind="StatefulSet", update_strategy="OnDelete")
    report = dry_run(task("restart", pod))
    assert report["status"] == "PASSED"
    assert matches(report["commands"], [
        restart_cmd("statefulset/postgres", "prod"),
        re.escape(f"kubectl delete pod {pod} -n prod --wait=false --dry-run=server"),
    ]), report["commands"]
    assert "OnDelete" in report["details"]
    assert ("pod", "prod", pod) in k8s.objects


def test_a_refusal_by_kubernetes_is_reported_with_how_to_allow_it(k8s, reports, monkeypatch):
    monkeypatch.setenv("RBAC_PROFILE", "readonly")
    pod = k8s.workload("checkout")
    k8s.fail.append(("restartedAt", proc(1, "", 'Error from server (Forbidden): deployments.apps "checkout" is forbidden')))
    report = dry_run(task("restart", pod))
    assert report["status"] == "FAILED"
    assert "Forbidden" in report["stderr"]
    assert "rbac.profile=remediation" in report["details"]
    assert "Nothing was changed" not in report["details"]


def test_an_admission_webhook_refusal_fails_the_dry_run(k8s, reports):
    pod = k8s.workload("checkout")
    k8s.fail.append(("rollout undo", proc(1, "", 'admission webhook "policy.example.com" denied the request')))
    report = dry_run(task("rollback", pod))
    assert report["status"] == "FAILED"
    assert "denied the request" in report["stderr"]


def test_a_pod_without_a_controller_fails_without_any_change(k8s, reports):
    k8s.pod("debug-shell")
    for action in ("restart", "rollback", "scale_memory", "delete"):
        report = dry_run(task(action, "debug-shell"))
        assert report["status"] == "FAILED"
        assert "isn't managed by a Deployment, StatefulSet or DaemonSet" in report["details"]
    assert _changes(k8s) == []


def test_unknown_actions_invalid_names_and_kubectl_errors_fail(k8s, reports):
    assert "Unknown action" in dry_run(task("format_disk", "web-1"))["details"]
    bad = dry_run(task("restart", "--all"))
    assert bad["status"] == "FAILED" and bad["details"].startswith("Security Guard:")
    pod = k8s.workload("checkout")
    k8s.fail.append(("restartedAt", TimeoutError("kubectl timed out")))
    timed_out = dry_run(task("restart", pod))
    assert timed_out["status"] == "FAILED" and "timed out" in timed_out["stderr"]
    assert _changes(k8s) == [c for c in _changes(k8s) if "--dry-run=server" in c]


def test_a_dry_run_signature_never_runs_a_fix(k8s, reports):
    pod = k8s.workload("checkout")
    t = task("restart", pod)
    ack = pa.execute_and_verify_remediation(dry_signed(t), "c1", token=AGENT_TOKEN)
    assert ack["status"] == "FAILED"
    assert "does not match" in ack["stderr"]
    assert _changes(k8s) == []
    # Stripped of anything that marks it a dry run, it still carries only a dry-run signature.
    assert pa.verify_action_ed25519(dry_signed(t), AGENT_TOKEN, pa.load_action_public_keys()) is not None


def test_a_fix_signature_cant_ask_for_a_dry_run(k8s, reports):
    pod = k8s.workload("checkout")
    report = pa.dry_run_remediation(signed(task("restart", pod)), "c1", token=AGENT_TOKEN)
    assert report["status"] == "FAILED"
    assert "Security Guard" in report["details"]
    assert k8s.calls == []


def test_a_dry_run_for_another_cluster_or_without_a_key_is_refused(k8s, reports, monkeypatch):
    pod = k8s.workload("checkout")
    other = pa.dry_run_remediation(dry_signed(task("restart", pod), token="tok_other_cluster_999"), "c1", token=AGENT_TOKEN)
    assert other["status"] == "FAILED" and "does not match" in other["details"]
    monkeypatch.setenv("ACTION_SIGNING_PUBLIC_KEYS", "")
    assert "no server public key" in dry_run(task("restart", pod))["details"]
    assert k8s.calls == []


def test_a_dry_run_does_not_use_up_the_fix(k8s, reports):
    """Dry runs aren't replay-checked: two of the same fix both run, and the fix itself is still accepted after."""
    pod = k8s.workload("checkout")
    t = task("restart", pod)
    assert dry_run(t)["status"] == "PASSED"
    assert dry_run(t)["status"] == "PASSED"
    assert pa.verify_action_ed25519(signed(t), AGENT_TOKEN, pa.load_action_public_keys()) is None


def test_the_signed_messages_are_domain_separated():
    t = {"action_id": "a1", "action_type": "restart", "pod_name": "p", "expires_at": 1, "key_id": "k"}
    fix, dry = action_message(t, "h"), action_message(t, "h", DRY_RUN_MESSAGE_PREFIX)
    assert fix.startswith(MESSAGE_PREFIX) and dry.startswith(DRY_RUN_MESSAGE_PREFIX)
    assert fix[len(MESSAGE_PREFIX):] == dry[len(DRY_RUN_MESSAGE_PREFIX):]
    assert pa.ed25519_action_message(t, "h", pa.ED25519_DRY_RUN_PREFIX) == dry


def test_one_dry_run_of_a_fix_runs_at_a_time(monkeypatch):
    started, release = threading.Event(), threading.Event()
    calls = []

    def slow(*args, **kwargs):
        calls.append(args[0]["action_id"])
        started.set()
        release.wait(5)

    monkeypatch.setattr(pa, "dry_run_remediation", slow)
    t = {"action_id": "a-dry-once"}
    assert pa.start_dry_run_task(t, "c1", "u", AGENT_TOKEN, None) is True
    assert started.wait(5)
    assert pa.start_dry_run_task(t, "c1", "u", AGENT_TOKEN, None) is False
    release.set()
    for _ in range(100):
        if "dry-run:a-dry-once" not in pa._RUNNING_ACTIONS:
            break
        threading.Event().wait(0.02)
    assert calls == ["a-dry-once"]
    assert "dry-run:a-dry-once" not in pa._RUNNING_ACTIONS


def test_the_report_goes_to_the_dry_run_endpoint(monkeypatch):
    urls = []

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(pa.urllib.request, "urlopen", lambda req, timeout: urls.append(req.full_url) or _Resp())
    assert pa._post_agent_report("https://z.example/api/v1/telemetry/push", "dry-run-result", {"action_id": "a"}, "t", "dry run")
    assert urls == ["https://z.example/api/v1/telemetry/dry-run-result"]


# =========================================================================== the preview


def _cluster_obj(deployments=None, agent_version="1.10.0", pushed=True, is_mock=True, mode="agent-push"):
    return ClusterDB(
        id="c-preview",
        name="preview",
        org_id="org-default",
        is_mock=is_mock,
        connection_mode=mode,
        raw_telemetry_json=json.dumps({"agent_version": agent_version, "deployments": deployments or []}),
        last_telemetry_pushed_at=(datetime.now(timezone.utc) - timedelta(seconds=30)) if pushed else None,
    )


def _act(action="restart", pod=POD, ns=NS, **extra):
    return RemediationActionDB(id="act-p", cluster_id="c-preview", org_id="org-default", action_type=action,
                               pod_name=pod, namespace=ns, status="PENDING_APPROVAL", **extra)


DEPLOYMENTS = [{"name": "web", "namespace": NS, "replicas": 3, "ready_replicas": 3, "strategy": "RollingUpdate",
                "image": "shop/web:1.4.2", "revision": "7"}]


def test_the_preview_says_what_changes_and_who_notices():
    p = rp.build_preview(_act("restart"), _cluster_obj(DEPLOYMENTS))
    assert (p["workload"], p["namespace"], p["pods_replaced"], p["replicas"], p["ready_replicas"]) == ("web", NS, 3, 3, 3)
    assert (p["image"], p["revision"], p["strategy"], p["cluster_wide"]) == ("shop/web:1.4.2", "7", "RollingUpdate", False)
    assert p["impact"]["level"] == "no_interruption_expected"
    assert "Restarts every pod of web" in p["change"]
    assert 25 <= p["data_age_seconds"] <= 120


def test_the_preview_of_each_action():
    rollback = rp.build_preview(_act("rollback"), _cluster_obj(DEPLOYMENTS))
    assert "from revision 7 to its previous revision" in rollback["change"]
    delete = rp.build_preview(_act("delete"), _cluster_obj(DEPLOYMENTS))
    assert delete["pods_replaced"] == 1 and f"Deletes pod {POD}" in delete["change"]
    fin = rp.build_preview(_act("clear_finalizers"), _cluster_obj(DEPLOYMENTS))
    assert fin["pods_replaced"] == 0 and fin["impact"] is None and "skipped" in fin["change"]
    dns = rp.build_preview(_act("coredns_reload"), _cluster_obj())
    assert (dns["workload"], dns["namespace"], dns["cluster_wide"]) == ("coredns", "kube-system", True)
    mem = rp.build_preview(_act("scale_memory", target_memory_limit="768Mi"), _cluster_obj(DEPLOYMENTS))
    assert "to 768Mi" in mem["change"]
    unknown_target = rp.build_preview(_act("scale_memory"), _cluster_obj(DEPLOYMENTS))
    assert "by 50%" in unknown_target["change"]
    assert "Runs 'mystery'" in rp.build_preview(_act("mystery"), _cluster_obj())["change"]


def test_the_preview_without_deployment_data():
    p = rp.build_preview(_act("restart"), _cluster_obj([]))
    assert p["pods_replaced"] is None and p["replicas"] is None
    assert p["impact"]["level"] == "unknown"
    bare = rp.build_preview(_act("restart"), None)
    assert bare["data_age_seconds"] is None and bare["workload"] == "web"
    broken = _cluster_obj()
    broken.raw_telemetry_json = "{not json"
    assert rp.build_preview(_act("restart"), broken)["pods_replaced"] is None


def test_a_single_copy_deployment_warns_of_an_interruption():
    single = [{**DEPLOYMENTS[0], "replicas": 1, "ready_replicas": 1}]
    assert rp.build_preview(_act("restart"), _cluster_obj(single))["impact"]["level"] == "interruption_possible"


def test_when_a_dry_run_is_not_possible():
    assert rp.dry_run_unavailable_reason(None) == "The cluster no longer exists."
    assert "No agent runs" in rp.dry_run_unavailable_reason(_cluster_obj(pushed=False))
    assert "No agent runs" in rp.dry_run_unavailable_reason(_cluster_obj(is_mock=False, mode="kubeconfig"))
    old = rp.dry_run_unavailable_reason(_cluster_obj(agent_version="1.9.1"))
    assert "(1.9.1) can't do dry runs: update it to 1.10.0" in old
    assert rp.dry_run_unavailable_reason(_cluster_obj()) is None
    view = rp.dry_run_view(_act(), _cluster_obj(agent_version="1.9.1"))
    assert view["state"] == "UNAVAILABLE" and "update it" in view["unavailable_reason"]
    assert rp.dry_run_view(_act(), _cluster_obj())["state"] == "NOT_RUN"
    garbled = _act(dry_run_status="PASSED", dry_run_result="{oops")
    assert rp.dry_run_view(garbled, _cluster_obj())["commands"] is None


# =========================================================================== the server


def _register_cluster(agent_version="1.10.0") -> dict:
    reg = client.post("/api/v1/clusters", json={"name": f"dry-{uuid.uuid4().hex[:6]}", "is_mock": True})
    assert reg.status_code == 200
    data = reg.json()
    cluster = {"id": data["cluster_id"], "token": data["agent_token"]}
    _push(cluster, agent_version)
    with SessionLocal() as db:
        cluster["org"] = db.query(ClusterDB).filter(ClusterDB.id == cluster["id"]).first().org_id
    return cluster


def _push(cluster, agent_version="1.10.0") -> dict:
    payload = {"cluster_id": cluster["id"], "cluster_name": "dry", "agent_version": agent_version,
               "problematic_pods_count": 0, "issues": [], "deployments": DEPLOYMENTS}
    res = client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": cluster["token"]})
    assert res.status_code == 200, res.text
    return res.json()


def _queue(cluster, action="restart") -> str:
    with SessionLocal() as db:
        res = evaluate_and_queue_remediation(db, cluster["id"], cluster["org"], POD, NS, action,
                                             reason="test", respect_ai_toggle=False)
        db.commit()
    assert res["status"] == "PENDING_APPROVAL", res
    return res["action_id"]


def _row(act_id) -> RemediationActionDB:
    with SessionLocal() as db:
        row = db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).first()
        db.expunge(row)
        return row


def _set(act_id, **values):
    with SessionLocal() as db:
        row = db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).first()
        for k, v in values.items():
            setattr(row, k, v)
        db.commit()


def _listed(act_id) -> dict:
    items = client.get("/api/v1/remediations/approvals").json()["approvals"]
    return next(i for i in items if i["action_id"] == act_id)


def _report(cluster, sent_task, status="PASSED", token=None, **extra):
    body = {"action_id": sent_task["action_id"], "cluster_id": cluster["id"], "requested_at": sent_task["requested_at"],
            "status": status, "commands": ["kubectl rollout restart deployment/web -n shop --dry-run=server"],
            "workload": "deployment/web", "details": "ok", **extra}
    return client.post("/api/v1/telemetry/dry-run-result", json=body,
                       headers={"X-Zelqora-Agent-Token": token or cluster["token"]})


def test_a_fix_waiting_for_approval_gets_a_dry_run_with_the_next_push():
    cluster = _register_cluster()
    act_id = _queue(cluster)
    assert _row(act_id).dry_run_status == "REQUESTED"
    assert _listed(act_id)["dry_run"]["state"] == "REQUESTED"

    sent = _push(cluster)["dry_run_actions"]
    assert [t["action_id"] for t in sent] == [act_id]
    t = sent[0]
    assert (t["action_type"], t["pod_name"], t["namespace"]) == ("restart", POD, NS)
    keys = pa.load_action_public_keys()
    assert pa.verify_dry_run_ed25519(t, cluster["token"], keys) is None
    assert pa.verify_action_ed25519(t, cluster["token"], keys) is not None
    assert _row(act_id).dry_run_status == "SENT"
    assert _push(cluster)["dry_run_actions"] == []  # sent once

    res = _report(cluster, t)
    assert res.json() == {"status": "RECORDED", "action_id": act_id}
    listed = _listed(act_id)
    assert listed["dry_run"]["state"] == "PASSED"
    assert listed["dry_run"]["commands"] == ["kubectl rollout restart deployment/web -n shop --dry-run=server"]
    assert listed["preview"]["pods_replaced"] == 3
    assert listed["preview"]["impact"]["level"] == "no_interruption_expected"


def test_an_agent_too_old_for_dry_runs_gets_none():
    cluster = _register_cluster(agent_version="1.9.1")
    act_id = _queue(cluster)
    assert _row(act_id).dry_run_status is None
    _set(act_id, dry_run_status="REQUESTED", dry_run_requested_at=datetime.now(timezone.utc))
    assert _push(cluster, agent_version="1.9.1")["dry_run_actions"] == []
    assert _row(act_id).dry_run_status == "REQUESTED"


def test_a_late_or_stale_report_is_not_kept():
    cluster = _register_cluster()
    act_id = _queue(cluster)
    t = _push(cluster)["dry_run_actions"][0]
    older = {**t, "requested_at": "2026-01-01T00:00:00+00:00"}
    assert _report(cluster, older).json()["status"] == "IGNORED"
    assert client.post(f"/api/v1/remediations/{act_id}/approve").status_code == 200
    assert _report(cluster, t).json()["status"] == "IGNORED"
    assert _row(act_id).dry_run_status == "SENT"


def test_the_report_endpoint_checks_the_agent_and_the_fix():
    cluster = _register_cluster()
    other = _register_cluster()
    act_id = _queue(cluster)
    t = _push(cluster)["dry_run_actions"][0]
    no_token = client.post("/api/v1/telemetry/dry-run-result", json={"action_id": act_id, "requested_at": "x", "status": "PASSED"})
    assert no_token.status_code == 401
    assert _report(cluster, t, token="tok_not_a_real_token_000").status_code == 403
    # Another cluster's agent can't report on this fix, nor learn that it exists.
    foreign = _report(other, t, cluster_id=None)
    assert foreign.status_code == 404
    assert _report(cluster, {**t, "action_id": "act-nope"}).status_code == 404
    assert _report(cluster, t, status="COMPLETED").status_code == 422
    # Up to 20 commands (a runbook of 10 steps, v4 item 20); more are refused.
    assert _report(cluster, t, commands=["x"] * 21).status_code == 422
    assert _report(cluster, t, stderr="e" * 2001).status_code == 422
    assert _row(act_id).dry_run_status == "SENT"


def test_someone_can_ask_for_a_dry_run_again_once_answered_or_unanswered():
    cluster = _register_cluster()
    act_id = _queue(cluster)
    busy = client.post(f"/api/v1/remediations/{act_id}/dry-run")
    assert busy.status_code == 409 and "already waiting" in busy.json()["detail"]

    _set(act_id, dry_run_requested_at=datetime.now(timezone.utc) - timedelta(minutes=10))
    assert _listed(act_id)["dry_run"]["state"] == "NO_ANSWER"
    again = client.post(f"/api/v1/remediations/{act_id}/dry-run")
    assert again.status_code == 200, again.text
    assert again.json()["dry_run"]["state"] == "REQUESTED"
    with SessionLocal() as db:
        audit = db.query(AuditLogDB).filter(AuditLogDB.action == "REMEDIATION_DRY_RUN", AuditLogDB.details.contains(act_id)).all()
    assert len(audit) == 1

    t = _push(cluster)["dry_run_actions"][0]
    _report(cluster, t, status="FAILED", stderr="Error from server (Forbidden)")
    assert _listed(act_id)["dry_run"]["state"] == "FAILED"
    assert client.post(f"/api/v1/remediations/{act_id}/dry-run").status_code == 200
    assert _row(act_id).dry_run_result is None


def test_a_dry_run_is_only_for_a_fix_waiting_for_approval_on_a_cluster_that_can_run_it():
    cluster = _register_cluster()
    act_id = _queue(cluster)
    assert client.post("/api/v1/remediations/act-missing/dry-run").status_code == 404
    assert client.post(f"/api/v1/remediations/{act_id}/reject").status_code == 200
    decided = client.post(f"/api/v1/remediations/{act_id}/dry-run")
    assert decided.status_code == 409 and "waiting for approval" in decided.json()["detail"]
    assert _listed(act_id)["preview"] is None

    old = _register_cluster(agent_version="1.9.1")
    old_act = _queue(old)
    refused = client.post(f"/api/v1/remediations/{old_act}/dry-run")
    assert refused.status_code == 409 and "update it to 1.10.0" in refused.json()["detail"]
    assert _listed(old_act)["dry_run"]["state"] == "UNAVAILABLE"


def _as(user: UserDB):
    app.dependency_overrides[require_current_user] = lambda: user


def test_only_operators_of_the_fixs_organization_can_ask_for_a_dry_run():
    cluster = _register_cluster()
    act_id = _queue(cluster)
    _set(act_id, dry_run_requested_at=datetime.now(timezone.utc) - timedelta(minutes=10))
    try:
        _as(UserDB(id="usr-dry-viewer", email="v@zelqora.io", org_id=cluster["org"], role="viewer"))
        assert client.post(f"/api/v1/remediations/{act_id}/dry-run").status_code == 403
        _as(UserDB(id="usr-dry-other", email="o@zelqora.io", org_id="org-other-tenant", role="admin"))
        assert client.post(f"/api/v1/remediations/{act_id}/dry-run").status_code == 404
        assert all(i["action_id"] != act_id for i in client.get("/api/v1/remediations/approvals").json()["approvals"])
    finally:
        app.dependency_overrides.pop(require_current_user, None)
    assert _row(act_id).dry_run_status == "REQUESTED"


def test_the_agent_and_server_together(k8s, monkeypatch):
    """A fix queued for approval, the push that sends its dry run, the agent's dry run in a cluster, and its report."""
    cluster = _register_cluster()
    act_id = _queue(cluster)
    k8s.workload("web", ns=NS, pod_name=POD)
    t = _push(cluster)["dry_run_actions"][0]

    def post(url, endpoint, payload, token, what):
        res = client.post(f"/api/v1/telemetry/{endpoint}", json=payload, headers={"X-Zelqora-Agent-Token": token})
        assert res.status_code == 200, res.text
        return True

    monkeypatch.setattr(pa, "_post_agent_report", post)
    report = pa.dry_run_remediation(t, "dry", "https://z.example/api/v1/telemetry/push", cluster["token"], cluster["id"])
    assert report["status"] == "PASSED"
    dry = _listed(act_id)["dry_run"]
    assert dry["state"] == "PASSED"
    assert dry["workload"] == "deployment/web"
    assert matches(dry["commands"], [restart_cmd("deployment/web", NS)]), dry["commands"]
    assert _row(act_id).status == "PENDING_APPROVAL"
    assert all("--dry-run=server" in c for c in _changes(k8s))
