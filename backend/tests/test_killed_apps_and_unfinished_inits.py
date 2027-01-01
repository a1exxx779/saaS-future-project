"""Two failures named for what they are (agent 1.25.0): an app that was killed is out of memory only when Kubernetes says so,
and an init container that never finishes is reported, since the app can't start before it has."""

from __future__ import annotations

import pytest

import app.agent.push_agent as agent
from app.db.database import SessionLocal
from app.db.models import IncidentDB
from app.services.ai_learning import generate_error_signature
from app.services.fix_planner import (
    CRASH_AFTER_ROLLOUT,
    CRASH_LOOP,
    NOT_A_DEPLOYMENT,
    OOM_KILLED,
    PROBE_FAILING,
    STUCK_STARTING,
    failure_family,
    plan_fix,
    ran_out_of_memory,
)
from tests.test_apps_that_never_start import NS, _ago, _dep, _issue, event, running, scan, starting  # noqa: F401  (a fixture)
from tests.test_incident_stays_open import cluster  # noqa: F401  (a fixture)

CHECK = event("Unhealthy", "Liveness probe failed: connection refused")
KILLING = event("Killing", "Container app failed liveness probe, will be restarted", "Normal")
BACK_OFF = event("BackOff", "Back-off restarting failed container app in pod api-1")
OTHERS = [event("Pulled", 'Container image "shop/api:2" already present', "Normal"), event("Created", "Created container app", "Normal"), BACK_OFF]


def killed(reason, *, between_crashes=False):
    """A pod whose container ended with exit code 137, for `reason` in Kubernetes' words."""
    pod = running(1, restarts=3, probes={"resources": {"limits": {"memory": "256Mi"}}})
    ended = {"terminated": {"reason": reason, "exitCode": 137}}
    waiting = {"waiting": {"reason": "CrashLoopBackOff", "message": "back-off 40s restarting failed container"}}
    pod["status"]["containerStatuses"][0].update(state=ended if between_crashes else waiting, lastState=ended)
    return pod


# ------------------------------------------------------------------------------------------------- killed, by whom?

@pytest.mark.parametrize("between_crashes, statuses", [(True, ("OOMKilled", "Error")), (False, ("CrashLoopBackOff", "CrashLoopBackOff"))])
def test_only_kubernetes_word_makes_it_out_of_memory(scan, between_crashes, statuses):  # noqa: F811
    for reason, status, kind, action in (("OOMKilled", statuses[0], OOM_KILLED, "scale_memory"), ("Error", statuses[1], CRASH_LOOP, None)):
        [issue] = scan(killed(reason, between_crashes=between_crashes), events=OTHERS)
        plan = plan_fix({**issue, "owner_kind": "Deployment", "owner_name": "api"})
        assert (issue["status"], plan["kind"], plan["action"]) == (status, kind, action), reason
        assert ("was killed (exit code 137), but Kubernetes doesn't say" in plan["problem"]) == (reason == "Error")


def test_a_kill_without_a_reason_is_no_guess_either(scan):  # noqa: F811
    [issue] = scan(killed(None, between_crashes=True))
    assert (issue["status"], issue["last_reason"]) == ("TerminatedError", "Exit code 137")
    assert plan_fix({**issue, "owner_kind": "Deployment", "owner_name": "api"})["action"] is None


@pytest.mark.parametrize("events, sent", [
    ([CHECK, *OTHERS], [CHECK, *OTHERS]),  # older than the last three, and still sent
    ([CHECK, KILLING, BACK_OFF], [CHECK, KILLING, BACK_OFF]),
    ([event("Scheduled", "Assigned", "Normal"), *OTHERS], OTHERS),
    ([event("Unhealthy", "Readiness probe failed: 503"), *OTHERS], OTHERS),  # never stops a container
])
def test_the_health_check_that_killed_it_is_sent(scan, monkeypatch, events, sent):  # noqa: F811
    for between_crashes in (True, False):
        [issue] = scan(killed("Error", between_crashes=between_crashes), events=events)
        assert issue["recent_events"] == sent
    asked = []
    monkeypatch.setattr(agent, "fetch_pod_events", lambda *a, limit, **k: asked.append(limit) or [])
    for reason in ("Error", "OOMKilled"):
        agent.crash_events("api-1", NS, killed(reason)["status"]["containerStatuses"][0])
    assert asked == [20, 3]


