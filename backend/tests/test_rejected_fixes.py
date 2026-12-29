"""A fix somebody rejected isn't back with the agent's next report.

Only running a job again, growing a volume and lowering a request remembered it. A rejected restart, rollback or memory
raise was proposed again about 15 seconds later, for as long as the app kept failing."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.db.database import SessionLocal
from app.db.models import ClusterDB, RemediationActionDB, RunbookDB
from app.main import app
from app.services import remediation_policy
from app.services.analysis_worker import process_analysis_job
from app.services.remediation_policy import _NOT_PROPOSED_AGAIN, SUPPORTED_ACTIONS, evaluate_and_queue_remediation, upsert_cluster_policy
from tests.db_cleanup import purge_clusters

client = TestClient(app)
NS = "shop"
STEPS = [{"type": "restart"}, {"type": "check_healthy"}]


def oom(pod="web-7d9f8b6c5d-aaaaa", revision="7", **fields):
    return {"pod_name": pod, "namespace": NS, "status": "OOMKilled", "last_reason": "OOMKilled", "restart_count": 3, "memory_limit": "256Mi",
            "memory_limit_mb": 256, "owner_kind": "Deployment", "owner_name": "web", "deployment_revision": revision, **fields}


@pytest.fixture
def cluster(monkeypatch):
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda org_id: {"enabled": True, "auto_heal": True})
    data = client.post("/api/v1/clusters", json={"name": f"rejected-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid, headers = data["cluster_id"], {"X-Zelqora-Agent-Token": data["agent_token"]}
    with SessionLocal() as db:
        org = db.get(ClusterDB, cid).org_id

    def push(*issues, revision="7"):
        payload = {"cluster_id": cid, "cluster_name": "rejected", "agent_version": "1.21.0", "problematic_pods_count": len(issues), "issues": list(issues),
                   "deployments": [{"name": "web", "namespace": NS, "replicas": 2, "ready_replicas": 0, "image": "shop/web:1", "revision": revision}]}
        res = client.post("/api/v1/telemetry/push", json=payload, headers=headers)
        assert res.status_code == 200, res.text

    def rows():
        with SessionLocal() as db:
            found = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).order_by(RemediationActionDB.queued_at).all()
            db.expunge_all()
            return found

    def fixes():
        """What was proposed, oldest first."""
        return [(a.action_type, a.status) for a in rows()]

    def decide(decision):
        (waiting,) = [a for a in rows() if a.status == "PENDING_APPROVAL"]
        assert client.post(f"/api/v1/remediations/{waiting.id}/{decision}").status_code == 200

    def change(**values):
        with SessionLocal() as db:
            for act in db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid):
                for name, value in values.items():
                    setattr(act, name, value)
            db.commit()

    def propose(action, pod="web-7d9f8b6c5d-aaaaa", **extra):
        with SessionLocal() as db:
            res = evaluate_and_queue_remediation(db, cid, org, pod, NS, action, reason="test", target_size="app:cpu=100m", **extra)
            db.commit()
        return res

    with SessionLocal() as db:
        upsert_cluster_policy(db, cid, org, mode="approve", allowed_actions=["*"], allowed_namespaces=["*", "kube-system"], max_actions_per_hour=100)
    yield SimpleNamespace(id=cid, org=org, push=push, rows=rows, fixes=fixes, decide=decide, change=change, propose=propose)
    with SessionLocal() as db:
        db.query(RunbookDB).filter(RunbookDB.name.like("rejected-%")).delete(synchronize_session=False)
        purge_clusters(db, cid)


def test_a_rejected_fix_is_not_back_with_the_next_report(cluster):
    cluster.push(oom())
    assert cluster.fixes() == [("scale_memory", "PENDING_APPROVAL")]
    cluster.decide("reject")
    cluster.push(oom())
    cluster.push(oom(restart_count=4))
    assert cluster.fixes() == [("scale_memory", "REJECTED")]


def test_nor_for_another_pod_of_the_app(cluster):
    cluster.push(oom())
    cluster.decide("reject")
    cluster.push(oom(), oom("web-7d9f8b6c5d-bbbbb"))  # one more copy fails
    cluster.push()
    cluster.push(oom("web-7d9f8b6c5d-ccccc"))  # a new incident, soon after
    assert cluster.fixes() == [("scale_memory", "REJECTED")]


def test_the_analysis_worker_and_a_scan_keep_to_it_too(cluster):
    cluster.push(oom())
    cluster.decide("reject")
    asyncio.run(process_analysis_job({
        "cluster_id": cluster.id, "org_id": cluster.org, "cluster_name": "rejected", "issues": [oom()], "deployments": [],
        "pushed_at": datetime.now(timezone.utc).isoformat(),
    }))
    scan = client.post(f"/api/v1/clusters/{cluster.id}/ai-scan")
    assert scan.status_code == 200, scan.text
    assert scan.json()["diagnoses"][0]["policy_status"] == "BLOCKED_BY_POLICY"
    assert cluster.fixes() == [("scale_memory", "REJECTED")]


@pytest.mark.parametrize("action", sorted(SUPPORTED_ACTIONS))
def test_every_kind_of_fix_remembers_it(cluster, action):
    cluster.push(oom())
    cluster.change(action_type=action, status="REJECTED")
    res = cluster.propose(action)
    assert (res["status"], res["blocked_by"]) == ("BLOCKED_BY_POLICY", "earlier_fixes")
    assert res["reason"] == "Somebody rejected this fix, so it isn't proposed again. An operator can still start it."
    assert cluster.propose(action, initiated_by="human")["status"] == "PENDING_APPROVAL", "a person can still ask for it"


def test_another_kind_of_fix_and_another_app_are_still_proposed(cluster):
    cluster.push(oom())
    cluster.decide("reject")
    api = oom("api-5f6c7d8e9a-aaaaa", owner_name="api", deployment_revision=None)
    cluster.push(oom(), api)
    assert [(a.pod_name, a.status) for a in cluster.rows()][1:] == [("api-5f6c7d8e9a-aaaaa", "PENDING_APPROVAL")]
    assert cluster.propose("restart")["status"] == "PENDING_APPROVAL"


def test_a_new_version_of_the_app_gets_its_own_proposal(cluster):
    cluster.push(oom())
    cluster.decide("reject")
    new = oom("web-5c4d3b2a1f-aaaaa", revision="8")
    cluster.push(new, revision="8")
    assert cluster.fixes() == [("scale_memory", "REJECTED"), ("scale_memory", "PENDING_APPROVAL")]
    cluster.decide("reject")
    cluster.push(new, revision="8")
    # Pods of both versions fail: rejecting it for one doesn't bring back the other's.
    cluster.push(oom(), new, revision="8")
    cluster.push(oom(), new, revision="8")
    assert [s for _, s in cluster.fixes()] == ["REJECTED", "REJECTED"]


def test_a_version_that_is_not_known_counts_as_the_same(cluster):
    cluster.push(oom())
    cluster.decide("reject")
    cluster.change(target_revision=None)
    cluster.push(oom(revision="8"), revision="8")
    assert cluster.fixes() == [("scale_memory", "REJECTED")]


@pytest.mark.parametrize("hours, still_open, proposed", [(23, False, False), (25, False, True), (25, True, False)])
def test_it_is_remembered_for_a_day_or_until_the_incident_is_over(cluster, hours, still_open, proposed):
    cluster.push(oom())
    cluster.decide("reject")
    then = datetime.now(timezone.utc) - timedelta(hours=hours)
    cluster.change(queued_at=then)
    if still_open:
        with SessionLocal() as db:
            for inc in db.query(remediation_policy.IncidentDB).filter(remediation_policy.IncidentDB.cluster_id == cluster.id):
                inc.created_at = (then - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S UTC")
            db.commit()
    else:
        cluster.push()
    cluster.push(oom())
    assert (len(cluster.fixes()) == 2) is proposed


def test_the_last_decision_counts(cluster):
    cluster.push(oom())
    cluster.decide("reject")
    cluster.change(queued_at=datetime.now(timezone.utc) - timedelta(hours=3))
    # A person starts it after all, and it helps for a while.
    later = cluster.propose("scale_memory", initiated_by="human")["action_id"]
    with SessionLocal() as db:
        act = db.get(RemediationActionDB, later)
        act.status, act.queued_at = "COMPLETED", datetime.now(timezone.utc) - timedelta(hours=2)
        db.commit()
    cluster.push(oom())
    assert [s for _, s in cluster.fixes()] == ["REJECTED", "COMPLETED", "PENDING_APPROVAL"]


def test_a_fix_nobody_decided_on_is_proposed_again(cluster):
    cluster.push(oom())
    cluster.change(status="EXPIRED")
    cluster.push(oom())
    assert [s for _, s in cluster.fixes()] == ["EXPIRED", "PENDING_APPROVAL"]


@pytest.mark.parametrize("action", sorted(a for a, ended in _NOT_PROPOSED_AGAIN.items() if "FAILED" in ended))
def test_a_fix_that_failed_can_have_changed_the_version_itself(cluster, action):
    cluster.push(oom())
    cluster.change(action_type=action, status="FAILED", target_revision="7")
    assert "didn't solve it" in cluster.propose(action, target_revision="8")["reason"]


def test_a_rejected_runbook_is_remembered_until_its_steps_or_the_app_change(cluster):
    body = {"name": f"rejected-{uuid.uuid4().hex[:6]}", "steps": STEPS, "triggers": ["oom_killed"]}
    runbook = client.post("/api/v1/runbooks", json=body).json()
    cluster.push()  # the agent's version, which decides whether it can run one
    cluster.push(oom())
    assert cluster.fixes() == [("runbook", "PENDING_APPROVAL")] and cluster.rows()[0].target_revision == "7"
    cluster.decide("reject")
    cluster.push(oom())
    assert cluster.fixes() == [("runbook", "REJECTED")], "neither it nor the built-in fix it replaces"
    shown = client.get(f"/api/v1/clusters/{cluster.id}").json()["issues"][0]["runbook_proposal"]
    assert (shown["status"], shown["blocked_by"]) == ("BLOCKED_BY_POLICY", "earlier_fixes") and "Somebody rejected this fix" in shown["reason"]

    assert client.put(f"/api/v1/runbooks/{runbook['id']}", json={**body, "steps": STEPS[:1]}).json()["version"] == 2
    cluster.push(oom())
    cluster.decide("reject")
    cluster.push(oom("web-5c4d3b2a1f-aaaaa", revision="8"), revision="8")
    assert [s for _, s in cluster.fixes()] == ["REJECTED", "REJECTED", "PENDING_APPROVAL"]
    # Unlike a single fix, a runbook that waits stays valid when the app moves on.
    cluster.push(oom("web-4b3a2f1e0d-aaaaa", revision="9"), revision="9")
    assert [s for _, s in cluster.fixes()] == ["REJECTED", "REJECTED", "PENDING_APPROVAL"]
