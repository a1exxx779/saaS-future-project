"""QA round 5: the agent when kubectl fails, hangs or answers with something unreadable.

QA-025: a scan whose `kubectl get pods -A` failed was reported as a cluster with no pods and no errors, and the server
took it at its word: every open incident closed and every fix waiting for approval expired.
QA-026: a kubectl change that didn't finish in time stopped the fix on an exception, so a failed rollback after it,
and the change itself, went unreported.
"""

import json
import subprocess

import pytest

from app.agent import push_agent as pa
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, RemediationActionDB
from tests import test_v4_item19a_dry_run as dry_run_tests
from tests.action_keys import AGENT_TOKEN, signed
from tests.agent_fakes import FakeCluster, container_status, proc
from tests.db_cleanup import purge_clusters

NS = dry_run_tests.NS
POD = dry_run_tests.POD
client = dry_run_tests.client
_registered: list[str] = []


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    with SessionLocal() as db:
        purge_clusters(db, *_registered)
        db.commit()
    _registered.clear()


# ---------------------------------------------------------------------------------------------- the agent's scan

READY_NODE = {"metadata": {"name": "n1"}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}
RUNNING_POD = {
    "metadata": {"name": "zelqora-agent-0", "namespace": "zelqora"},
    "spec": {"containers": [{"name": "agent"}]},
    "status": {"phase": "Running", "containerStatuses": [container_status("agent")]},
}


def _scan_with(monkeypatch, pods_answer, nodes_answer=None):
    """Runs a scan whose `kubectl get pods -A` gives `pods_answer` (a CompletedProcess, or an exception to raise)."""
    seen = {}

    def fake_run(cmd, *args, **kwargs):
        joined = " ".join(cmd)
        if "get pods -A" in joined or "get nodes -o json" == joined[len("kubectl "):]:
            seen[joined] = kwargs.get("timeout")
            answer = pods_answer if "pods" in joined else (nodes_answer or proc(0, json.dumps({"items": [READY_NODE]})))
            if isinstance(answer, BaseException):
                raise answer
            if kwargs.get("check") and answer.returncode:
                raise subprocess.CalledProcessError(answer.returncode, cmd, answer.stdout, answer.stderr)
            return answer
        return proc(1, "", "not part of this test")

    monkeypatch.setattr(pa.subprocess, "run", fake_run)
    monkeypatch.setattr(pa, "collect_trivy_operator_reports", lambda *a, **k: {})
    return seen, lambda: pa.collect_cluster_telemetry("c1")


@pytest.mark.parametrize(
    "answer",
    [
        proc(1, "", "Error from server (TooManyRequests): the server has received too many requests"),
        proc(1, "", "Error from server (Forbidden): pods is forbidden"),
        subprocess.TimeoutExpired(["kubectl", "get", "pods"], pa.KUBECTL_LIST_TIMEOUT),
        proc(0, '{"items": [{"metadata": ', ""),  # cut off
        proc(0, json.dumps({"kind": "Status", "status": "Failure"}), ""),  # no list
    ],
    ids=["throttled", "forbidden", "no-answer", "truncated", "no-items"],
)
def test_a_scan_that_cant_list_the_pods_isnt_reported_as_a_cluster_without_errors(monkeypatch, answer):
    seen, scan = _scan_with(monkeypatch, answer)
    with pytest.raises(pa.ClusterUnreadable):
        scan()
    assert seen["kubectl get pods -A -o json"] == pa.KUBECTL_LIST_TIMEOUT  # a hung API server can't stop the agent


def test_a_scan_that_lists_the_pods_is_reported(monkeypatch):
    _, scan = _scan_with(monkeypatch, proc(0, json.dumps({"items": [RUNNING_POD]})))
    telemetry = scan()
    assert telemetry["total_pods"] == 1 and telemetry["total_nodes"] == 1 and telemetry["issues"] == []


def test_nodes_that_cant_be_listed_dont_stop_the_scan(monkeypatch):
    # An agent run by hand may not be allowed to list nodes; the pods are what incidents and fixes depend on.
    _, scan = _scan_with(monkeypatch, proc(0, json.dumps({"items": [RUNNING_POD]})),
                         nodes_answer=proc(1, "", "Error from server (Forbidden): nodes is forbidden"))
    telemetry = scan()
    assert telemetry["total_pods"] == 1 and telemetry["total_nodes"] == 0


class _Stop(BaseException):
    pass


def test_the_agent_pushes_nothing_for_a_scan_it_couldnt_make(monkeypatch, caplog):
    pushed = []
    monkeypatch.setattr(pa.sys, "argv", ["agent", "--url", "https://z.example", "--cluster-id", "c1"])
    monkeypatch.setenv("CLUSTER_TOKEN", AGENT_TOKEN)

    def unreadable(_name):
        raise pa.ClusterUnreadable("kubectl get pods -A failed: Error from server (TooManyRequests)")

    def stop(_seconds):
        raise _Stop

    monkeypatch.setattr(pa, "collect_cluster_telemetry", unreadable)
    monkeypatch.setattr(pa.urllib.request, "urlopen", lambda *a, **k: pushed.append(a))
    monkeypatch.setattr(pa.time, "sleep", stop)
    with pytest.raises(_Stop):
        pa.main()
    assert pushed == []
    assert "Couldn't read the cluster, so nothing is reported this time" in caplog.text


