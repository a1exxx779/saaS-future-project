"""Failures without a crash (agent 1.18.0): an app that never becomes ready, a pod stuck while starting, and a container
that can't be started. An app that only starts slowly is not one of them.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app.agent.push_agent as agent
from app.db.database import SessionLocal
from app.db.models import IncidentDB
from app.main import app
from app.services import version_history as vh
from app.services.fix_planner import (
    CANNOT_START,
    CONFIG_MISSING,
    CRASH_AFTER_ROLLOUT,
    IMAGE_PULL,
    PROBE_FAILING,
    STUCK_STARTING,
    UNSCHEDULABLE,
    failure_family,
    plan_fix,
)
from app.services.remediation_policy import upsert_cluster_policy
from tests.test_rollback_to_working_version import GOOD, NS, world  # noqa: F401  (a fixture)

client = TestClient(app)

NO_SECRET = 'MountVolume.SetUp failed for volume "certs" : secret "payments-tls" not found'
NO_PROGRAM = (
    'failed to create containerd task: failed to create shim task: OCI runtime create failed: runc create failed: unable to start '
    'container process: error during container init: exec: "/app/sevrer": stat /app/sevrer: no such file or directory: unknown'
)
CHECK_FAILED = "9s  Warning  Unhealthy  pod/api-1  Readiness probe failed: HTTP probe failed with statuscode: 503"


def _ago(seconds):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


def event(reason, message, kind="Warning"):
    return f"2m10s       {kind}   {reason}   pod/api-1   {message}"


def running(started, ready_changed=None, *, ready=False, probes=None, restarts=0, conditions=None, last=None, name="api-1", **meta):
    """A pod whose container runs since `started` seconds, and whose Ready condition changed `ready_changed` seconds ago."""
    cs = {"name": "app", "ready": ready, "restartCount": restarts, "state": {"running": {"startedAt": _ago(started)}}}
    if last is not None:
        cs["lastState"] = {"terminated": {"reason": "Completed" if last == 0 else "Error", "exitCode": last}}
    since = started + 5 if ready_changed is None else ready_changed
    return {
        "metadata": {"name": name, "namespace": NS, "uid": "u1", **meta},
        "spec": {"nodeName": "n1", "containers": [{"name": "app", "image": "shop/api:2", **(probes or {})}]},
        "status": {"phase": "Running", "containerStatuses": [cs],
                   "conditions": conditions or [{"type": "Ready", "status": "True" if ready else "False", "lastTransitionTime": _ago(since)}]},
    }


def starting(seconds, *, inits=(), init_specs=(), reason="ContainerCreating", node="n1"):
    """A pod that got its node `seconds` ago and whose container isn't there yet."""
    return {
        "metadata": {"name": "api-1", "namespace": NS, "uid": "u1"},
        "spec": {"nodeName": node, "containers": [{"name": "app", "image": "shop/api:2"}], "initContainers": list(init_specs)},
        "status": {"phase": "Pending", "conditions": [{"type": "PodScheduled", "status": "True", "lastTransitionTime": _ago(seconds)}],
                   "initContainerStatuses": list(inits),
                   "containerStatuses": [{"name": "app", "ready": False, "restartCount": 0, "state": {"waiting": {"reason": reason}}}]},
    }


