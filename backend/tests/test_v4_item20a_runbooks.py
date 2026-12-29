"""Roadmap item 20, part A: runbooks, customer-defined fixes made of steps from a fixed set. They go through the same
policy, approval and signing as a single fix, the signature covers every step, and the agent (1.11.0) runs the steps
in order, verifying each change and stopping at the first failure."""

import hashlib
import json
import uuid

import pytest

from app.agent import push_agent as pa
from app.api.auth import require_current_user
from app.core.action_signing import (
    DRY_RUN_MESSAGE_PREFIX,
    MESSAGE_PREFIX,
    RUNBOOK_DRY_RUN_MESSAGE_PREFIX,
    RUNBOOK_MESSAGE_PREFIX,
    action_message,
    ed25519_signature_fields,
)
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, IncidentEventDB, RemediationActionDB, RunbookDB, UserDB
from app.main import app
from app.services import runbooks as rbs
from app.services.remediation_policy import upsert_cluster_policy
from tests.action_keys import AGENT_TOKEN, signed
from tests.agent_fakes import FakeCluster, container_status, proc
from tests.test_v4_item19a_dry_run import NS, POD, _listed, _push, _register_cluster, _row, client

RESTART_CHECK = [{"type": "restart"}, {"type": "wait", "seconds": 5}, {"type": "check_healthy"}]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# =========================================================================== the steps


def test_steps_are_kept_in_their_canonical_form():
    steps = rbs.normalize_steps([
        {"type": "scale_replicas", "replicas": 3},
        {"type": "scale_memory", "memory_limit": "768Mi"},
        {"type": "scale_memory"},
        {"type": "wait", "seconds": 30},
        {"type": "check_healthy"},
    ])
    assert steps[0] == {"type": "scale_replicas", "replicas": 3}
    assert steps[2] == {"type": "scale_memory"}
    assert rbs.step_policy_actions(steps) == ["scale_replicas", "scale_memory"]
    assert "Scale the workload to 3 copies" in rbs.steps_summary(steps)
    assert rbs.step_text({"type": "scale_replicas", "replicas": 1}).endswith("1 copy")
    assert "at least 768Mi" in rbs.step_text(steps[1])


@pytest.mark.parametrize(
    ("steps", "message"),
    [
        ([], "at least one step"),
        ("restart", "at least one step"),
        ([{"type": "restart"}] * 11, "at most 10 steps"),
        (["restart"], "must be an object"),
        ([{"type": "exec", "command": "rm -rf /"}], "unknown type 'exec'"),
        ([{"type": "restart", "command": "id"}], "unknown field(s) command"),
        ([{"type": "scale_replicas"}], "'replicas' must be a whole number from 1 to 50"),
        ([{"type": "scale_replicas", "replicas": 0}], "from 1 to 50"),
        ([{"type": "scale_replicas", "replicas": 51}], "from 1 to 50"),
        ([{"type": "scale_replicas", "replicas": True}], "from 1 to 50"),
        ([{"type": "scale_replicas", "replicas": "3"}], "from 1 to 50"),
        ([{"type": "restart"}, {"type": "wait", "seconds": 4}], "from 5 to 600"),
        ([{"type": "scale_memory", "memory_limit": "2Gi"}], "in Mi"),
        ([{"type": "scale_memory", "memory_limit": "512Mi\n"}], "in Mi"),
        ([{"type": "wait", "seconds": 60}, {"type": "check_healthy"}], "changes something"),
        ([{"type": "restart"}] + [{"type": "wait", "seconds": 600}] * 4, "at most 1800 seconds"),
    ],
)
def test_steps_outside_the_fixed_set_are_refused(steps, message):
    with pytest.raises(ValueError) as exc:
        rbs.normalize_steps(steps)
    assert message in str(exc.value)


def test_the_agent_checks_the_steps_with_the_same_rules():
    assert pa.validate_runbook_steps(rbs.normalize_steps(RESTART_CHECK)) is None
    assert pa.validate_runbook_steps([]) is not None
    assert pa.validate_runbook_steps([{"type": "restart"}] * 11) is not None
    assert pa.validate_runbook_steps([{"type": "exec"}]) is not None
    assert pa.validate_runbook_steps([{"type": "restart", "x": 1}]) is not None
    assert pa.validate_runbook_steps([{"type": "scale_replicas", "replicas": True}]) is not None
    assert pa.validate_runbook_steps([{"type": "wait", "seconds": 601}]) is not None
    assert pa.validate_runbook_steps([{"type": "scale_memory", "memory_limit": "1Gi"}]) is not None
    assert pa.validate_runbook_steps([{"type": "wait", "seconds": 600}] * 4) is not None