@pytest.mark.parametrize("status, reason, message, events, memory", [
    ("OOMKilled", "Exit code 137", "Exit code 137: OOMKilled", [], True),
    ("CrashLoopBackOff", "OOMKilled (exit code 137)", "back-off", [], True),
    ("CrashLoopBackOff", "OOMKilled (exit code 137)", "back-off", [CHECK], True),  # it slows down before it is killed
    ("OOMKilled", "Exit code 137", "", [], True),  # no word at all: the usual cause
    ("OOMKilled", "", "", [], True),
    ("OOMKilled", "Exit code 137", "Exit code 137: Error", [], False),  # an agent before 1.25.0
    ("OOMKilled", "Exit code 137", "Exit code 137: Failed", [], False),
    ("CrashLoopBackOff", "Error (exit code 137)", "back-off", [], False),
    ("Error", "Exit code 137", "", [], False),  # a cluster read with a kubeconfig
    ("OOMKilled", "Exit code 137", "", [KILLING], False),
    ("CrashLoopBackOff", "Error (exit code 1)", "back-off", [], False),
])
def test_what_counts_as_out_of_memory(status, reason, message, events, memory):
    assert ran_out_of_memory(status, reason, message, events) is memory
    plan = plan_fix(_issue(status, message, last_reason=reason, recent_events=events))
    assert (plan["kind"] == OOM_KILLED) is memory and (plan["action"] == "scale_memory") is memory


def test_a_killed_app_gets_what_fits_it():
    issue = _issue("CrashLoopBackOff", last_reason="Error (exit code 137)", restart_count=4, memory_limit_mb=0, log_tail="FATAL: queue is gone")
    plan = plan_fix(issue, [_dep(new=False)])
    assert (plan["kind"], plan["action"]) == (CRASH_LOOP, None) and plan["command"].startswith("kubectl describe pod")
    assert "FATAL: queue is gone" in plan["problem"] and "node most likely ran out" not in plan["problem"]
    by_check = plan_fix({**issue, "recent_events": [KILLING]}, [_dep(new=False)])  # the line about the check itself is gone
    assert (by_check["kind"], by_check["action"]) == (PROBE_FAILING, None)
    back = plan_fix(issue, [_dep()])  # a new version that never worked
    assert (back["kind"], back["action"], back["rollback_to"]) == (CRASH_AFTER_ROLLOUT, "rollback", "1")
    assert plan_fix({**issue, "owner_kind": "", "owner_name": ""})["kind"] == NOT_A_DEPLOYMENT


def test_what_was_learned_about_memory_is_not_used_for_it():
    assert generate_error_signature("CrashLoopBackOff", "OOMKilled (exit code 137)") == "SIG_OOM_EXIT_137_MEMORY_EXHAUSTED"
    assert generate_error_signature("CrashLoopBackOff", "Error (exit code 137)") == "SIG_CRASH_LOOP_STARTUP_PANIC"


# --------------------------------------------------------------------------------- an init container that never finishes

WAIT = {"name": "wait-for-db", "image": "busybox:1.36"}


def waiting(seconds, *, spec=None, owner=None, **meta):
    """A pod whose init container runs since `seconds`, so its app waits."""
    pod = starting(seconds + 5, reason="PodInitializing", init_specs=[spec or WAIT],
                   inits=[{"name": "wait-for-db", "restartCount": 0, "state": {"running": {"startedAt": _ago(seconds)}}}])
    pod["metadata"].update(meta, **({"ownerReferences": [owner]} if owner else {}))
    return pod