@pytest.fixture
def scan(monkeypatch):
    """scan(pods, events=…): the issues the agent reports for a cluster with these pods."""
    monkeypatch.delenv("UNREADY_AFTER_SECONDS", raising=False)
    monkeypatch.setattr(agent, "_failing_pods", {})
    monkeypatch.setattr(agent, "fetch_pod_metrics", lambda: {})
    for reads_kubectl in ("collect_deployment_revisions", "collect_pvc_claims", "collect_configmap_hashes", "collect_workload_revisions"):
        monkeypatch.setattr(agent, reads_kubectl, lambda *a, **k: [])
    monkeypatch.setattr(agent, "collect_trivy_operator_reports", lambda: None)
    calls = []

    def _scan(*pods, events=(), node_ready="True"):
        node = {"metadata": {"name": "n1"}, "status": {"conditions": [{"type": "Ready", "status": node_ready}]}}
        monkeypatch.setattr(agent, "run_kubectl_json", lambda args: {"items": {"pods": list(pods), "nodes": [node]}.get(args[1], [])})
        monkeypatch.setattr(agent, "fetch_pod_events", lambda *a, **k: calls.append("events") or list(events))
        monkeypatch.setattr(agent, "fetch_pod_logs", lambda *a, **k: calls.append(k) or "waiting for db:5432")
        return agent.collect_cluster_telemetry("starts")["issues"]

    _scan.calls = calls
    return _scan


# ------------------------------------------------------------------------------------------ an app that never becomes ready

def test_an_app_that_never_becomes_ready_is_reported_with_its_check_and_log(scan):
    [issue] = scan(running(301), events=[CHECK_FAILED])
    assert (issue["status"], issue["container_name"], issue["image"]) == ("NotReady", "app", "shop/api:2")
    assert issue["recent_events"] == [CHECK_FAILED] and issue["log_tail"] == "waiting for db:5432"
    assert scan.calls[-1]["previous"] is False  # the log of the container that runs, not of one before it


STARTUP = {"startupProbe": {"periodSeconds": 10, "failureThreshold": 60}}


# Each pod is made when its test runs: its times count from then.
@pytest.mark.parametrize("make_pod, reported", [
    (lambda: running(270), False),  # a normal slow start
    (lambda: running(500, probes=STARTUP), False),  # its own startup check allows it 10 minutes
    (lambda: running(640, probes=STARTUP), True),
    (lambda: running(400, probes={"readinessProbe": {"initialDelaySeconds": 600}}), False),
    (lambda: running(9000, ready=True), False),
    (lambda: running(9000, 60), False),  # was ready, fails for a minute: a short hiccup
    (lambda: running(9000, 125), True),  # was ready, and stopped being it
    (lambda: running(20, 9000, restarts=1), False),  # started again: its time starts again too
    (lambda: running(9000, deletionTimestamp="2026-12-26T12:00:00Z"), False),
    (lambda: running(9000, conditions=[{"type": "Ready", "status": "False", "reason": "ReadinessGatesNotReady"}], ready=True), False),  # a load balancer's
])
def test_when_a_running_app_counts_as_not_ready(scan, make_pod, reported):
    assert [i["status"] for i in scan(make_pod())] == (["NotReady"] if reported else [])


def test_the_waiting_time_can_be_changed_but_not_to_nothing(scan, monkeypatch):
    monkeypatch.setenv("UNREADY_AFTER_SECONDS", "900")
    assert scan(running(800)) == []
    monkeypatch.setenv("UNREADY_AFTER_SECONDS", "0")
    assert scan(running(20)) == [] and len(scan(running(31))) == 1
    monkeypatch.setenv("UNREADY_AFTER_SECONDS", "soon")
    assert scan(running(270)) == []


def test_pods_of_a_lost_node_are_not_each_reported(scan):
    assert scan(running(9000, 600), starting(9000), node_ready="Unknown") == []
    assert scan.calls == []  # reading their logs would only time out


def test_details_are_read_for_a_few_pods_and_all_are_reported(scan):
    pods = [running(9000, name=f"api-{n}") for n in range(agent.MAX_UNREADY_DETAILS + 5)]
    assert len(scan(*pods, events=[CHECK_FAILED])) == len(pods)
    assert len(scan.calls) == 2 * agent.MAX_UNREADY_DETAILS