# =========================================================================== signing


def _runbook_task(steps=None, **extra):
    return {"action_id": f"act-rb-{uuid.uuid4().hex[:8]}", "cluster_id": "c1", "action_type": "runbook",
            "pod_name": "web-7b89f5d69-x92kl", "namespace": "prod",
            "runbook_steps": rbs.normalize_steps(steps or RESTART_CHECK), **extra}


def test_a_runbook_signature_covers_every_step_and_its_own_prefix():
    task = signed(_runbook_task())
    keys = pa.load_action_public_keys()
    assert pa.verify_action_ed25519(dict(task), AGENT_TOKEN, keys, prefix=pa.ED25519_RUNBOOK_PREFIX) is None
    pa._SEEN_ACTIONS.clear()
    # Any change to the steps breaks the signature: added, removed, reordered or with another value.
    for steps in (
        task["runbook_steps"] + [{"type": "delete_pod"}],
        task["runbook_steps"][:-1],
        list(reversed(task["runbook_steps"])),
        [{"type": "restart"}, {"type": "wait", "seconds": 600}, {"type": "check_healthy"}],
    ):
        assert pa.verify_action_ed25519({**task, "runbook_steps": steps}, AGENT_TOKEN, keys, prefix=pa.ED25519_RUNBOOK_PREFIX) \
            == "the Ed25519 signature does not match the fix"
    # Never accepted as a single fix (what every agent before 1.11.0 checks), nor as a dry run.
    assert pa.verify_action_ed25519(dict(task), AGENT_TOKEN, keys) == "the Ed25519 signature does not match the fix"
    assert pa.verify_dry_run_ed25519(dict(task), AGENT_TOKEN, keys) is not None
    assert pa.verify_dry_run_ed25519(dict(task), AGENT_TOKEN, keys, prefix=pa.ED25519_RUNBOOK_DRY_RUN_PREFIX) is not None


def test_a_fix_signature_cant_run_a_runbook():
    fix = signed({"action_id": "a-fix", "cluster_id": "c1", "action_type": "restart", "pod_name": "p", "namespace": "prod"})
    as_runbook = {**fix, "action_type": "runbook", "runbook_steps": [{"type": "delete_pod"}]}
    keys = pa.load_action_public_keys()
    assert pa.verify_action_ed25519(as_runbook, AGENT_TOKEN, keys, prefix=pa.ED25519_RUNBOOK_PREFIX) is not None


def test_the_four_signed_messages_are_domain_separated_and_match_the_agent():
    task = {**_runbook_task(), "expires_at": 1, "key_id": "k"}
    messages = {p: action_message(task, "h", p) for p in
                (MESSAGE_PREFIX, DRY_RUN_MESSAGE_PREFIX, RUNBOOK_MESSAGE_PREFIX, RUNBOOK_DRY_RUN_MESSAGE_PREFIX)}
    assert len(set(messages.values())) == 4
    assert b'"steps":[' in messages[RUNBOOK_MESSAGE_PREFIX] and b'"steps"' not in messages[MESSAGE_PREFIX]
    for prefix, agent_prefix in ((RUNBOOK_MESSAGE_PREFIX, pa.ED25519_RUNBOOK_PREFIX),
                                 (RUNBOOK_DRY_RUN_MESSAGE_PREFIX, pa.ED25519_RUNBOOK_DRY_RUN_PREFIX)):
        assert pa.ed25519_action_message(task, "h", agent_prefix) == messages[prefix]
    fields = ed25519_signature_fields(task, "h", dry_run=True)
    assert set(fields) == {"expires_at", "key_id", "signature_ed25519"}


# =========================================================================== the agent


@pytest.fixture
def k8s(monkeypatch):
    fake = FakeCluster()
    monkeypatch.setattr(pa.subprocess, "run", fake)
    monkeypatch.setattr(pa.time, "sleep", lambda s: None)
    monkeypatch.setenv("VERIFY_SETTLE_SECONDS", "0")
    monkeypatch.setenv("ROLLOUT_VERIFY_TIMEOUT", "5")
    return fake


