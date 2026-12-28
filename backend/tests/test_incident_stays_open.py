"""An incident of a crashing pod stays open until the pod has really been steady (agent 1.17.0).

Found on a real cluster: a crashing app runs for a moment each time Kubernetes starts it again. A report made right then
showed no error, so the incident was resolved, and opened again 16 seconds later, with a new diagnosis and a new alert.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.agent.push_agent as agent
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB
from app.main import app
from tests.db_cleanup import purge_clusters

client = TestClient(app)
NS = "shop"


def _pod(name="api-1-a", uid="u1", state=None, restarts=3, crashed=True, ns=NS, container="app", **meta):
    cs = {"name": container, "restartCount": restarts, "state": state or {}}
    if crashed:
        cs["lastState"] = {"terminated": {"reason": "Error", "exitCode": 1}}
    return {"metadata": {"name": name, "namespace": ns, "uid": uid, **meta}, "spec": {"containers": [{"name": container, "image": "x"}]},
            "status": {"phase": "Running", "containerStatuses": [cs]}}


def _running(seconds):
    return {"running": {"startedAt": (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")}}


CRASHED = {"terminated": {"reason": "Error", "exitCode": 1}}
BACK_OFF = {"waiting": {"reason": "CrashLoopBackOff", "message": "back-off 40s"}}
DELETED = "2026-12-26T12:00:00Z"


@pytest.fixture
def scan(monkeypatch):
    """scan(pods): what the agent reports for a cluster with these pods."""
    monkeypatch.setenv("ZELQORA_TRIVY_SCAN", "false")
    monkeypatch.setattr(agent, "_failing_pods", {})
    monkeypatch.setattr(agent, "fetch_pod_metrics", lambda: {})
    monkeypatch.setattr(agent, "fetch_pod_logs", lambda *a, **k: "cannot reach the database")
    monkeypatch.setattr(agent, "fetch_pod_events", lambda *a, **k: [])
    for reads_kubectl in ("collect_deployment_revisions", "collect_pvc_claims", "collect_configmap_hashes", "collect_workload_revisions"):
        monkeypatch.setattr(agent, reads_kubectl, lambda *a, **k: [])
    monkeypatch.setattr(agent, "collect_trivy_operator_reports", lambda: None)

    def _scan(*pods):
        monkeypatch.setattr(agent, "run_kubectl_json", lambda args: {"items": list(pods) if args == ["get", "pods", "-A"] else []})
        return agent.collect_cluster_telemetry("steady")

    return _scan


@pytest.fixture
def cluster():
    data = client.post("/api/v1/clusters", json={"name": f"steady-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid = data["cluster_id"]

    def push(report):
        res = client.post("/api/v1/telemetry/push", json={**report, "cluster_id": cid}, headers={"X-Zelqora-Agent-Token": data["agent_token"]})
        assert res.status_code == 200, res.text

    def incidents():
        with SessionLocal() as db:
            rows = db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).order_by(IncidentDB.created_at).all()
            return [(i.pod_name, i.status) for i in rows]

    def details(event_type):
        with SessionLocal() as db:
            return [e.details for e in db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cid, IncidentEventDB.event_type == event_type)]

    yield SimpleNamespace(id=cid, push=push, incidents=incidents, details=details)
    with SessionLocal() as db:
        purge_clusters(db, cid)
        db.commit()


def test_a_crash_loop_is_one_incident_until_the_pod_is_steady(scan, cluster):
    for state in (CRASHED, _running(2), BACK_OFF, _running(20), CRASHED, _running(270)):
        cluster.push(scan(_pod(state=state)))
        assert cluster.incidents() == [("api-1-a", "ACTIVE")]
    with SessionLocal() as db:
        assert db.get(ClusterDB, cluster.id).overall_status == "Warning"  # nor does the cluster look healthy in between
    [issue] = client.get(f"/api/v1/clusters/{cluster.id}").json()["issues"]
    assert issue["running_again"] is True and issue["status"] == "Error"

    cluster.push(scan(_pod(state=_running(301))))
    assert cluster.incidents() == [("api-1-a", "RESOLVED")]
    assert cluster.details("RESOLVED") == ["The last report no longer shows this error."]
    assert len(cluster.details("DETECTED")) == 1


@pytest.mark.parametrize("after", [
    (_pod(name="web-1-c", uid="u3", state=_running(9000), restarts=0, crashed=False),),  # removed; another app runs
    (_pod(name="api-2-b", uid="u2", state=_running(5), restarts=0, crashed=False),),  # replaced by a fix or a new version
    (_pod(uid="u2", state=_running(5), restarts=0, crashed=False),),  # a StatefulSet's new pod has the old name
    (_pod(state=_running(5), deletionTimestamp=DELETED),),  # on its way out
    (_pod(state=CRASHED, deletionTimestamp=DELETED),),
    (_pod(state=BACK_OFF, deletionTimestamp=DELETED),),
])
def test_a_pod_that_is_gone_or_replaced_resolves_at_once(scan, cluster, after):
    cluster.push(scan(_pod(state=CRASHED)))
    cluster.push(scan(*after))
    assert cluster.incidents() == [("api-1-a", "RESOLVED")]


def test_a_restarted_app_has_no_second_incident_when_its_old_pod_ends(scan, cluster):
    """Found by the real-cluster test: the old pod runs on for some seconds after the restart, then exits with an error."""
    new = _pod(name="api-2-b", uid="u2", state=_running(5), restarts=0, crashed=False)
    cluster.push(scan(_pod(state=CRASHED)))
    for state in (_running(5), CRASHED):
        cluster.push(scan(_pod(state=state, deletionTimestamp=DELETED), new))
        assert cluster.incidents() == [("api-1-a", "RESOLVED")]


@pytest.mark.parametrize("exit_code", [1, 137, 143])
def test_a_healthy_pod_that_is_stopped_opens_nothing(scan, cluster, exit_code):
    """An update stops the old pods. An app that doesn't stop in time is killed (137), which isn't out of memory."""
    ended = {"terminated": {"reason": "Error", "exitCode": exit_code}}
    report = scan(_pod(state=ended, restarts=0, crashed=False, deletionTimestamp=DELETED))
    assert not report["issues"]
    cluster.push(report)
    assert cluster.incidents() == []
    [issue] = scan(_pod(state=ended, restarts=0, crashed=False))["issues"]  # nobody deleted this one
    assert issue["pod_name"] == "api-1-a"


def test_an_error_that_was_no_crash_resolves_at_once(scan, cluster):
    """The missing secret was created, or the image can be downloaded now: the container starts for the first time."""
    cluster.push(scan(_pod(state={"waiting": {"reason": "CreateContainerConfigError"}}, restarts=0, crashed=False)))
    cluster.push(scan(_pod(state=_running(5), restarts=0, crashed=False)))
    assert cluster.incidents() == [("api-1-a", "RESOLVED")]


def test_a_crash_nobody_reported_opens_nothing(scan):
    """An app that waits for its database by crashing once at startup, between two reports."""
    report = scan(_pod(state=_running(5), restarts=1))
    assert (report["issues"], report["overall_status"]) == ([], "Healthy")
    assert [w["pod_name"] for w in report["workloads"]] == ["api-1-a"]


def test_the_kept_issue_is_the_one_reported_and_ends_with_the_next_scan(scan):
    [first] = scan(_pod(state=CRASHED))["issues"]
    kept = scan(_pod(state=_running(5), restarts=4))
    assert kept["issues"] == [{**first, "running_again": True}]  # same restarts: the same diagnosis, not a new one
    assert (kept["problematic_pods_count"], kept["workloads"]) == (1, [])
    [again] = scan(_pod(state=CRASHED, restarts=4))["issues"]
    assert again["restart_count"] == 4 and "running_again" not in again
    assert scan(_pod(state=_running(400)))["issues"] == [] and agent._failing_pods == {}


def test_a_start_time_that_cannot_be_read_does_not_keep_an_issue_forever(scan):
    scan(_pod(state=CRASHED))
    assert scan(_pod(state={"running": {}}))["issues"] == []


def test_a_healthy_container_beside_the_crashing_one_does_not_end_it(scan):
    pod = _pod(state=CRASHED)
    pod["status"]["containerStatuses"].insert(0, {"name": "proxy", "restartCount": 0, "state": _running(9000)})
    scan(pod)
    pod["status"]["containerStatuses"][1]["state"] = _running(5)
    assert len(scan(pod)["issues"]) == 1


def test_pods_with_the_same_name_in_two_namespaces_are_both_reported(scan):
    report = scan(_pod(name="db-0", uid="u1", state=CRASHED), _pod(name="db-0", uid="u2", ns="other", state=CRASHED))
    assert {i["namespace"] for i in report["issues"]} == {NS, "other"}