def test_a_crash_loop_without_an_error_code_is_one_incident_too(scan):
    """Its health check stops it and it ends cleanly: exit code 0 each time."""
    loop = running(1, restarts=5, last=0)
    loop["status"]["containerStatuses"][0]["state"] = {"waiting": {"reason": "CrashLoopBackOff"}}
    assert [i["status"] for i in scan(loop)] == ["CrashLoopBackOff"]
    assert [i.get("running_again") for i in scan(running(20, restarts=6, last=0))] == [True]
    assert scan(running(301, 290, restarts=6, last=0, ready=True)) == []


# ------------------------------------------------------------------------------------------------ stuck while starting

MOUNT = event("FailedMount", NO_SECRET)
TIMED_OUT = event("FailedMount", "Unable to attach or mount volumes: unmounted volumes=[certs]: timed out waiting for the condition")
PULLING = event("Pulling", 'Pulling image "shop/api:2"', "Normal")


def _at_work(seconds):
    return {"name": "prepare", "state": {"running": {"startedAt": _ago(seconds)}}}


def _done():
    return {"name": "prepare", "state": {"terminated": {"exitCode": 0, "finishedAt": _ago(30)}}}


@pytest.mark.parametrize("make_pod, events, status", [
    (lambda: starting(130), [MOUNT], "FailedMount"),
    (lambda: starting(130), [MOUNT, TIMED_OUT], "FailedMount"),
    (lambda: starting(130, reason="PodInitializing"), [event("FailedCreatePodSandBox", "no IP addresses available")], "FailedCreatePodSandBox"),
    (lambda: starting(130), [event("FailedAttachVolume", "Multi-Attach error for volume")], "FailedAttachVolume"),
    (lambda: starting(60), [MOUNT], None),  # the secret may come with the same release
    (lambda: starting(800), [PULLING], None),  # a large image
    (lambda: starting(800), [MOUNT, PULLING], None),  # the secret is there now
    (lambda: starting(901), [PULLING], "ContainerCreating"),
    (lambda: starting(3000, inits=[_at_work(600)], reason="PodInitializing"), [], None),  # an init container at work
    (lambda: starting(3000, inits=[_at_work(905)], reason="PodInitializing"), [], "InitNotFinished"),  # for too long (agent 1.25.0)
    (lambda: starting(3000, inits=[_done()], reason="PodInitializing"), [], None),  # it ended 30 seconds ago
    (lambda: starting(3000, inits=[_at_work(2990)], init_specs=[{"name": "prepare", "restartPolicy": "Always"}]), [], "ContainerCreating"),  # a sidecar
])
def test_when_a_starting_pod_counts_as_stuck(scan, make_pod, events, status):
    issues = scan(make_pod(), events=events)
    assert [i["status"] for i in issues] == ([status] if status else [])
    if MOUNT in events and issues:
        assert issues[0]["message"] == NO_SECRET  # the cause, not the "timed out" that follows from it


# --------------------------------------------------------------------------------------------- a container that can't start

@pytest.mark.parametrize("state, status", [
    ({"waiting": {"reason": "RunContainerError", "message": NO_PROGRAM}}, "RunContainerError"),
    ({"waiting": {"reason": "CreateContainerError", "message": NO_PROGRAM}}, "CreateContainerError"),
    ({"terminated": {"reason": "StartError", "exitCode": 128, "message": NO_PROGRAM}}, "StartError"),
    ({"waiting": {"reason": "CrashLoopBackOff", "message": "back-off 40s restarting failed container"}}, "CrashLoopBackOff"),
])
def test_a_container_that_cannot_be_started_says_why(scan, state, status):
    pod = running(1)
    pod["status"]["containerStatuses"][0].update(
        state=state, lastState={"terminated": {"reason": "StartError", "exitCode": 128, "message": NO_PROGRAM}})
    [issue] = scan(pod)
    assert (issue["status"], issue["message"]) == (status, NO_PROGRAM)
    plan = plan_fix(issue)
    assert (plan["kind"], plan["action"]) == (CANNOT_START, None)
    assert 'exec: "/app/sevrer": stat /app/sevrer: no such file or directory.' in plan["problem"] and "containerd" not in plan["problem"]