@pytest.fixture
def acks(monkeypatch):
    sent = []
    monkeypatch.setattr(pa, "_post_remediation_ack", lambda url, payload, token: sent.append(payload) or True)
    return sent


def run_runbook(task):
    return pa.execute_runbook(signed(task), "c1", "https://z.example/api/v1/telemetry/push", token=AGENT_TOKEN)


def _commands(k8s):
    return [" ".join(c[1:]) for c in k8s.calls if c[1] not in ("get",) and c[1:3] != ["rollout", "status"]]


def test_the_steps_run_in_order_and_each_change_is_verified(k8s, acks):
    pod = k8s.workload("web")
    ack = run_runbook(_runbook_task(
        [{"type": "scale_replicas", "replicas": 3}, {"type": "restart"}, {"type": "wait", "seconds": 30}, {"type": "check_healthy"}],
        pod_name=pod,
    ))
    assert ack["status"] == "COMPLETED" and ack["verified"] is True and ack["rolled_back"] is False
    assert _commands(k8s) == [
        'patch deployment/web -n prod --type=merge -p {"spec":{"replicas":3}}',
        "rollout restart deployment/web -n prod",
    ]
    assert [s["status"] for s in ack["steps"]] == ["OK"] * 4
    assert "Step 3 (wait) done: Waited 30 s." in ack["verification_details"]
    assert ack["executed_command"].count("kubectl") == 2
    assert acks == [ack]


def test_a_change_whose_pods_never_get_ready_is_undone_and_the_run_stops(k8s, acks):
    pod = k8s.workload("web")
    k8s.fail.append(("rollout status", proc(1, "", "error: timed out waiting for the condition")))
    ack = run_runbook(_runbook_task([{"type": "restart"}, {"type": "scale_replicas", "replicas": 4}], pod_name=pod))
    assert ack["status"] == "FAILED" and ack["rolled_back"] is True
    assert k8s.ran("rollout undo deployment/web -n prod")
    assert not k8s.ran('"replicas":4')
    assert [s["status"] for s in ack["steps"]] == ["FAILED"]
    assert "the 1 step(s) after it didn't run" in ack["verification_details"]


def test_a_failing_health_check_stops_the_run(k8s, acks):
    now = pa.datetime.now(pa.timezone.utc).isoformat().replace("+00:00", "Z")
    pod = k8s.workload("web")
    k8s.set_pod_statuses("prod", "web", [container_status(restarts=4, last_reason="Error", finished_at=now)])
    ack = run_runbook(_runbook_task([{"type": "check_healthy"}, {"type": "restart"}], pod_name=pod))
    assert ack["status"] == "FAILED" and ack["verified"] is False and ack["rolled_back"] is False
    assert not k8s.ran("rollout restart")
    assert ack["steps"][0]["status"] == "FAILED"


def test_a_daemonset_has_no_replicas_to_set(k8s, acks):
    pod = k8s.workload("agent", kind="DaemonSet")
    ack = run_runbook(_runbook_task([{"type": "scale_replicas", "replicas": 2}], pod_name=pod))
    assert ack["status"] == "FAILED" and "no replica count" in ack["verification_details"]
    assert not k8s.ran("patch")


def test_a_memory_step_reports_the_new_limit_and_restarts_nothing_else(k8s, acks):
    pod = k8s.workload("api", containers=[{"name": "app", "resources": {"limits": {"memory": "256Mi"}}}])
    ack = run_runbook(_runbook_task([{"type": "scale_memory", "memory_limit": "1024Mi"}], pod_name=pod))
    assert ack["status"] == "COMPLETED"
    assert k8s.ran("set resources deployment/api -n prod -c app --limits=memory=1024Mi")


def test_a_tampered_or_replayed_runbook_changes_nothing(k8s, acks):
    pod = k8s.workload("web")
    task = signed(_runbook_task(pod_name=pod))
    tampered = {**task, "runbook_steps": [{"type": "delete_pod"}]}
    ack = pa.execute_runbook(tampered, "c1", "https://z.example/api/v1/telemetry/push", token=AGENT_TOKEN)
    assert ack["status"] == "FAILED" and "Security Guard" in ack["stderr"]
    assert pa.execute_runbook(task, "c1", "u", token=AGENT_TOKEN)["status"] == "COMPLETED"
    calls = len(k8s.calls)
    replay = pa.execute_runbook(task, "c1", "u", token=AGENT_TOKEN)
    assert replay["stderr"] == f"Security Guard: {pa.REPLAYED_ACTION}." and len(k8s.calls) == calls
    # The replay reports nothing: its result would overwrite the real run's.
    assert len(acks) == 2


