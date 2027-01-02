"""The AI diagnosis is told what fails (a pod, a job, a volume) with the agent's figures, and isn't asked about volumes."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app.core.cache import response_cache
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.services import analysis_worker
from app.services.ai_diagnosis import SYSTEM_PROMPT, build_user_prompt
from app.services.ai_gateway import call_copilot_chat
from app.services.ai_investigation import INVESTIGATION_PROMPT, Lookups
from app.services.analysis_worker import job_run, process_analysis_job
from app.services.copilot_context import cluster_context, fleet_context
from app.services.incident_story import question_about
from tests.test_v4_item21a_ai_investigation import cluster  # noqa: F401
from tests.test_v5_incident_workspace import client, ws  # noqa: F401

NS = "data"
VOLUME = {
    "pod_name": "orders-data", "namespace": NS, "status": "VolumeAlmostFull", "restart_count": 0, "last_reason": "93% full",
    "message": "It is 93% full: 1.4 GiB of 20 GiB left.", "owner_kind": "PersistentVolumeClaim", "owner_name": "orders-data",
    "volume": {"percent": 93, "size": "20Gi", "storage_class": "fast", "expandable": True, "shared": False, "can_grow": True},
}


def _run_of_a_job(run="nightly-export-1", trying=False, log="Error: connect ETIMEDOUT 10.0.9.4:5439"):
    return {
        "pod_name": "nightly-export", "namespace": NS, "status": "CronJobFailed", "restart_count": 0, "container_name": "export",
        "last_reason": "Error (exit code 1)", "message": f"The run is {run}. Kubernetes tried it 4 times and gave up.", "log_tail": log,
        "owner_kind": "CronJob", "owner_name": "nightly-export", "job": {"name": run, "still_trying": trying, "rerun": "ok"},
    }


# --- What the model reads ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("status, first, meaning", [
    ("JobFailed", "Job: thing", "a job runs once"),
    ("CronJobFailed", "Scheduled job (CronJob): thing", "each run is a new job"),
    ("VolumeAlmostFull", "Storage volume (PersistentVolumeClaim): thing", "fail once it is full"),
])
def test_what_is_not_a_pod_is_not_called_one(status, first, meaning):
    prompt = build_user_prompt("thing", NS, status, restart_count=0)
    assert prompt.startswith(first + "\n") and meaning in prompt
    # No container or restarts are made up for it.
    assert not any(word in prompt for word in ("Pod:", "Container:", "RestartCount"))


def test_a_pod_keeps_its_form_and_gets_no_made_up_container():
    prompt = build_user_prompt("web-1", "shop", "CrashLoopBackOff", container_name="web", restart_count=7)
    assert prompt.startswith("Pod: web-1\nNamespace: shop\nContainer: web\nStatus: CrashLoopBackOff\n") and "RestartCount: 7" in prompt
    assert "Container" not in build_user_prompt("web-1", "shop", "Pending")


def test_not_ready_is_explained_as_no_crash():
    assert "Status: NotReady (the container runs and hasn't crashed" in build_user_prompt("web-1", "shop", "NotReady")


def test_a_request_that_no_node_can_meet_comes_with_its_figures():
    requests = {"why": "ok", "asked": {"cpu": 64}, "largest_node": {"cpu": 3.9}}
    prompt = build_user_prompt("big-1", "shop", "Pending", reported={"requests": requests})
    assert "Requests: the pod asks for 64 CPUs, but the largest node it may run on has 3.9 CPUs." in prompt
    assert "Requests:" not in build_user_prompt("big-1", "shop", "Pending", reported={"requests": {"asked": {"cpu": "64; rm"}}})


@pytest.mark.parametrize("status, reason, limit, says", [
    ("OOMKilled", None, 512.0, "MemoryLimit: 512Mi"),
    ("CrashLoopBackOff", "Error (exit code 137)", 512.0, "MemoryLimit: 512Mi"),
    ("OOMKilled", None, 0, "MemoryLimit: none, so it didn't exceed a limit of its own"),
    ("CrashLoopBackOff", "Error (exit code 137)", 0, None),  # no word about memory, so none about its node either
    ("OOMKilled", None, None, None),
    ("OOMKilled", None, "lots", None),
    ("CrashLoopBackOff", "Error (exit code 1)", 512.0, None),
])
def test_the_memory_limit_is_told_where_it_matters(status, reason, limit, says):
    prompt = build_user_prompt("web-1", "shop", status, last_reason=reason, reported={"memory_limit_mb": limit})
    assert says in prompt if says else "MemoryLimit" not in prompt


PROBE = ["Liveness probe failed: HTTP probe failed with statuscode: 500"]


@pytest.mark.parametrize("status, reason, events, unsure", [
    ("CrashLoopBackOff", "Error (exit code 137)", [], True),
    ("OOMKilled", "Error (exit code 137)", PROBE, True),  # agents before 1.25.0 called every 137 that
    ("CrashLoopBackOff", "Error (exit code 137)", ["Memory cgroup out of memory: OOMKilled process 41"], False),
    ("OOMKilled", "OOMKilled (exit code 137)", [], False),
    ("CrashLoopBackOff", "Error (exit code 1)", PROBE, False),  # it wasn't killed
])
def test_a_killed_container_isnt_called_out_of_memory_without_a_sign_of_it(status, reason, events, unsure):
    prompt = build_user_prompt("web-1", "shop", status, last_reason=reason, recent_events=events)
    assert ("Killed: Kubernetes doesn't say that it ran out of memory." in prompt) is unsure


def test_a_startup_step_that_still_runs_is_explained():
    prompt = build_user_prompt("web-1", "shop", "InitNotFinished", container_name="wait-for-db")
    assert "Status: InitNotFinished (a step that has to end before the app starts (an init container) still runs" in prompt


@pytest.mark.parametrize("prompt", [SYSTEM_PROMPT, INVESTIGATION_PROMPT])
def test_both_instructions_tell_killed_from_out_of_memory(prompt):
    assert "'scale_memory' (OOMKilled: it ran out of memory; exit code 137 alone only says that it was killed)" in prompt


@pytest.mark.parametrize("prompt", [SYSTEM_PROMPT, INVESTIGATION_PROMPT])
def test_both_instructions_speak_of_jobs(prompt):
    assert "the pod or job described below" in prompt and "a job is not a pod" in prompt
    assert "'rerun_job'" in prompt and "'lower_requests'" in prompt


def test_a_question_from_a_jobs_incident_names_the_job():
    story = {
        "pod_name": "nightly-export", "namespace": NS, "issue_type": "CronJobFailed", "message": "It failed.", "cluster_name": "prod",
        "severity": "WARNING", "status": "RESOLVED", "resolved_at": "2027-01-01T10:00:00Z", "timeline": [], "fixes": [], "pod_report": None,
    }
    asked = question_about(story, "Why did it fail?")
    assert "Scheduled job (CronJob): nightly-export" in asked and "Pod:" not in asked


def test_the_history_of_a_job_is_looked_up_under_its_whole_name():
    asked_for = []

    class _Source:
        telemetry = {"issues": [_run_of_a_job()]}
        has_logs = has_usage = False

        def incidents(self, _namespace, workload):
            asked_for.append(workload)
            return []

        fixes = incidents

    asyncio.run(Lookups(_Source(), NS, "nightly-export").run("get_past_incidents", "{}"))
    assert asked_for == ["nightly-export"] * 2


# --- Which problems the model is asked about, and how long its answer counts -----------------------------------------


def _analyse(ws, issue):  # noqa: F811
    """One report of the cluster with this problem, and its analysis. Returns the stored issue."""
    db = SessionLocal()
    try:
        cluster = db.query(ClusterDB).filter(ClusterDB.id == ws.cluster).one()
        cluster.raw_telemetry_json = json.dumps({"issues": [issue]})
        db.commit()
        asyncio.run(process_analysis_job(
            {"cluster_id": ws.cluster, "cluster_name": "c", "org_id": cluster.org_id, "issues": [issue], "deployments": []}, db
        ))
        db.refresh(cluster)
        return json.loads(cluster.raw_telemetry_json)["issues"][0]
    finally:
        db.close()


@pytest.fixture
def model(monkeypatch):
    """A connected model that answers with the log line it was given."""
    asked = AsyncMock(side_effect=lambda **given: {"root_cause": f"AI: {given['log_tail']}", "confidence_score": 90, "ai_provider": "m"})
    for module in ("analysis_worker", "remediation_service"):
        monkeypatch.setattr(f"app.services.{module}.call_custom_ai_copilot", asked)
        monkeypatch.setattr(f"app.services.{module}.is_custom_ai_ready", lambda **_: True)
    monkeypatch.setattr(analysis_worker, "_DIAGNOSIS_CACHE", {})
    return asked


def test_each_run_of_a_scheduled_job_gets_its_own_diagnosis(ws, model):  # noqa: F811
    assert _analyse(ws, _run_of_a_job())["root_cause"] == "AI: Error: connect ETIMEDOUT 10.0.9.4:5439"
    _analyse(ws, _run_of_a_job())
    assert model.await_count == 1, "the same run was paid for twice"
    later = _analyse(ws, _run_of_a_job("nightly-export-2", log="no space left on device"))
    assert later["root_cause"] == "AI: no space left on device"


def _push(cluster, *issues):  # noqa: F811
    res = client.post("/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": cluster["token"]}, json={
        "cluster_id": cluster["id"], "cluster_name": "c", "problematic_pods_count": len(issues), "issues": list(issues)})
    assert res.status_code == 200, res.text


def _stored(cluster):  # noqa: F811
    with SessionLocal() as db:
        return json.loads(db.get(ClusterDB, cluster["id"]).raw_telemetry_json)["issues"][0]


def test_a_report_of_a_new_run_doesnt_show_the_cause_of_the_last_one(cluster):  # noqa: F811
    first, second = _run_of_a_job(), _run_of_a_job("nightly-export-2")
    analysis_worker.set_cached_diagnosis(
        cluster["id"], "nightly-export", "CronJobFailed", 0, {"root_cause": "AI: last night", "ai_provider": "m"}, NS, job_run(first))
    _push(cluster, first)
    assert _stored(cluster)["root_cause"] == "AI: last night"
    _push(cluster, second)
    assert _stored(cluster)["root_cause"].startswith("Scheduled job nightly-export failed.")


@pytest.mark.parametrize("run, shows", [("nightly-export-1", True), ("nightly-export-2", False)])
def test_the_cluster_page_shows_the_cause_of_the_same_run_only(cluster, run, shows):  # noqa: F811
    analysis_worker.set_cached_diagnosis(
        cluster["id"], "nightly-export", "CronJobFailed", 0,
        {"root_cause": "AI: last night", "suggested_action": "x", "ai_provider": "m"}, NS, job_run(_run_of_a_job()))
    _push(cluster, _run_of_a_job(run))
    with SessionLocal() as db:  # a report stored before it was diagnosed
        row = db.get(ClusterDB, cluster["id"])
        row.raw_telemetry_json = json.dumps({**json.loads(row.raw_telemetry_json), "issues": [_run_of_a_job(run)]})
        db.commit()
    response_cache.invalidate_cluster(cluster["id"], cluster["org"])
    shown = client.get(f"/api/v1/clusters/{cluster['id']}").json()["issues"][0]
    assert (shown["root_cause"] == "AI: last night") is shows


def test_the_model_gets_the_figures_of_the_report(ws, model):  # noqa: F811
    killed = {"pod_name": "web-7d9f8b6c5-abcde", "namespace": NS, "status": "OOMKilled", "restart_count": 3, "memory_limit_mb": 0}
    _analyse(ws, killed)
    client.post(f"/api/v1/clusters/{ws.cluster}/ai-scan?auto_heal=false")
    assert [call.kwargs["reported"]["memory_limit_mb"] for call in model.await_args_list] == [0, 0]


def test_a_job_that_is_still_tried_is_diagnosed_again_once_it_gave_up():
    assert job_run(_run_of_a_job(trying=True)) != job_run(_run_of_a_job()) != ""
    assert job_run({"pod_name": "web-1"}) == job_run({"job": None}) == job_run({"job": "x"}) == ""


def test_no_model_is_asked_about_a_full_volume_and_its_figure_stays_current(ws, model):  # noqa: F811
    assert "93% full" in _analyse(ws, VOLUME)["root_cause"]
    fuller = {**VOLUME, "message": "It is 98% full: 400 MiB of 20 GiB left."}
    assert "98% full" in _analyse(ws, fuller)["root_cause"]
    scan = client.post(f"/api/v1/clusters/{ws.cluster}/ai-scan?auto_heal=false")
    assert scan.status_code == 200 and "98% full" in scan.json()["diagnoses"][0]["root_cause"]
    assert model.await_count == 0


# --- The built-in copilot --------------------------------------------------------------------------------------------


def _built_in(*issues):
    ctx = fleet_context([cluster_context("prod", "Warning", issues, total_pods=3)])
    return asyncio.run(call_copilot_chat([{"role": "user", "content": "Are any pods failing?"}], fleet_context=ctx, config={"provider": "none"}))["content"]


def test_a_fix_the_chat_cant_send_is_sent_from_its_incident():
    said = _built_in(_run_of_a_job())
    assert "Send it from its incident, on the Incidents page." in said and "```" not in said


def test_a_fix_the_chat_can_send_comes_first():
    crash = {"pod_name": "web-7d9f8b6c5-abcde", "namespace": "shop", "status": "CrashLoopBackOff", "owner_kind": "Deployment", "owner_name": "web"}
    assert "```bash\nkubectl rollout restart deployment/web -n shop\n```" in _built_in(_run_of_a_job(), crash)


def test_while_zelqora_measures_there_is_no_fix_yet():
    requests = {"why": "measuring", "asked": {"cpu": 64}, "largest_node": {"cpu": 4}, "container": "app"}
    said = _built_in({"pod_name": "big-1", "namespace": "shop", "status": "Pending", "owner_kind": "Deployment", "owner_name": "big", "requests": requests})
    assert "**No fix yet (big-1):** ZELQORA is measuring" in said and "No safe automatic fix" not in said


def test_a_problem_without_any_fix_says_so():
    said = _built_in({"pod_name": "pay-1", "namespace": "shop", "status": "CreateContainerConfigError", "message": 'secret "db" not found'})
    assert "None of these has a safe automatic fix." in said
