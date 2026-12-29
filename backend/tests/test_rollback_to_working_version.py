"""A new version that crashes is rolled back to the last version that worked (agent 1.16.0).

Found on a real cluster: an app without a readiness probe counts as rolled out before it crashes, so no old copy was
left, and ZELQORA suggested a restart. After that restart, "one revision back" was the crashing version again.

The first tests run the real agent against a small Kubernetes and the real server: what is reported, proposed, approved,
signed, run and shown.
"""

from __future__ import annotations

import copy
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

import app.agent.push_agent as agent
from app.core.action_signing import action_message
from app.db.database import SessionLocal
from app.db.models import ClusterDB, RemediationActionDB
from app.main import app
from app.services import version_history as vh
from app.services.analysis_worker import apply_diagnosis_to_issue
from app.services.fix_planner import CONFIG_MISSING, CRASH_AFTER_ROLLOUT, CRASH_LOOP, IMAGE_NOT_FOUND, plan_fix
from app.services.remediation_policy import upsert_cluster_policy
from tests.agent_fakes import container_status, proc
from tests.db_cleanup import purge_clusters

client = TestClient(app)
NS = "shop"
GOOD, CRASHES, CRASHES_TOO, BAD_IMAGE = "good", "crashes", "crashes-too", "bad-image"


class MiniKube:
    """One Deployment, `api`, with 2 copies and no readiness probe. A pod template's `command` decides how its pods do."""

    def __init__(self):
        self.revision, self.generation, self.restarts = 0, 0, 0
        self.sets: list[dict] = []
        self.calls: list[str] = []
        self.unreadable = False
        self.release(GOOD)

    def release(self, command: str, image: str = "x") -> None:
        self._apply({"metadata": {"labels": {"app": "api"}}, "spec": {"containers": [{"name": "app", "image": image, "command": [command]}]}})

    def _apply(self, template: dict) -> None:
        self.template, self.generation, self.revision = copy.deepcopy(template), self.generation + 1, self.revision + 1
        current = next((s for s in self.sets if s["template"] == template), None)
        if current is None:  # as Kubernetes: a template it still keeps gets a new revision, not a new ReplicaSet
            current = {"template": copy.deepcopy(template), "hash": f"{len(self.sets):x}" * 9}
            self.sets.append(current)
        current["revision"] = self.revision
        self.current = current

    @property
    def runs(self) -> str:
        return self.template["spec"]["containers"][0]["command"][0]

    def deployment(self) -> dict:
        ready = 2 if self.runs == GOOD else 0
        return {
            "kind": "Deployment",
            "metadata": {"name": "api", "namespace": NS, "generation": self.generation,
                         "annotations": {agent.REVISION_ANNOTATION: str(self.revision)}},
            "spec": {"replicas": 2, "selector": {"matchLabels": {"app": "api"}}, "template": self.template},
            # The rollout is over: every copy runs the new version, whether it works or not.
            "status": {"updatedReplicas": 2, "readyReplicas": ready},
        }

    def replicasets(self) -> list[dict]:
        out = []
        for s in self.sets:
            template = copy.deepcopy(s["template"])
            template["metadata"]["labels"]["pod-template-hash"] = s["hash"]
            out.append({
                "metadata": {"name": f"api-{s['hash']}", "labels": {"app": "api", "pod-template-hash": s["hash"]},
                             "annotations": {agent.REVISION_ANNOTATION: str(s["revision"])},
                             "ownerReferences": [{"kind": "Deployment", "name": "api", "controller": True}]},
                "spec": {"template": template},
            })
        return out

    def pods(self) -> list[dict]:
        if self.runs == GOOD:
            status = container_status("app")
        elif self.runs == BAD_IMAGE:
            status = container_status("app", waiting="ImagePullBackOff")
            status["state"]["waiting"]["message"] = "manifest unknown"
        else:
            status = container_status("app", restarts=3, waiting="CrashLoopBackOff", last_reason="Error")
        h = self.current["hash"]
        return [{
            "metadata": {"name": f"api-{h}-{n}", "namespace": NS, "labels": {"app": "api", "pod-template-hash": h},
                         "ownerReferences": [{"kind": "ReplicaSet", "name": f"api-{h}", "controller": True}]},
            "spec": {"nodeName": "n1", **self.template["spec"]},
            "status": {"phase": "Running", "containerStatuses": [status]},
        } for n in ("aaaaa", "bbbbb")]

    def __call__(self, cmd, *_args, **_kwargs):
        argv, line = list(cmd[1:]), " ".join(cmd[1:])
        self.calls.append(line)
        if argv[:2] == ["rollout", "status"]:
            return proc(0, "successfully rolled out")
        if argv[0] in ("rollout", "patch"):
            if "--dry-run=server" in argv:
                return proc(0, "dry run")
            template = copy.deepcopy(self.template)
            if argv[1] == "restart":
                self.restarts += 1
                template["metadata"]["annotations"] = {agent.RESTARTED_AT_ANNOTATION: str(self.restarts)}
            else:
                to = next((int(a.split("=")[1]) for a in argv if a.startswith("--to-revision=")), None)
                kept = sorted(self.sets, key=lambda s: s["revision"])
                chosen = kept[-2] if to is None else next((s for s in kept if s["revision"] == to), None)
                if chosen is None:
                    return proc(1, "", f"error: unable to find specified revision {to} in history")
                template = chosen["template"]
            self._apply(template)
            return proc(0, "ok")
        if argv[0] != "get":
            return proc(1, "", "not here")
        kind, everywhere = argv[1], "-A" in argv
        if self.unreadable and kind == "deployments":
            return proc(1, "", "timed out")
        if kind in ("deployment", "replicaset", "pod") and not everywhere:
            listed = {"deployment": [self.deployment()], "replicaset": self.replicasets(), "pod": self.pods()}[kind]
            found = next((o for o in listed if o["metadata"]["name"] == argv[2]), None)
            return proc(0, json.dumps(found)) if found else proc(1, "", "NotFound")
        items = {"deployments": [self.deployment()], "replicasets": self.replicasets(), "pods": self.pods()}.get(kind, [])
        return proc(0, json.dumps({"items": items}))