def test_steps_the_agent_doesnt_run_are_refused_even_when_signed(k8s, acks):
    pod = k8s.workload("web")
    bad = _runbook_task(pod_name=pod)
    bad["runbook_steps"] = [{"type": "exec", "command": "id"}]
    ack = run_runbook(bad)
    assert ack["status"] == "FAILED" and "is not a known step" in ack["verification_details"]
    assert k8s.calls == []


def test_a_bad_name_or_a_pod_without_a_controller_changes_nothing(k8s, acks):
    assert run_runbook(_runbook_task(pod_name="Bad_Name"))["status"] == "FAILED"
    k8s.pod("lonely", "prod")
    ack = run_runbook(_runbook_task(pod_name="lonely"))
    assert ack["status"] == "FAILED" and "nothing to act on" in ack["verification_details"]
    assert _commands(k8s) == []


def test_an_error_while_running_stops_the_run(k8s, acks):
    pod = k8s.workload("web")
    k8s.fail.append(("rollout restart", RuntimeError("kubectl vanished")))
    ack = run_runbook(_runbook_task(pod_name=pod))
    assert ack["status"] == "FAILED" and "kubectl vanished" in ack["verification_details"]


def test_the_agent_runs_a_runbook_through_its_task_thread(monkeypatch):
    ran = []
    monkeypatch.setattr(pa, "execute_runbook", lambda *a, **k: ran.append("runbook"))
    monkeypatch.setattr(pa, "execute_and_verify_remediation", lambda *a, **k: ran.append("fix"))

    class _Now:
        def __init__(self, target, name, daemon):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(pa.threading, "Thread", _Now)
    assert pa.start_remediation_task({"action_id": "r1", "action_type": "runbook"}, "c", "u", "t", None)
    assert pa.start_remediation_task({"action_id": "f1", "action_type": "restart"}, "c", "u", "t", None)
    assert ran == ["runbook", "fix"]


def test_a_dry_run_of_a_runbook_checks_each_change_and_changes_nothing(k8s, monkeypatch):
    sent = []
    monkeypatch.setattr(pa, "_post_agent_report", lambda url, endpoint, payload, token, what: sent.append(payload) or True)
    pod = k8s.workload("web")
    task = _runbook_task([{"type": "scale_replicas", "replicas": 3}, {"type": "wait", "seconds": 10}, {"type": "rollback"},
                          {"type": "check_healthy"}], pod_name=pod, requested_at="2026-12-13T10:00:00+00:00")
    task.update(ed25519_signature_fields(task, _hash(AGENT_TOKEN), dry_run=True))
    report = pa.dry_run_remediation(task, "c1", "u", token=AGENT_TOKEN)
    assert report["status"] == "PASSED", report
    assert report["commands"] == [
        'kubectl patch deployment/web -n prod --type=merge -p {"spec":{"replicas":3}} --dry-run=server',
        "kubectl rollout undo deployment/web -n prod --dry-run=server",
    ]
    assert all("--dry-run=server" in " ".join(c) for c in k8s.calls if c[1] not in ("get",))
    assert "waits and health checks only run for real" in report["details"]
    # Signed as a fix's dry run instead: refused.
    plain = {**task, **ed25519_signature_fields({**task, "action_type": "restart"}, _hash(AGENT_TOKEN), dry_run=True)}
    assert pa.dry_run_remediation(plain, "c1", "u", token=AGENT_TOKEN)["status"] == "FAILED"


def test_a_dry_run_of_a_runbook_stops_at_the_first_refused_step(k8s, monkeypatch):
    monkeypatch.setattr(pa, "_post_agent_report", lambda *a, **k: True)
    pod = k8s.workload("agent", kind="DaemonSet")
    task = _runbook_task([{"type": "scale_replicas", "replicas": 3}, {"type": "restart"}], pod_name=pod, requested_at="x")
    task.update(ed25519_signature_fields(task, _hash(AGENT_TOKEN), dry_run=True))
    report = pa.dry_run_remediation(task, "c1", "u", token=AGENT_TOKEN)
    assert report["status"] == "FAILED" and "Step 1 (scale_replicas) would fail" in report["details"]
    assert report["commands"] == []
    bad = _runbook_task(pod_name=pod, requested_at="x")
    bad["runbook_steps"] = [{"type": "exec"}]
    bad.update(ed25519_signature_fields(bad, _hash(AGENT_TOKEN), dry_run=True))
    assert "Security Guard" in pa.dry_run_remediation(bad, "c1", "u", token=AGENT_TOKEN)["details"]