# ------------------------------------------------------------------------------------------------------------- the plans

def _dep(new=True, **more):
    log = {"since": "2026-12-26T12:00:00Z" if new else None, "ok_since": None, "worked": ["v1"] if new else ["v1", "v2"], "failed": []}
    return {"name": "api", "namespace": NS, "revision": "2", "replicas": 2, "updated_replicas": 2, "ready_replicas": 0, "version": "v2",
            "versions": [{"revision": "2", "version": "v2", "pod_hash": "h2"}, {"revision": "1", "version": "v1", "pod_hash": "h1"}],
            "version_log": log, **more}


def _issue(status, message="", **more):
    return {"pod_name": "api-h2-aaaaa", "namespace": NS, "status": status, "message": message, "container_name": "app",
            "owner_kind": "Deployment", "owner_name": "api", **more}


NO_CLAIM = '0/3 nodes are available: persistentvolumeclaim "data" not found. preemption: 0/3 nodes are available.'
CASES = [
    (_issue("NotReady", recent_events=[CHECK_FAILED]), PROBE_FAILING, "statuscode: 503", True),
    (_issue("FailedMount", NO_SECRET), CONFIG_MISSING, "secret 'payments-tls' doesn't exist in namespace shop", False),
    (_issue("FailedMount", "references non-existent secret key: tls.crt"), CONFIG_MISSING, "non-existent secret key: tls.crt", False),
    (_issue("CreateContainerConfigError", 'configmap "app-settings" not found'), CONFIG_MISSING, "config map 'app-settings'", False),
    (_issue("CreateContainerConfigError", "couldn't find key PASSWORD in Secret shop/db"), CONFIG_MISSING, "couldn't find key PASSWORD", False),
    (_issue("Pending", NO_CLAIM), CONFIG_MISSING, "storage claim 'data' doesn't exist", False),
    (_issue("CrashLoopBackOff", NO_PROGRAM, last_reason="StartError (exit code 128)"), CANNOT_START, "no such file or directory", False),
]


@pytest.mark.parametrize("issue, kind, says, asks_first", CASES)
def test_a_new_version_that_caused_it_goes_back_and_an_old_one_is_explained(issue, kind, says, asks_first):
    back = plan_fix(issue, [_dep()])
    assert (back["kind"], back["action"], back["rollback_to"], back["needs_approval"]) == (kind, "rollback", "1", asks_first)
    assert says in back["problem"] and "the last version that worked" in back["fix"]
    for known in ([_dep(new=False)], [{**_dep(), "versions": None}], []):  # it worked before; an older agent; not reported
        plan = plan_fix(issue, known)
        assert (plan["kind"], plan["action"]) == (kind, None)
        assert says in plan["problem"] and plan["fix"] and plan["command"]
    # A pod of the version before it, during a rollout, is no reason to undo the new one.
    assert plan_fix({**issue, "pod_name": "api-h1-aaaaa"}, [_dep()])["action"] is None


@pytest.mark.parametrize("status, message", [
    ("FailedAttachVolume", "Multi-Attach error for volume"), ("FailedCreatePodSandBox", "no IP addresses available"),
    ("ContainerCreating", "Not started after 15 minutes."), ("FailedMount", "mount.nfs: Connection timed out"),
])
def test_storage_and_network_are_not_the_new_versions_fault(status, message):
    plan = plan_fix(_issue(status, message), [_dep()])
    assert (plan["kind"], plan["action"]) == (STUCK_STARTING, None) and message.rstrip(".") in plan["problem"]


