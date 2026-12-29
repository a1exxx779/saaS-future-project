"""Roadmap item 20, part B: a runbook linked to error types is proposed automatically, in place of the built-in fix,
when one of them is diagnosed. A proposal always waits for a person's approval, whatever the cluster's policy mode,
and is only made to an agent that runs runbooks."""

import asyncio
import json
import uuid

import pytest

from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, RemediationActionDB, RunbookDB
from app.services import remediation_policy
from app.services import runbooks as rbs
from app.services.analysis_worker import process_analysis_job
from app.services.remediation_policy import upsert_cluster_policy
from tests.test_v4_item19a_dry_run import DEPLOYMENTS, NS, POD, _register_cluster, client

RESTART_CHECK = [{"type": "restart"}, {"type": "wait", "seconds": 5}, {"type": "check_healthy"}]
OOM = {"pod_name": POD, "namespace": NS, "status": "OOMKilled", "last_reason": "OOMKilled", "restart_count": 3,
       "owner_kind": "Deployment", "owner_name": "web", "memory_limit": "256Mi"}


@pytest.fixture(autouse=True)
def _clean_runbooks():
    """Clusters registered in tests share one organization: a runbook linked to an error type would be proposed for
    every other test's issues, so each test's runbooks are removed after it."""
    yield
    with SessionLocal() as db:
        db.query(RunbookDB).filter(RunbookDB.triggers_json.isnot(None), RunbookDB.triggers_json != "[]").delete(
            synchronize_session=False)
        db.commit()


@pytest.fixture
def ai_on(monkeypatch):
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda org_id: {"enabled": True, "auto_heal": True})


def _runbook(triggers, steps=None, name=None):
    res = client.post("/api/v1/runbooks", json={"name": name or f"rb-{uuid.uuid4().hex[:6]}", "steps": steps or RESTART_CHECK,
                                                "triggers": triggers})
    assert res.status_code == 200, res.text
    return res.json()


def _policy(cluster, mode, actions=("restart", "rollback", "scale_memory", "delete")):
    with SessionLocal() as db:
        upsert_cluster_policy(db, cluster["id"], cluster["org"], mode, list(actions), ["*"], 100)


def _push_issue(cluster, issue=None, agent_version="1.11.0"):
    payload = {"cluster_id": cluster["id"], "cluster_name": "rb", "agent_version": agent_version, "problematic_pods_count": 1,
               "issues": [issue or OOM], "deployments": DEPLOYMENTS}
    res = client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": cluster["token"]})
    assert res.status_code == 200, res.text
    return res.json()


def _actions(cluster) -> list[RemediationActionDB]:
    with SessionLocal() as db:
        rows = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster["id"]).all()
        for r in rows:
            db.expunge(r)
        return rows


def _stored_issue(cluster) -> dict:
    with SessionLocal() as db:
        raw = db.query(ClusterDB).filter(ClusterDB.id == cluster["id"]).first().raw_telemetry_json
    return next(i for i in json.loads(raw)["issues"] if i["pod_name"] == POD)


# =========================================================================== linking a runbook to error types


def test_the_editor_gets_the_step_types_error_types_and_limits():
    body = client.get("/api/v1/runbooks").json()
    assert {s["type"] for s in body["step_types"]} == set(rbs.STEP_TYPES)
    assert {"name": "replicas", "required": True} in next(s for s in body["step_types"] if s["type"] == "scale_replicas")["params"]
    assert [k["kind"] for k in body["trigger_kinds"]] == list(rbs.TRIGGER_KINDS)
    assert all(k["label"] for k in body["trigger_kinds"])
    assert body["limits"] == {"max_steps": 10, "replicas": [1, 50], "wait_seconds": [5, 600], "max_total_wait_seconds": 1800}
    assert body["min_agent_version"] == "1.11.0"


def test_triggers_are_kept_in_a_fixed_order_and_audited():
    rb = _runbook(["crash_loop", "oom_killed", "crash_loop"])
    assert rb["triggers"] == ["oom_killed", "crash_loop"]
    with SessionLocal() as db:
        audit = db.query(AuditLogDB).filter(AuditLogDB.action == "RUNBOOK_CREATE", AuditLogDB.target == rb["id"]).one()
    assert "triggers=oom_killed,crash_loop" in audit.details
    # Changing only the triggers is a new version; sending the same ones again changes nothing.
    edited = client.put(f"/api/v1/runbooks/{rb['id']}", json={"name": rb["name"], "steps": RESTART_CHECK, "triggers": ["probe_failing"]})
    assert edited.json()["version"] == 2 and edited.json()["triggers"] == ["probe_failing"]
    same = client.put(f"/api/v1/runbooks/{rb['id']}", json={"name": rb["name"], "steps": RESTART_CHECK, "triggers": ["probe_failing"]})
    assert same.json()["version"] == 2
    # Leaving triggers out unlinks the runbook.
    assert client.put(f"/api/v1/runbooks/{rb['id']}", json={"name": rb["name"], "steps": RESTART_CHECK}).json()["triggers"] == []