# =========================================================================== the server


def _runbook(name=None, steps=None, description="Restart then check") -> dict:
    res = client.post("/api/v1/runbooks", json={"name": name or f"rb-{uuid.uuid4().hex[:6]}", "description": description,
                                                "steps": steps or RESTART_CHECK})
    assert res.status_code == 200, res.text
    return res.json()


def _policy(cluster, mode="approve", actions=("restart", "rollback", "scale_memory", "delete")):
    with SessionLocal() as db:
        upsert_cluster_policy(db, cluster["id"], cluster["org"], mode, list(actions), ["*"], 100)


def _run(rb, cluster, pod=POD, ns=NS):
    return client.post(f"/api/v1/runbooks/{rb['id']}/run", json={"cluster_id": cluster["id"], "pod_name": pod, "namespace": ns})


def _as(user: UserDB):
    app.dependency_overrides[require_current_user] = lambda: user


def _audits(action: str, target: str) -> list[AuditLogDB]:
    with SessionLocal() as db:
        return db.query(AuditLogDB).filter(AuditLogDB.action == action, AuditLogDB.target == target).all()


def test_admins_define_runbooks_and_every_edit_is_a_new_version():
    rb = _runbook()
    assert rb["version"] == 1 and rb["steps"] == RESTART_CHECK and rb["policy_actions"] == ["restart"]
    assert _audits("RUNBOOK_CREATE", rb["id"])
    same = client.put(f"/api/v1/runbooks/{rb['id']}", json={"name": rb["name"], "description": rb["description"], "steps": RESTART_CHECK})
    assert same.json()["version"] == 1  # nothing changed
    edited = client.put(f"/api/v1/runbooks/{rb['id']}", json={"name": rb["name"], "steps": [{"type": "rollback"}]}).json()
    assert edited["version"] == 2 and edited["steps"] == [{"type": "rollback"}] and edited["description"] is None
    assert _audits("RUNBOOK_UPDATE", rb["id"])
    assert any(r["id"] == rb["id"] for r in client.get("/api/v1/runbooks").json()["runbooks"])
    assert client.get(f"/api/v1/runbooks/{rb['id']}").json()["version"] == 2
    assert client.delete(f"/api/v1/runbooks/{rb['id']}").json() == {"status": "DELETED", "id": rb["id"]}
    assert client.get(f"/api/v1/runbooks/{rb['id']}").status_code == 404
    assert _audits("RUNBOOK_DELETE", rb["id"])


def test_a_runbook_name_is_unique_in_an_organization_and_its_input_is_checked():
    rb = _runbook()
    dup = client.post("/api/v1/runbooks", json={"name": rb["name"], "steps": RESTART_CHECK})
    assert dup.status_code == 409
    other = _runbook()
    assert client.put(f"/api/v1/runbooks/{other['id']}", json={"name": rb["name"], "steps": RESTART_CHECK}).status_code == 409
    assert client.post("/api/v1/runbooks", json={"name": "x", "steps": [{"type": "exec"}]}).status_code == 422
    assert client.post("/api/v1/runbooks", json={"name": "  ", "steps": RESTART_CHECK}).status_code == 422
    assert client.post("/api/v1/runbooks", json={"name": "bad\nname", "steps": RESTART_CHECK}).status_code == 422
    assert client.post("/api/v1/runbooks", json={"name": "x", "description": "d" * 501, "steps": RESTART_CHECK}).status_code == 422
    assert client.put(f"/api/v1/runbooks/{rb['id']}", json={"name": "y", "steps": []}).status_code == 422