@pytest.fixture
def world(monkeypatch):
    """A registered cluster, its Kubernetes, and one agent scan (`scan()`), which returns what the server answers."""
    kube = MiniKube()
    monkeypatch.setattr(agent.subprocess, "run", kube)
    monkeypatch.setattr(agent, "_versions_read", {})
    monkeypatch.setenv("VERIFY_SETTLE_SECONDS", "0")
    data = client.post("/api/v1/clusters", json={"name": f"rb-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid, token = data["cluster_id"], data["agent_token"]
    with SessionLocal() as db:
        org = db.query(ClusterDB).filter(ClusterDB.id == cid).first().org_id
        upsert_cluster_policy(db, cid, org, mode="approve", allowed_actions=["*"], allowed_namespaces=["*"], max_actions_per_hour=100)
        db.commit()

    def scan(**changes) -> dict:
        payload = {**agent.collect_cluster_telemetry("rb"), "cluster_id": cid, **changes}
        res = client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": token})
        assert res.status_code == 200, res.text
        return res.json()

    def plan() -> dict:
        issues = client.get(f"/api/v1/clusters/{cid}").json()["issues"]
        assert issues, "nothing fails"
        return issues[0]["fix_plan"]

    def run(action: str) -> dict:
        """Asks for a fix, approves it, lets the agent run it and returns it as the server then shows it."""
        pod = kube.pods()[0]["metadata"]["name"]
        with SessionLocal() as db:  # one the server proposed by itself would be the workload's one open fix
            db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid, RemediationActionDB.status == "PENDING_APPROVAL").delete()
            db.commit()
        asked = client.post(f"/api/v1/clusters/{cid}/self-heal", params={"pod_name": pod, "namespace": NS, "action": action}).json()
        before = kube.generation
        (dry,) = [agent.dry_run_remediation(t, "rb", token=token, cluster_id=cid) for t in scan()["dry_run_actions"]]
        assert dry["status"] == "PASSED" and kube.generation == before, dry
        assert client.post(f"/api/v1/remediations/{asked['action_id']}/approve").status_code == 200
        (task,) = scan()["pending_actions"]
        report = agent.execute_and_verify_remediation(task, "rb", token=token, cluster_id=cid)
        ack = client.post("/api/v1/telemetry/remediation-ack", json=report, headers={"X-Zelqora-Agent-Token": token})
        assert ack.status_code == 200, ack.text
        with SessionLocal() as db:
            act = db.get(RemediationActionDB, asked["action_id"])
            db.expunge(act)
        return SimpleNamespace(row=act, dry_run=dry)

    yield SimpleNamespace(kube=kube, scan=scan, plan=plan, run=run, id=cid, token=token, org=org)
    with SessionLocal() as db:
        purge_clusters(db, cid)
        db.commit()


def test_a_new_version_that_crashes_goes_back_to_the_one_before(world):
    world.scan()
    world.kube.release(CRASHES)
    world.scan()
    plan = world.plan()
    assert (plan["kind"], plan["action"], plan["rollback_to"]) == (CRASH_AFTER_ROLLOUT, "rollback", "1")
    assert plan["command"] == f"kubectl rollout undo deployment/api -n {NS} --to-revision=1"

    fix = world.run("rollback")
    assert fix.dry_run["commands"] == [f"kubectl rollout undo deployment/api -n {NS} --to-revision=1 --dry-run=server"]
    assert world.kube.runs == GOOD
    assert fix.row.status == "COMPLETED" and "Went back to revision 1." in fix.row.verification_details
    assert fix.row.proposed_command.endswith("--to-revision=1")  # what the approver saw is what ran
    assert f"rollout undo deployment/api -n {NS} --to-revision=1" in world.kube.calls


def test_a_rollback_keeps_what_it_changes(world):
    """For the approver, and for a pull request: the revisions get other numbers once it ran."""
    world.scan()
    world.kube.release(CRASHES, "shop/api:2")
    world.scan()
    (reported,) = client.get(f"/api/v1/clusters/{world.id}").json()["deployments"]
    assert [(v["images"], v["differs"]) for v in reported["versions"]] == [({"app": "shop/api:2"}, []), ({"app": "x"}, ["container:app:command"])]
    row = world.run("rollback").row
    assert json.loads(row.rollback_change) == {
        "images": [{"container": "app", "from": "shop/api:2", "to": "x"}], "differs": ["container:app:command"], "worked": False}
    assert "rollback_change" not in json.dumps(client.get(f"/api/v1/clusters/{world.id}").json())


def test_a_restart_or_a_second_broken_version_does_not_change_the_target(world):
    """What happened on the real cluster, then a hotfix that is broken too."""
    world.scan()
    world.kube.release(CRASHES)
    world.scan()
    assert world.run("restart").row.status == "UNVERIFIED"
    world.scan()
    assert world.kube.runs == CRASHES and world.plan()["rollback_to"] == "1"
    world.kube.release(CRASHES_TOO)
    world.scan()
    assert world.plan()["rollback_to"] == "1"  # revisions 2 and 3 were seen failing
    assert world.run("rollback").row.status == "COMPLETED" and world.kube.runs == GOOD


def test_the_version_that_worked_wins_over_a_newer_one_nobody_saw_working(world, monkeypatch):
    monkeypatch.setattr(vh, "WORKED_AFTER_SECONDS", 0)
    world.scan()  # revision 1 works
    monkeypatch.setattr(vh, "WORKED_AFTER_SECONDS", 300)
    world.kube.release(CRASHES)  # revision 2 is replaced before any report
    world.kube.release(CRASHES_TOO)
    world.scan()
    plan = world.plan()
    assert plan["rollback_to"] == "1" and "the last version that worked" in plan["fix"] and plan["may_not_help"] is False


def test_a_version_that_worked_before_is_restarted_not_rolled_back(world, monkeypatch):
    """Its database went down, say: the version isn't the cause, and an older one wouldn't run either."""
    monkeypatch.setattr(vh, "WORKED_AFTER_SECONDS", 0)
    world.scan()
    world.kube.release(f"{GOOD}")
    world.kube.template["spec"]["containers"][0]["image"] = "y"
    world.kube._apply(world.kube.template)
    world.scan()
    pods = world.kube.pods
    world.kube.pods = lambda: [{**p, "status": {"phase": "Running", "containerStatuses": [
        container_status("app", restarts=3, waiting="CrashLoopBackOff", last_reason="Error")]}} for p in pods()]
    world.scan()
    assert (world.plan()["kind"], world.plan()["action"]) == (CRASH_LOOP, "restart")
    world.run("restart")
    world.scan()
    plan = world.plan()
    assert plan["action"] is None and "didn't help" in plan["fix"] and plan["command"].startswith("kubectl logs api-")


def test_an_image_that_does_not_exist_also_skips_versions_that_failed(world):
    world.scan()
    world.kube.release(CRASHES)
    world.scan()
    world.kube.release(BAD_IMAGE)
    world.scan()
    plan = world.plan()
    assert (plan["kind"], plan["rollback_to"]) == (IMAGE_NOT_FOUND, "1")


def test_one_failed_read_of_the_deployments_loses_nothing(world):
    world.scan()
    world.kube.release(CRASHES)
    world.scan()
    world.kube.unreadable = True
    world.scan()
    world.scan()
    world.kube.unreadable = False
    world.kube.release(CRASHES_TOO)
    world.scan()
    assert world.plan()["rollback_to"] == "1"


def test_the_agent_cannot_claim_what_worked(world):
    report = agent.collect_cluster_telemetry("rb")
    forged = [{**d, "version_log": {"since": "2026-01-01T00:00:00Z", "worked": ["x"], "failed": []}} for d in report["deployments"]]
    world.scan(deployments=forged, versions_before=[{"name": "api"}])
    with SessionLocal() as db:
        stored = json.loads(db.get(ClusterDB, world.id).raw_telemetry_json)
    assert stored["deployments"][0]["version_log"]["worked"] == [] and stored["versions_before"] is None


def test_an_agent_too_old_for_a_chosen_revision_gets_a_clear_failure(world):
    world.scan()
    world.kube.release(CRASHES)
    world.scan()
    with SessionLocal() as db:
        act = RemediationActionDB(cluster_id=world.id, org_id=world.org, action_type="rollback", namespace=NS, rollback_to="1",
                                  pod_name=world.kube.pods()[0]["metadata"]["name"], status="PENDING")
        db.add(act)
        db.commit()
        act_id = act.id
    assert world.scan(agent_version="1.15.0")["pending_actions"] == []
    with SessionLocal() as db:
        act = db.get(RemediationActionDB, act_id)
        assert act.status == "FAILED" and "update it to 1.16.0" in act.verification_details


# ------------------------------------------------------------------------------------------------ the agent alone


def test_the_agent_picks_another_version_when_the_server_named_none(world):
    """A rollback step of a runbook, or a fix asked for on an app that doesn't fail."""
    kube = world.kube
    kube.release(CRASHES)
    kube(["kubectl", "rollout", "restart", "deployment/api"])
    args, note = agent.rollback_args("deployment", "api", NS, kube.deployment())
    assert args[-1] == "--to-revision=1" and "revision 1" in note


def test_the_agent_does_not_roll_back_to_the_same_version(world):
    world.kube(["kubectl", "rollout", "restart", "deployment/api"])
    args, note = agent.rollback_args("deployment", "api", NS, world.kube.deployment())
    assert args is None and "Nothing was changed" in note


def test_other_kinds_and_unreadable_versions_roll_back_as_before(monkeypatch):
    monkeypatch.setattr(agent.subprocess, "run", lambda *a, **k: proc(1, "", "forbidden"))
    assert agent.rollback_args("statefulset", "db", NS, {}) == (["rollout", "undo", "statefulset/db", "-n", NS], "")
    assert agent.rollback_args("deployment", "api", NS, {}) == (["rollout", "undo", "deployment/api", "-n", NS], "")


def test_kept_versions_are_read_once_per_change(world):
    world.kube.release(CRASHES)
    for _ in range(3):
        report = agent.collect_cluster_telemetry("rb")
    assert [v["revision"] for v in report["deployments"][0]["versions"]] == ["2", "1"]
    assert sum(c.startswith("get replicasets") for c in world.kube.calls) == 1


@pytest.mark.parametrize("bad", ["0", "-1", "1; rm", "1 --all", "9" * 12])
def test_only_a_revision_number_is_accepted(bad):
    with pytest.raises(ValueError):
        agent.rollback_revision({"rollback_to": bad})


def test_the_signature_covers_the_revision_and_older_messages_stay_the_same():
    task = {"action_id": "a", "action_type": "rollback", "cluster_id": "c", "expires_at": 1, "key_id": "k", "namespace": NS, "pod_name": "p"}
    assert b"rollback_to" not in action_message(task, "t")
    chosen = {**task, "rollback_to": "3"}
    assert action_message(chosen, "t") == agent.ed25519_action_message(chosen, "t")
    assert action_message(chosen, "t") != action_message({**task, "rollback_to": "2"}, "t")


# --------------------------------------------------------------------------------------------- what is remembered

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


def _dep(version, ready=2, **extra):
    return {"name": "api", "namespace": NS, "version": version, "replicas": 2, "updated_replicas": 2, "ready_replicas": ready, **extra}


def _report(before, dep, minutes, issues=()):
    vh.remember_versions(json.dumps({"deployments": before}) if before else None, [dep], list(issues), NOW + timedelta(minutes=minutes))
    return [dep]


def _failing(status="CrashLoopBackOff", pod="api-1-a"):
    return {"namespace": NS, "pod_name": pod, "status": status, "owner_kind": "Deployment", "owner_name": "api"}


def test_a_version_worked_after_five_minutes_without_an_error():
    state = _report(None, _dep("a"), 0)
    assert state[0]["version_log"] == {"since": None, "ok_since": NOW.isoformat(), "worked": [], "failed": []}
    state = _report(state, _dep("a"), 4)
    assert not vh.has_worked(state[0])
    state = _report(state, _dep("a"), 5)
    assert vh.has_worked(state[0])


def test_a_crash_between_two_good_reports_starts_the_five_minutes_again():
    state = _report(None, _dep("a"), 0)
    state = _report(state, _dep("a"), 3, [_failing()])
    assert state[0]["version_log"]["failed"] == ["a"]
    state = _report(state, _dep("a"), 6)
    assert not vh.has_worked(state[0])
    state = _report(state, _dep("a"), 11)
    assert vh.has_worked(state[0]) and state[0]["version_log"]["failed"] == []


def test_a_pod_without_room_does_not_make_the_version_a_broken_one():
    state = _report(None, _dep("a", ready=1), 0, [_failing("Pending")])
    assert state[0]["version_log"]["failed"] == []


def test_an_old_pod_failing_during_a_rollout_does_not_blame_the_new_version():
    versions = [{"revision": "2", "version": "b", "pod_hash": "222"}, {"revision": "1", "version": "a", "pod_hash": "111"}]
    state = _report([_dep("a", version_log={"since": None})], _dep("b", versions=versions, revision="2"), 0, [_failing(pod="api-111-x")])
    assert state[0]["version_log"]["failed"] == ["a"]
    issue = {**_failing(pod="api-111-x"), "restart_count": 3}
    assert plan_fix(issue, state)["action"] == "restart"


def test_an_app_that_crashed_before_zelqora_watched_is_not_rolled_back():
    versions = [{"revision": "2", "version": "b", "pod_hash": "222"}, {"revision": "1", "version": "a", "pod_hash": "111"}]
    state = _report(None, _dep("b", ready=0, versions=versions, revision="2"), 0, [_failing(pod="api-222-x")])
    assert plan_fix({**_failing(pod="api-222-x"), "restart_count": 3}, state)["action"] == "restart"


@pytest.mark.parametrize("raw", [None, "", "not json", "[]", '{"deployments": 3}', '{"deployments": [{"name": "api", "version_log": 5}]}'])
def test_an_unreadable_earlier_report_is_no_history(raw):
    dep = _dep("a")
    vh.remember_versions(raw, [dep, "x", None], None, NOW)
    assert dep["version_log"]["worked"] == []


# --------------------------------------------------------------------------------------------------- the texts


@pytest.mark.parametrize("message, what, command", [
    ('secret "payments-db" not found', "Create the secret 'payments-db'", "kubectl create secret generic payments-db -n shop "),
    ('configmap "settings" not found', "Create the config map 'settings'", "kubectl create configmap settings -n shop "),
    ('secret "$(reboot)" not found', "Create the secret", "kubectl describe pod "),
])
def test_a_missing_secret_or_config_map_is_named_with_how_to_create_it(message, what, command):
    plan = plan_fix({"pod_name": "p-1", "namespace": NS, "status": "CreateContainerConfigError", "message": message})
    assert plan["kind"] == CONFIG_MISSING and plan["fix"].startswith(what) and plan["command"].startswith(command)


def test_quotes_an_ai_escaped_twice_are_shown_as_quotes():
    issue = {"pod_name": "p-1", "namespace": NS, "status": "Error"}
    apply_diagnosis_to_issue(issue, {"root_cause": 'secret \\"payments-db\\" not found'})
    assert issue["root_cause"] == 'secret "payments-db" not found'


def test_migration_032_adds_and_removes_the_column(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    url = f"sqlite:///{(tmp_path / 'm032.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))

    def columns():
        engine = create_engine(url)
        try:
            return {c["name"] for c in inspect(engine).get_columns("remediation_actions")}
        finally:
            engine.dispose()

    command.upgrade(cfg, "032_rollback_to")
    assert "rollback_to" in columns()
    command.downgrade(cfg, "031_delete_organization")
    assert "rollback_to" not in columns()