@pytest.mark.parametrize("triggers", [["exec"], ["oom_killed", "OOM"], "oom_killed", [{"kind": "oom_killed"}], ["x"] * 21])
def test_unknown_error_types_are_refused(triggers):
    res = client.post("/api/v1/runbooks", json={"name": f"rb-{uuid.uuid4().hex[:6]}", "steps": RESTART_CHECK, "triggers": triggers})
    assert res.status_code == 422


def test_an_unknown_error_type_is_refused_by_the_service_too():
    for raw in (["exec"], [{"kind": "oom_killed"}], [None], "oom_killed"):
        with pytest.raises(ValueError):
            rbs.normalize_triggers(raw)
    assert rbs.normalize_triggers(None) == []
    assert rbs.parse_triggers("not json") == [] and rbs.parse_triggers('{"a": 1}') == []
    assert rbs.parse_triggers('["oom_killed", "gone"]') == ["oom_killed"]


def test_an_error_type_is_linked_to_one_runbook_at_most():
    first = _runbook(["oom_killed"])
    dup = client.post("/api/v1/runbooks", json={"name": f"rb-{uuid.uuid4().hex[:6]}", "steps": RESTART_CHECK,
                                                "triggers": ["crash_loop", "oom_killed"]})
    assert dup.status_code == 409 and first["name"] in dup.json()["detail"]
    other = _runbook(["crash_loop"])
    taken = client.put(f"/api/v1/runbooks/{other['id']}", json={"name": other["name"], "steps": RESTART_CHECK, "triggers": ["oom_killed"]})
    assert taken.status_code == 409
    # A runbook keeps its own triggers when edited.
    kept = client.put(f"/api/v1/runbooks/{first['id']}", json={"name": first["name"], "steps": [{"type": "rollback"}], "triggers": ["oom_killed"]})
    assert kept.status_code == 200, kept.text


def test_another_organizations_runbook_neither_blocks_nor_is_proposed(ai_on):
    cluster = _register_cluster(agent_version="1.11.0")
    foreign = f"rb-foreign-{uuid.uuid4().hex[:6]}"
    with SessionLocal() as db:
        db.add(RunbookDB(id=foreign, org_id="org-other-tenant", name=foreign, steps_json=json.dumps(RESTART_CHECK),
                         triggers_json=json.dumps(["oom_killed"]), version=1))
        db.commit()
        assert rbs.runbook_for_error(db, cluster["org"], "oom_killed") is None
    _runbook(["oom_killed"])  # not a conflict with the other organization's runbook
    with SessionLocal() as db:
        db.query(RunbookDB).filter(RunbookDB.org_id == cluster["org"]).delete(synchronize_session=False)
        db.commit()
    _push_issue(cluster)
    assert all(a.action_type != "runbook" for a in _actions(cluster))
    assert "runbook_proposal" not in _stored_issue(cluster)


# =========================================================================== proposing it


def test_a_linked_runbook_is_proposed_in_place_of_the_built_in_fix_and_waits_for_approval(ai_on):
    cluster = _register_cluster(agent_version="1.11.0")
    _policy(cluster, "auto")  # an automatic fix would start at once; a proposed runbook still waits
    rb = _runbook(["oom_killed"])
    sent = _push_issue(cluster)["pending_actions"]
    acts = _actions(cluster)
    assert [a.action_type for a in acts] == ["runbook"]
    act = acts[0]
    assert act.status == "PENDING_APPROVAL" and (act.runbook_id, act.runbook_version) == (rb["id"], 1)
    assert json.loads(act.runbook_steps) == RESTART_CHECK
    assert f"Runbook '{rb['name']}'" in act.reason and "Out of memory" in act.reason
    assert all(t["action_id"] != act.id for t in sent)
    proposal = _stored_issue(cluster)["runbook_proposal"]
    assert proposal == {"id": rb["id"], "name": rb["name"], "version": 1, "status": "PENDING_APPROVAL",
                        "action_id": act.id, "reason": proposal["reason"]}
    # The next push doesn't propose it twice.
    _push_issue(cluster)
    assert len(_actions(cluster)) == 1