def test_only_admins_edit_and_operators_run_runbooks_of_their_own_organization():
    cluster = _register_cluster(agent_version="1.11.0")
    rb = _runbook()
    # Another organization's runbook can't run on this cluster.
    foreign_id = f"rb-foreign-{uuid.uuid4().hex[:6]}"
    with SessionLocal() as db:
        db.add(RunbookDB(id=foreign_id, org_id="org-other-tenant", name=foreign_id, steps_json=json.dumps(RESTART_CHECK), version=1))
        db.commit()
    assert _run({"id": foreign_id}, cluster).status_code == 404
    try:
        _as(UserDB(id="usr-rb-op", email="op@zelqora.io", org_id=cluster["org"], role="operator"))
        assert client.post("/api/v1/runbooks", json={"name": "x", "steps": RESTART_CHECK}).status_code == 403
        assert client.put(f"/api/v1/runbooks/{rb['id']}", json={"name": "x", "steps": RESTART_CHECK}).status_code == 403
        assert client.delete(f"/api/v1/runbooks/{rb['id']}").status_code == 403
        assert client.get("/api/v1/runbooks").status_code == 200
        _as(UserDB(id="usr-rb-viewer", email="v@zelqora.io", org_id=cluster["org"], role="viewer"))
        assert client.get(f"/api/v1/runbooks/{rb['id']}").status_code == 200
        assert _run(rb, cluster).status_code == 403
        _as(UserDB(id="usr-rb-other", email="o@zelqora.io", org_id="org-other-tenant", role="admin"))
        assert client.get(f"/api/v1/runbooks/{rb['id']}").status_code == 404
        assert all(r["id"] != rb["id"] for r in client.get("/api/v1/runbooks").json()["runbooks"])
        assert client.put(f"/api/v1/runbooks/{rb['id']}", json={"name": "x", "steps": RESTART_CHECK}).status_code == 404
        assert client.delete(f"/api/v1/runbooks/{rb['id']}").status_code == 404
        assert _run(rb, cluster).status_code == 404
    finally:
        app.dependency_overrides.pop(require_current_user, None)


def test_a_run_goes_through_the_policy_and_keeps_a_copy_of_its_steps():
    cluster = _register_cluster(agent_version="1.11.0")
    _policy(cluster)
    rb = _runbook(steps=[{"type": "scale_replicas", "replicas": 4}, {"type": "restart"}])
    blocked = _run(rb, cluster)
    assert blocked.status_code == 409 and "rules don't allow: Change the number of pods." in blocked.json()["detail"]
    assert _audits("RUNBOOK_RUN", f"{cluster['id']}/{NS}/{POD}")[-1].result == "BLOCKED"

    _policy(cluster, actions=("restart", "scale_replicas"))
    started = _run(rb, cluster)
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["status"] == "PENDING_APPROVAL" and body["runbook"]["id"] == rb["id"]
    row = _row(body["action_id"])
    assert row.action_type == "runbook" and (row.runbook_id, row.runbook_version) == (rb["id"], 1)
    assert json.loads(row.runbook_steps) == [{"type": "scale_replicas", "replicas": 4}, {"type": "restart"}]
    assert "Runbook" in row.proposed_command and "Scale the workload to 4 copies" in row.proposed_command
    # One open fix per workload: a second run (or fix) waits for this one.
    again = _run(rb, cluster)
    assert again.status_code == 409 and body["action_id"] in again.json()["detail"]

    # Editing the runbook doesn't change the run already waiting.
    client.put(f"/api/v1/runbooks/{rb['id']}", json={"name": rb["name"], "steps": [{"type": "delete_pod"}]})
    listed = _listed(body["action_id"])
    assert listed["preview"]["runbook"]["steps"] == [{"type": "scale_replicas", "replicas": 4}, {"type": "restart"}]
    assert listed["preview"]["runbook"]["step_texts"] == ["Scale the workload to 4 copies", "Restart the workload's pods"]
    assert listed["preview"]["pods_replaced"] == 3 and "Runs runbook" in listed["preview"]["change"]
    plan = listed["rollback_plan"]
    assert plan["reversible"] == "yes"
    assert plan["undo_commands"] == [f"kubectl patch deployment/web -n {NS} --type=merge -p '{{\"spec\":{{\"replicas\":3}}}}'"]
    assert "stops at the first step that fails" in plan["on_failure"]


def test_a_run_needs_an_agent_that_runs_runbooks_and_a_valid_target():
    old = _register_cluster(agent_version="1.10.0")
    rb = _runbook()
    refused = _run(rb, old)
    assert refused.status_code == 409 and "update it to 1.11.0" in refused.json()["detail"]
    cluster = _register_cluster(agent_version="1.11.0")
    assert _run(rb, cluster, pod="Bad_Pod").status_code == 422
    assert _run(rb, cluster, ns="bad ns").status_code == 422
    assert _run({"id": "rb-nope"}, cluster).status_code == 404
    assert client.post(f"/api/v1/runbooks/{rb['id']}/run", json={"cluster_id": "cluster-nope", "pod_name": POD}).status_code == 404