def test_a_crash_is_not_mistaken_for_a_failed_readiness_check():
    """A crashing app fails its readiness check as well; only a liveness or startup check stops a container."""
    crash = _issue("CrashLoopBackOff", last_reason="Error (exit code 1)", restart_count=4, recent_events=[CHECK_FAILED])
    assert (plan_fix(crash, [_dep()])["kind"], plan_fix(crash, [_dep()])["action"]) == (CRASH_AFTER_ROLLOUT, "rollback")
    stopped = {**crash, "recent_events": [event("Unhealthy", "Liveness probe failed: connection refused")]}
    plan = plan_fix(stopped, [_dep()])
    assert (plan["kind"], plan["action"], plan["needs_approval"]) == (PROBE_FAILING, "rollback", True)
    assert "Liveness probe failed: connection refused" in plan["problem"] and "pod/api-1" not in plan["problem"]


def test_other_plans_stay_as_they_were():
    full = plan_fix(_issue("Pending", "0/3 nodes are available: 3 Insufficient cpu."), [_dep()])
    assert (full["kind"], full["action"]) == (UNSCHEDULABLE, None)
    assert plan_fix(_issue("ErrImageNeverPull", "image is not present with pull policy of Never"), [_dep()])["kind"] == IMAGE_PULL
    assert [failure_family(s) for s in ("NotReady", "FailedMount", "FailedAttachVolume", "ErrImageNeverPull", "StartError")] == [
        "not_ready", "config", "starting", "image", "crash"]


# --------------------------------------------------------------------------------- the real agent, a small cluster, the server

NEVER_READY = "never-ready"


@pytest.fixture
def shop(world, monkeypatch):  # noqa: F811
    """The small cluster with one copy, where the version NEVER_READY runs without becoming ready. Revision 1 worked.

    As Kubernetes does, it keeps the old copy, which is ready, until the new one is."""
    pods, deployment = world.kube.pods, world.kube.deployment

    def one_pod():
        listed = pods()[:1]
        if world.kube.runs == NEVER_READY:
            listed[0]["status"] = running(world.started)["status"]
        return listed

    def one_copy():
        dep = deployment()
        dep["spec"]["replicas"] = 1
        dep["status"] = {"replicas": 2 if world.kube.runs == NEVER_READY else 1, "updatedReplicas": 1, "readyReplicas": 1}
        return dep

    world.kube.pods, world.kube.deployment, world.started = one_pod, one_copy, 60
    monkeypatch.setattr(vh, "WORKED_AFTER_SECONDS", 0)
    world.scan()
    monkeypatch.setattr(vh, "WORKED_AFTER_SECONDS", 300)
    return world


def _incidents(cluster_id):
    with SessionLocal() as db:
        return [(i.issue_type, i.status) for i in db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster_id, IncidentDB.pod_name.like("%aaaaa"))]


def test_a_new_version_that_never_becomes_ready_is_rolled_back(shop, monkeypatch):
    shop.kube.release(NEVER_READY)
    monkeypatch.setattr(vh, "WORKED_AFTER_SECONDS", 0)  # however long it takes: the ready copy is the old one
    shop.scan()
    shop.scan()
    assert _incidents(shop.id) == []  # it may only be starting
    shop.started = 400
    shop.scan()
    assert _incidents(shop.id) == [("NotReady", "ACTIVE")]
    plan = shop.plan()
    assert (plan["kind"], plan["action"], plan["rollback_to"]) == (PROBE_FAILING, "rollback", "1")
    assert shop.run("rollback").row.status == "COMPLETED" and shop.kube.runs == GOOD
    shop.scan()
    assert _incidents(shop.id) == [("NotReady", "RESOLVED")]


def test_it_waits_for_a_person_also_where_fixes_run_by_themselves(shop):
    with SessionLocal() as db:
        upsert_cluster_policy(db, shop.id, shop.org, mode="auto", allowed_actions=["*"], allowed_namespaces=["*"], max_actions_per_hour=100)
        db.commit()
    shop.kube.release(NEVER_READY)
    shop.started = 400
    assert shop.scan()["pending_actions"] == [] and shop.scan()["pending_actions"] == []
    assert shop.kube.runs == NEVER_READY