# ------------------------------------------------------------------------------------ the server, for older agents

def _register_cluster() -> dict:
    cluster = dry_run_tests._register_cluster(agent_version="1.11.0")
    _registered.append(cluster["id"])
    return cluster


def _push(cluster, **fields) -> dict:
    payload = {"cluster_id": cluster["id"], "cluster_name": "r5", "agent_version": "1.11.0",
               "deployments": dry_run_tests.DEPLOYMENTS, **fields}
    res = client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": cluster["token"]})
    assert res.status_code == 200, res.text
    return res.json()


FAILING = {"pod_name": POD, "namespace": NS, "status": "CrashLoopBackOff", "restart_count": 4,
           "message": "Back-off restarting failed container"}
WORKLOAD = {"name": POD, "namespace": NS, "status": "Running", "ready": "1/1", "restart_count": 4}
# What an agent up to 1.11.0 pushes when `kubectl get pods -A` fails (QA-025): the nodes, and nothing else.
UNREAD = {"overall_status": "Healthy", "total_nodes": 1, "ready_nodes": 1, "total_pods": 0, "problematic_pods_count": 0,
          "issues": [], "workloads": [], "namespaces": [], "pvcs": [], "configmaps": [], "security_findings": []}


def _state(cluster):
    with SessionLocal() as db:
        incident = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster["id"], IncidentDB.pod_name == POD).one()
        fixes = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster["id"],
                                                     RemediationActionDB.pod_name == POD).all()
        row = db.query(ClusterDB).filter(ClusterDB.id == cluster["id"]).one()
        return (incident.status, sorted(f.status for f in fixes),
                (row.overall_status, row.total_pods, row.problematic_pods_count, row.last_telemetry_pushed_at,
                 row.raw_telemetry_json))


def test_a_push_from_an_agent_that_couldnt_list_the_pods_closes_nothing():
    cluster = _register_cluster()
    _push(cluster, overall_status="Warning", total_pods=7, problematic_pods_count=1, issues=[FAILING],
          workloads=[WORKLOAD])
    with SessionLocal() as db:
        waiting = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster["id"],
                                                       RemediationActionDB.status == "PENDING_APPROVAL").count()
    if not waiting:
        dry_run_tests._queue(cluster)
    before = _state(cluster)
    assert before[0] == "ACTIVE" and "PENDING_APPROVAL" in before[1]

    _push(cluster, **UNREAD)

    assert _state(cluster) == before  # the incident stays open, the fix keeps waiting, the cluster keeps its data

    # A real report that the error is gone still closes the incident.
    _push(cluster, total_pods=7, problematic_pods_count=0, issues=[], workloads=[{**WORKLOAD, "restart_count": 0}])
    assert _state(cluster)[0] == "RESOLVED"


# ----------------------------------------------------------------------------------------- a fix when kubectl hangs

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


def _fix(action, pod):
    task = signed({"action_id": f"a-r5-{action}", "action_type": action, "pod_name": pod, "namespace": "prod"})
    return pa.execute_and_verify_remediation(task, "c1", "https://z.example/api/v1/telemetry/push", token=AGENT_TOKEN)


def _hang(cmd):
    return subprocess.TimeoutExpired(["kubectl", *cmd.split()], pa.KUBECTL_CHANGE_TIMEOUT)


def test_a_rollback_that_hangs_is_reported_with_the_failed_change(k8s, acks):
    pod = k8s.workload("web")
    k8s.fail.append(("rollout status", proc(1, "", "error: timed out waiting for the condition")))
    k8s.fail.append(("rollout undo", _hang("rollout undo")))

    ack = _fix("restart", pod)

    assert acks == [ack]
    assert ack["status"] == "FAILED" and ack["rolled_back"] is False
    # The restart was made and its pods never got ready: the report says so, and that undoing it failed too.
    assert "didn't become ready" in ack["verification_details"]
    assert "Rolling back failed too." in ack["verification_details"]
    assert "rollout undo timed out after 15 s" in ack["verification_details"]
    assert ack["executed_command"].endswith("kubectl rollout undo deployment/web -n prod")


def test_a_change_that_hangs_says_it_may_have_been_made(k8s, acks):
    pod = k8s.workload("web")
    k8s.fail.append(("rollout restart", _hang("rollout restart")))

    ack = _fix("restart", pod)

    assert ack["status"] == "FAILED" and ack["verified"] is False
    assert "may or may not have been made: check the workload before trying again" in ack["verification_details"]


def test_a_runbook_step_that_hangs_is_reported_as_that_step(k8s, acks):
    pod = k8s.workload("web")
    k8s.fail.append(("rollout restart", _hang("rollout restart")))
    task = signed({"action_id": "a-r5-runbook", "action_type": "runbook", "pod_name": pod, "namespace": "prod",
                   "runbook_steps": [{"type": "restart"}, {"type": "check_healthy"}]})

    ack = pa.execute_runbook(task, "c1", "https://z.example/api/v1/telemetry/push", token=AGENT_TOKEN)

    assert ack["status"] == "FAILED"
    assert [s["status"] for s in ack["steps"]] == ["FAILED"]
    assert "rollout restart timed out after 15 s" in ack["steps"][0]["details"]
    assert "the 1 step(s) after it didn't run" in ack["verification_details"]