def test_without_a_saved_policy_an_operators_run_starts_directly_and_is_signed_for_the_agent():
    cluster = _register_cluster(agent_version="1.11.0")
    rb = _runbook()
    body = _run(rb, cluster).json()
    assert body["status"] == "PENDING"
    sent = _push(cluster, agent_version="1.11.0")["pending_actions"]
    task = next(t for t in sent if t["action_id"] == body["action_id"])
    assert task["runbook_steps"] == RESTART_CHECK and task["runbook_name"] == rb["name"]
    keys = pa.load_action_public_keys()
    assert pa.verify_action_ed25519(dict(task), cluster["token"], keys, prefix=pa.ED25519_RUNBOOK_PREFIX) is None
    assert _row(body["action_id"]).status == "DISPATCHED"


def test_a_runbook_is_never_sent_to_an_agent_too_old_to_run_it():
    cluster = _register_cluster(agent_version="1.11.0")
    rb = _runbook()
    act_id = _run(rb, cluster).json()["action_id"]
    # The agent was downgraded before the run went out.
    assert all(t["action_id"] != act_id for t in _push(cluster, agent_version="1.10.0")["pending_actions"])
    row = _row(act_id)
    assert row.status == "FAILED" and "can't run runbooks" in row.verification_details


def test_a_runbook_waiting_for_approval_is_dry_run_only_by_an_agent_that_runs_runbooks():
    cluster = _register_cluster(agent_version="1.11.0")
    _policy(cluster)
    act_id = _run(_runbook(), cluster).json()["action_id"]
    assert _row(act_id).dry_run_status == "REQUESTED"
    assert _push(cluster, agent_version="1.10.0")["dry_run_actions"] == []
    sent = _push(cluster, agent_version="1.11.0")["dry_run_actions"]
    task = next(t for t in sent if t["action_id"] == act_id)
    assert task["runbook_steps"] == RESTART_CHECK
    keys = pa.load_action_public_keys()
    assert pa.verify_dry_run_ed25519(task, cluster["token"], keys, prefix=pa.ED25519_RUNBOOK_DRY_RUN_PREFIX) is None
    assert pa.verify_dry_run_ed25519(task, cluster["token"], keys) is not None


def test_the_policy_accepts_scale_replicas_but_no_unknown_action():
    cluster = _register_cluster()
    with SessionLocal() as db:
        policy = upsert_cluster_policy(db, cluster["id"], cluster["org"], "approve", ["restart", "scale_replicas"], ["*"], 6)
        assert policy["allowed_actions"] == ["restart", "scale_replicas"]
        with pytest.raises(ValueError) as exc:
            upsert_cluster_policy(db, cluster["id"], cluster["org"], "approve", ["exec"], ["*"], 6)
    assert "scale_replicas" in str(exc.value)


@pytest.mark.parametrize("decision, says", [("approve", "Approved by "), ("reject", "Rejected by ")])
def test_the_timeline_says_which_fix_somebody_decided_on(decision, says):
    cluster = _register_cluster(agent_version="1.11.0")
    _policy(cluster, actions=("restart", "scale_replicas"))
    act_id = _run(_runbook(steps=[{"type": "scale_replicas", "replicas": 2}]), cluster).json()["action_id"]
    assert client.post(f"/api/v1/remediations/{act_id}/{decision}").status_code == 200
    with SessionLocal() as db:
        event = db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster["id"], IncidentEventDB.event_type == says.split()[0].upper()).one()
        assert event.details.startswith(says) and event.details.endswith(" (Runbook)")