@pytest.fixture(autouse=True)
def _default_time(monkeypatch):
    monkeypatch.delenv("INIT_AFTER_SECONDS", raising=False)


def test_an_init_container_that_never_finishes_is_reported_with_its_log(scan):  # noqa: F811
    [issue] = scan(waiting(905))
    assert (issue["status"], issue["container_name"], issue["image"]) == ("InitNotFinished", "wait-for-db", "busybox:1.36")
    assert issue["message"] == "Init container wait-for-db still runs after 15 minutes, and the app starts only once it has finished."
    assert issue["log_tail"] == "waiting for db:5432" and scan.calls == [{"lines": 35, "previous": False}]


JOB = {"controller": True, "kind": "Job", "name": "import", "apiVersion": "batch/v1"}


@pytest.mark.parametrize("make_pod", [
    lambda: waiting(880),  # at work
    lambda: waiting(9000, deletionTimestamp="2026-12-26T12:00:00Z"),
    lambda: waiting(9000, owner=JOB),  # long work is what a job is for
])
def test_when_a_running_init_container_is_no_problem(scan, make_pod):  # noqa: F811
    assert scan(make_pod()) == []


def test_a_sidecar_runs_forever_on_purpose(scan):  # noqa: F811
    assert agent.unfinished_init(waiting(9000, spec={**WAIT, "restartPolicy": "Always"})) is None
    assert scan(waiting(9000), node_ready="Unknown") == []  # nor is anything said about the pods of a lost node


def test_its_time_can_be_changed_but_not_to_nothing(scan, monkeypatch):  # noqa: F811
    monkeypatch.setenv("INIT_AFTER_SECONDS", "3600")
    assert scan(waiting(3000)) == []
    monkeypatch.setenv("INIT_AFTER_SECONDS", "0")
    assert scan(waiting(50)) == []
    [issue] = scan(waiting(65))
    assert "still runs after 1 minute, and" in issue["message"]


def test_logs_are_read_for_a_few_of_them_and_all_are_reported(scan):  # noqa: F811
    pods = [waiting(9000, name=f"api-{n}") for n in range(agent.MAX_UNREADY_DETAILS + 5)]
    assert len(scan(*pods)) == len(pods) and len(scan.calls) == agent.MAX_UNREADY_DETAILS


def test_its_plan_explains_and_goes_back_only_after_a_person_agreed():
    message = "Init container wait-for-db still runs after 15 minutes, and the app starts only once it has finished."
    issue = _issue("InitNotFinished", message, container_name="wait-for-db", last_reason="InitNotFinished")
    plan = plan_fix(issue, [_dep(new=False)])
    assert (plan["kind"], plan["action"]) == (STUCK_STARTING, None)
    assert "can't start: init container wait-for-db still runs after 15 minutes" in plan["problem"]
    assert plan["command"] == f"kubectl logs api-h2-aaaaa -n {NS} -c wait-for-db" and "let it finish" in plan["fix"]
    back = plan_fix(issue, [_dep()])
    assert (back["kind"], back["action"], back["rollback_to"], back["needs_approval"]) == (STUCK_STARTING, "rollback", "1", True)
    assert "let it finish" in back["fix"]
    assert failure_family("InitNotFinished") == failure_family("ContainerCreating") == "starting"


def test_its_incident_ends_when_it_has_finished(scan, cluster):  # noqa: F811
    def push(*pods):
        cluster.push({"cluster_name": "inits", "agent_version": agent.AGENT_VERSION, "total_pods": len(pods), "issues": scan(*pods)})
        with SessionLocal() as db:
            return [(i.issue_type, i.status) for i in db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster.id)]

    assert push(waiting(600)) == []
    assert push(waiting(1000)) == [("InitNotFinished", "ACTIVE")]
    assert push(running(20, ready=True)) == [("InitNotFinished", "RESOLVED")]