def test_an_operators_run_still_follows_the_policy_mode(ai_on):
    cluster = _register_cluster(agent_version="1.11.0")
    _policy(cluster, "auto")
    rb = _runbook(["oom_killed"])
    res = client.post(f"/api/v1/runbooks/{rb['id']}/run", json={"cluster_id": cluster["id"], "pod_name": POD, "namespace": NS})
    assert res.json()["status"] == "PENDING"


def test_without_a_linked_runbook_the_built_in_fix_is_used(ai_on):
    cluster = _register_cluster(agent_version="1.11.0")
    _runbook(["crash_loop"])  # linked to another error type
    _push_issue(cluster)
    assert [a.action_type for a in _actions(cluster)] == ["scale_memory"]
    assert "runbook_proposal" not in _stored_issue(cluster)


def test_an_agent_that_cant_run_runbooks_gets_the_built_in_fix(ai_on):
    cluster = _register_cluster(agent_version="1.10.0")
    _runbook(["oom_killed"])
    _push_issue(cluster, agent_version="1.10.0")
    assert [a.action_type for a in _actions(cluster)] == ["scale_memory"]


def test_stored_steps_that_cant_be_read_fall_back_to_the_built_in_fix(ai_on):
    cluster = _register_cluster(agent_version="1.11.0")
    rb = _runbook(["oom_killed"])
    with SessionLocal() as db:
        db.query(RunbookDB).filter(RunbookDB.id == rb["id"]).update({"steps_json": "[{\"type\": \"exec\"}]"})
        db.commit()
    _push_issue(cluster)
    assert [a.action_type for a in _actions(cluster)] == ["scale_memory"]


def test_a_proposal_the_policy_refuses_is_reported_and_no_built_in_fix_replaces_it(ai_on):
    cluster = _register_cluster(agent_version="1.11.0")
    _policy(cluster, "approve")  # scale_replicas isn't allowed
    rb = _runbook(["oom_killed"], steps=[{"type": "scale_replicas", "replicas": 4}])
    _push_issue(cluster)
    assert _actions(cluster) == []
    proposal = _stored_issue(cluster)["runbook_proposal"]
    assert proposal["id"] == rb["id"] and proposal["status"] == "BLOCKED_BY_POLICY"
    assert "Change the number of pods" in proposal["reason"] and proposal["action_id"] is None


def test_nothing_is_proposed_when_ai_auto_heal_is_off(monkeypatch):
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda org_id: {"enabled": False})
    cluster = _register_cluster(agent_version="1.11.0")
    _runbook(["oom_killed"])
    _push_issue(cluster)
    assert _actions(cluster) == []
    assert _stored_issue(cluster)["runbook_proposal"]["status"] == "SKIPPED"


def test_the_analysis_worker_proposes_it_too(monkeypatch):
    cluster = _register_cluster(agent_version="1.11.0")
    rb = _runbook(["oom_killed"])
    # The push stores the issue with auto-heal off; the worker then runs with it on.
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda org_id: {"enabled": False})
    _push_issue(cluster)
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda org_id: {"enabled": True, "auto_heal": True})
    job = {"cluster_id": cluster["id"], "cluster_name": "rb", "org_id": cluster["org"], "issues": [OOM], "deployments": DEPLOYMENTS}
    with SessionLocal() as db:
        res = asyncio.run(process_analysis_job(job, db=db))
    assert [q["runbook"]["id"] for q in res["queued_actions"]] == [rb["id"]]
    acts = _actions(cluster)
    assert [(a.action_type, a.status) for a in acts] == [("runbook", "PENDING_APPROVAL")]
    assert _stored_issue(cluster)["runbook_proposal"]["action_id"] == acts[0].id


def test_proposal_view_names_the_runbook_and_the_outcome():
    assert rbs.proposal_view({"pending_approval": True, "action_id": "a1", "runbook": {"id": "rb-1", "name": "n", "version": 2}}) \
        == {"id": "rb-1", "name": "n", "version": 2, "status": "PENDING_APPROVAL", "action_id": "a1", "reason": None}
    assert rbs.proposal_view({"status": "SKIPPED", "reason": "off"})["status"] == "SKIPPED"
    assert rbs.runbook_for_error(None, "org", None) is None
    assert rbs.runbook_for_error(None, "org", "not_a_kind") is None