def test_the_agent_and_server_together(k8s, monkeypatch):
    """A run started by an operator, approved, sent to the agent, run in a cluster and reported back."""
    cluster = _register_cluster(agent_version="1.11.0")
    _policy(cluster, actions=("restart", "scale_replicas"))
    act_id = _run(_runbook(steps=[{"type": "scale_replicas", "replicas": 2}, {"type": "restart"}, {"type": "check_healthy"}]),
                  cluster).json()["action_id"]
    assert client.post(f"/api/v1/remediations/{act_id}/approve").status_code == 200
    k8s.workload("web", ns=NS, pod_name=POD)
    task = next(t for t in _push(cluster, agent_version="1.11.0")["pending_actions"] if t["action_id"] == act_id)

    def post(url, payload, token):
        res = client.post("/api/v1/telemetry/remediation-ack", json=payload, headers={"X-Zelqora-Agent-Token": token})
        assert res.status_code == 200, res.text
        return True

    monkeypatch.setattr(pa, "_post_remediation_ack", post)
    ack = pa.execute_runbook(task, "rb", "https://z.example/api/v1/telemetry/push", cluster["token"], cluster["id"])
    assert ack["status"] == "COMPLETED" and ack["verified"] is True
    row = _row(act_id)
    assert row.status == "COMPLETED" and "Step 3 (check_healthy) done" in row.verification_details
    with SessionLocal() as db:
        assert db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).count() == 1


# =========================================================================== the rollback plan of a run


def _plan(steps, deployments=None, dry_run=None):
    from app.services import remediation_preview as rp
    from tests.test_v4_item19a_dry_run import DEPLOYMENTS, _act, _cluster_obj

    act = _act("runbook", runbook_id="rb-x", runbook_name="x", runbook_version=1, runbook_steps=json.dumps(steps))
    preview = rp.build_preview(act, _cluster_obj(DEPLOYMENTS if deployments is None else deployments))
    return preview, rp.build_rollback_plan(act, preview, dry_run)


def test_a_run_that_only_restarts_waits_or_checks_has_nothing_to_undo():
    preview, plan = _plan(RESTART_CHECK)
    assert plan["reversible"] == "nothing_to_undo" and plan["undo_commands"] == []
    assert "undone by the agent before it stops" in plan["on_failure"]
    assert preview["pods_replaced"] == 3 and preview["impact"] is not None


def test_a_run_that_deletes_a_pod_cant_be_fully_undone():
    preview, plan = _plan([{"type": "delete_pod"}])
    assert plan["reversible"] == "no" and plan["undo"] == "Can't be undone: it deletes a pod."
    assert "undone by the agent" not in plan["on_failure"]
    assert preview["pods_replaced"] == 1
    _, mixed = _plan([{"type": "scale_replicas", "replicas": 5}, {"type": "delete_pod"}])
    assert mixed["reversible"] == "no" and mixed["undo"].startswith("Partly: Scale deployment/web back to its 3 copies")
    assert any("emptyDir" in c for c in mixed["caveats"])
    preview, _ = _plan([{"type": "scale_replicas", "replicas": 2}])
    assert preview["pods_replaced"] == 0 and preview["impact"] is None


def test_a_run_on_an_unknown_workload_offers_no_command():
    _, plan = _plan([{"type": "rollback"}, {"type": "scale_replicas", "replicas": 2}], deployments=[])
    assert plan["undo_commands"] == []
    assert "number of copies it had before the run" in plan["undo"]
    assert "a dry run names it" in " ".join(plan["caveats"])


def test_a_run_on_a_statefulset_is_undone_one_revision_at_a_time():
    _, plan = _plan([{"type": "scale_memory"}], deployments=[], dry_run={"workload": "statefulset/db"})
    assert plan["undo_commands"] == [f"kubectl rollout undo statefulset/db -n {NS}"]
    assert "kubectl rollout history" in " ".join(plan["caveats"])
    _, deployment = _plan([{"type": "rollback"}])
    assert deployment["undo_commands"] == [f"kubectl rollout undo deployment/web -n {NS} --to-revision=7"]


def test_stored_steps_that_cant_be_read_are_none():
    assert rbs.parse_steps(None) == [] and rbs.parse_steps("{bad") == [] and rbs.parse_steps('{"a": 1}') == []
    assert rbs.step_text({"type": "mystery"}) == "Unknown step 'mystery'"


def test_why_a_runbook_cant_run_on_a_cluster():
    from tests.test_v4_item19a_dry_run import _cluster_obj

    assert rbs.runbook_unavailable_reason(None) == "The cluster no longer exists."
    assert "No agent runs" in rbs.runbook_unavailable_reason(_cluster_obj(pushed=False))
    assert "update it to 1.11.0" in rbs.runbook_unavailable_reason(_cluster_obj(agent_version="1.10.0"))
    assert rbs.runbook_unavailable_reason(_cluster_obj(agent_version="1.11.0")) is None
