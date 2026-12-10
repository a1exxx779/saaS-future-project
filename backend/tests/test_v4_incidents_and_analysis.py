"""Issue #75, item 26 part D: incidents per namespace, a bounded and fresh analysis queue, a repeat guard that
counts per workload, and agent results matched only to the fix they report on."""

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, RemediationActionDB
from app.main import app
from app.services import analysis_worker as worker_module
from app.services.ai_gateway import _AI_CONFIG
from app.services.analysis_worker import (
    ANALYSIS_QUEUE_KEY,
    AnalysisWorker,
    analysis_job_max_age_seconds,
    analysis_queue_max,
    get_cached_diagnosis,
    process_analysis_job,
    set_cached_diagnosis,
)
from app.services.poller import ClusterPollerService
from app.services.remediation_policy import is_action_throttled
from app.services.webhook_integration_service import sync_external_alert_incident
from tests.db_cleanup import purge_clusters

client = TestClient(app)


@pytest.fixture
def ai_on():
    saved = {k: _AI_CONFIG.get(k) for k in ("enabled", "auto_heal")}
    _AI_CONFIG["enabled"] = True
    _AI_CONFIG["auto_heal"] = True
    yield
    _AI_CONFIG.update(saved)


@pytest.fixture
def cluster():
    reg = client.post("/api/v1/clusters", json={"name": f"partd-{uuid.uuid4().hex[:6]}", "is_mock": True})
    assert reg.status_code == 200, reg.text
    data = reg.json()
    with SessionLocal() as db:
        org = db.query(ClusterDB).filter(ClusterDB.id == data["cluster_id"]).first().org_id
    yield {"id": data["cluster_id"], "token": data["agent_token"], "org": org}
    with SessionLocal() as db:
        purge_clusters(db, data["cluster_id"])


def _issue(ns, pod="redis-0", status="CrashLoopBackOff"):
    return {"pod_name": pod, "namespace": ns, "status": status, "message": "boom", "restart_count": 4}


def _push(cluster, issues) -> list:
    """One agent push. Returns the alerts it scheduled."""
    payload = {"cluster_id": cluster["id"], "cluster_name": "partd", "problematic_pods_count": len(issues), "issues": issues}
    alerts = []
    with patch("app.api.telemetry_routes.schedule_alerts", side_effect=alerts.extend):
        res = client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": cluster["token"]})
    assert res.status_code == 200, res.text
    return alerts


def _incidents(cluster) -> dict:
    with SessionLocal() as db:
        rows = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster["id"]).all()
        return {(i.namespace, i.pod_name): i.status for i in rows}


def _set_stored_issues(cluster, issues):
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.id == cluster["id"]).first().raw_telemetry_json = json.dumps(
            {"nodes": [], "namespaces": [], "issues": issues}
        )
        db.commit()


def _action(cluster, status, pod="redis-0", ns="team-a", action="restart", queued_ago=timedelta(minutes=1)) -> str:
    act_id = f"act-partd-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(
            RemediationActionDB(
                id=act_id,
                cluster_id=cluster["id"],
                org_id=cluster["org"],
                action_type=action,
                pod_name=pod,
                namespace=ns,
                status=status,
                queued_at=(datetime.now(timezone.utc) - queued_ago).strftime("%Y-%m-%d %H:%M:%S UTC"),
                dispatched_at=datetime.now(timezone.utc) if status == "DISPATCHED" else None,
            )
        )
        db.commit()
    return act_id


def _status(act_id) -> str:
    with SessionLocal() as db:
        return db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).first().status


def _fixes(cluster) -> list:
    with SessionLocal() as db:
        rows = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster["id"]).all()
        return [(a.namespace, a.pod_name, a.status) for a in rows]


# --- Incidents per namespace -------------------------------------------------------------------------------------


def test_the_same_pod_name_in_two_namespaces_gets_two_incidents_and_two_alerts(cluster):
    alerts = _push(cluster, [_issue("team-a"), _issue("team-b")])
    assert _incidents(cluster) == {("team-a", "redis-0"): "ACTIVE", ("team-b", "redis-0"): "ACTIVE"}
    assert sorted(a.summary for a in alerts) == [
        "Pod redis-0 in team-a is in state CrashLoopBackOff",
        "Pod redis-0 in team-b is in state CrashLoopBackOff",
    ]


def test_one_namespace_recovering_resolves_only_its_incident(cluster):
    _push(cluster, [_issue("team-a"), _issue("team-b")])
    _push(cluster, [_issue("team-b")])
    assert _incidents(cluster) == {("team-a", "redis-0"): "RESOLVED", ("team-b", "redis-0"): "ACTIVE"}


def test_a_second_namespace_failing_later_gets_its_own_alert(cluster):
    _push(cluster, [_issue("team-a")])
    alerts = _push(cluster, [_issue("team-a"), _issue("team-b")])
    assert [a.summary for a in alerts] == ["Pod redis-0 in team-b is in state CrashLoopBackOff"]


def test_an_issue_without_a_namespace_matches_an_incident_in_default(cluster):
    _push(cluster, [{"pod_name": "redis-0", "status": "CrashLoopBackOff", "message": "boom"}])
    alerts = _push(cluster, [_issue("default")])
    assert _incidents(cluster) == {("default", "redis-0"): "ACTIVE"}
    assert alerts == []


def test_the_poller_keeps_incidents_per_namespace(cluster):
    _set_stored_issues(cluster, [_issue("team-a"), _issue("team-b")])
    poller = ClusterPollerService(poll_interval_seconds=30)
    with patch("app.services.poller.schedule_alerts"):
        asyncio.run(poller.poll_all_clusters())
        assert _incidents(cluster) == {("team-a", "redis-0"): "ACTIVE", ("team-b", "redis-0"): "ACTIVE"}
        _set_stored_issues(cluster, [_issue("team-b")])
        asyncio.run(poller.poll_all_clusters())
    assert _incidents(cluster) == {("team-a", "redis-0"): "RESOLVED", ("team-b", "redis-0"): "ACTIVE"}


def test_an_external_alert_resolves_only_its_namespace(cluster):
    _push(cluster, [_issue("team-a"), _issue("team-b")])
    with SessionLocal() as db:
        sync_external_alert_incident(
            db,
            user=SimpleNamespace(org_id=cluster["org"]),
            source_name="Alertmanager",
            cluster_id=cluster["id"],
            pod_name="redis-0",
            namespace="team-a",
            issue_type="CrashLoopBackOff",
            severity="CRITICAL",
            summary="recovered",
            action="resolved",
            now_iso=datetime.now(timezone.utc).isoformat(),
        )
        db.commit()
    assert _incidents(cluster) == {("team-a", "redis-0"): "RESOLVED", ("team-b", "redis-0"): "ACTIVE"}


def test_an_incident_shows_only_its_namespaces_events_and_fixes(cluster):
    _push(cluster, [_issue("team-a"), _issue("team-b")])
    mine = _action(cluster, "PENDING_APPROVAL", ns="team-a")
    theirs = _action(cluster, "PENDING_APPROVAL", ns="team-b")
    with SessionLocal() as db:
        inc_id = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster["id"], IncidentDB.namespace == "team-a").first().id
    detail = client.get(f"/api/v1/incidents/{inc_id}")
    assert detail.status_code == 200, detail.text
    body = json.dumps(detail.json())
    assert mine in body and theirs not in body
    assert all(e.get("namespace") in (None, "team-a") for e in detail.json().get("timeline", []))


def test_a_diagnosis_is_cached_per_namespace():
    cid = f"c-partd-{uuid.uuid4().hex[:6]}"
    set_cached_diagnosis(cid, "redis-0", "CrashLoopBackOff", 4, {"root_cause": "team-a's config"}, "team-a")
    assert get_cached_diagnosis(cid, "redis-0", "CrashLoopBackOff", 4, "team-a") == {"root_cause": "team-a's config"}
    assert get_cached_diagnosis(cid, "redis-0", "CrashLoopBackOff", 4, "team-b") is None


# --- The analysis queue ------------------------------------------------------------------------------------------


def _job(cluster, issues, pushed_at=None) -> dict:
    job = {"cluster_id": cluster["id"], "cluster_name": "partd", "org_id": cluster["org"], "issues": issues, "deployments": []}
    if pushed_at is not None:
        job["pushed_at"] = pushed_at.isoformat()
    return job


def test_a_job_older_than_the_limit_is_dropped_unread(cluster, ai_on):
    _set_stored_issues(cluster, [_issue("team-a")])
    with patch.object(worker_module.metrics_registry, "inc_error") as inc_error:
        result = asyncio.run(
            process_analysis_job(_job(cluster, [_issue("team-a")], datetime.now(timezone.utc) - timedelta(minutes=6)))
        )
    assert result["skipped"] == "stale" and result["diagnosed_count"] == 0
    inc_error.assert_called_once_with("analysis_stale_job")
    assert _incidents(cluster) == {} and _fixes(cluster) == []


def test_a_recent_job_queues_fixes_only_for_pods_still_failing(cluster, ai_on):
    # The latest push still reports team-a's pod; team-b's recovered after this job was queued.
    _set_stored_issues(cluster, [_issue("team-a")])
    result = asyncio.run(
        process_analysis_job(
            _job(cluster, [_issue("team-a"), _issue("team-b")], datetime.now(timezone.utc) - timedelta(seconds=30))
        )
    )
    assert result["diagnosed_count"] == 1
    assert _fixes(cluster) == [("team-a", "redis-0", "PENDING_APPROVAL")]
    assert _incidents(cluster) == {("team-a", "redis-0"): "ACTIVE"}


def test_a_job_queued_by_an_older_api_without_a_time_is_still_processed(cluster, ai_on):
    _set_stored_issues(cluster, [_issue("team-a")])
    result = asyncio.run(process_analysis_job(_job(cluster, [_issue("team-a")])))
    assert result["diagnosed_count"] == 1
    assert _fixes(cluster) == [("team-a", "redis-0", "PENDING_APPROVAL")]


def test_the_local_queue_keeps_the_newest_jobs(monkeypatch):
    monkeypatch.setenv("ANALYSIS_QUEUE_MAX", "3")
    monkeypatch.setattr(worker_module.settings, "REDIS_URL", None)
    worker = AnalysisWorker()

    async def _fill():
        for n in range(5):
            assert await worker.enqueue({"n": n}) == "asyncio"

    with patch.object(worker_module.metrics_registry, "inc_error") as inc_error:
        asyncio.run(_fill())
    kept = [worker._queue.get_nowait()["n"] for _ in range(worker._queue.qsize())]
    assert kept == [2, 3, 4]
    assert inc_error.call_count == 2 and inc_error.call_args.args == ("analysis_queue_full",)


def test_the_redis_queue_is_trimmed_to_the_newest_jobs(monkeypatch):
    monkeypatch.setenv("ANALYSIS_QUEUE_MAX", "3")
    monkeypatch.setattr(worker_module.settings, "REDIS_URL", "redis://queue.invalid:6379/0")
    worker = AnalysisWorker()
    worker._redis = AsyncMock()
    worker._redis.lpush.return_value = 5
    job = {"cluster_id": "c1"}
    assert asyncio.run(worker.enqueue(job)) == "redis"
    pushed = json.loads(worker._redis.lpush.call_args.args[1])
    assert pushed["pushed_at"]  # stamped, so the worker can tell its age
    worker._redis.ltrim.assert_awaited_once_with(ANALYSIS_QUEUE_KEY, 0, 2)


def test_the_queue_settings_fall_back_to_their_defaults(monkeypatch):
    monkeypatch.setenv("ANALYSIS_QUEUE_MAX", "lots")
    monkeypatch.setenv("ANALYSIS_JOB_MAX_AGE_SECONDS", "0")
    assert analysis_queue_max() == 1000
    assert analysis_job_max_age_seconds() == 300
    monkeypatch.setenv("ANALYSIS_JOB_MAX_AGE_SECONDS", "900")
    assert analysis_job_max_age_seconds() == 900


def test_a_push_stamps_its_analysis_job_with_the_push_time(cluster):
    jobs = []
    before = datetime.now(timezone.utc)
    worker = "app.api.telemetry_routes.analysis_worker"
    with patch(f"{worker}.is_running", return_value=True), patch(f"{worker}.enqueue", new=AsyncMock(side_effect=jobs.append)):
        _push(cluster, [_issue("team-a")])
    assert len(jobs) == 1
    pushed_at = datetime.fromisoformat(jobs[0]["pushed_at"])
    assert before <= pushed_at <= datetime.now(timezone.utc)
    assert [i["namespace"] for i in jobs[0]["issues"]] == ["team-a"]


# --- The 10-minute repeat guard ----------------------------------------------------------------------------------


def test_the_repeat_guard_counts_fixes_on_the_workload_not_the_pod_name(cluster):
    # Each restart replaced the pod: the attempts were on pods with different names.
    _action(cluster, "COMPLETED", pod="web-7d9f8b6c5d-aaaaa", ns="shop")
    _action(cluster, "COMPLETED", pod="web-7d9f8b6c5d-bbbbb", ns="shop")
    with SessionLocal() as db:
        throttled, reason = is_action_throttled(db, cluster["id"], "web-7d9f8b6c5d-ccccc", "shop", action="restart")
        other_ns, _ = is_action_throttled(db, cluster["id"], "web-7d9f8b6c5d-ccccc", "other", action="restart")
        other_app, _ = is_action_throttled(db, cluster["id"], "api-5f6c7d8e9a-ccccc", "shop", action="restart")
    assert throttled is True and "2 attempts in 10m" in reason
    assert other_ns is False and other_app is False


def test_the_repeat_guard_counts_per_pod_fixes_per_pod(cluster):
    _action(cluster, "COMPLETED", pod="web-7d9f8b6c5d-aaaaa", ns="shop", action="delete")
    _action(cluster, "COMPLETED", pod="web-7d9f8b6c5d-bbbbb", ns="shop", action="delete")
    with SessionLocal() as db:
        third_pod, _ = is_action_throttled(db, cluster["id"], "web-7d9f8b6c5d-ccccc", "shop", action="delete")
        restart, _ = is_action_throttled(db, cluster["id"], "web-7d9f8b6c5d-ccccc", "shop", action="restart")
    assert third_pod is False and restart is False


def test_the_repeat_guard_stops_a_third_automatic_restart_of_a_workload(cluster, ai_on):
    _action(cluster, "COMPLETED", pod="redis-7d9f8b6c5d-aaaaa", ns="team-a")
    _action(cluster, "COMPLETED", pod="redis-7d9f8b6c5d-bbbbb", ns="team-a")
    _set_stored_issues(cluster, [_issue("team-a", pod="redis-7d9f8b6c5d-ccccc")])
    result = asyncio.run(process_analysis_job(_job(cluster, [_issue("team-a", pod="redis-7d9f8b6c5d-ccccc")])))
    assert result["queued_actions"] == []
    assert ("team-a", "redis-7d9f8b6c5d-ccccc", "PENDING_APPROVAL") not in _fixes(cluster)


# --- Matching an agent's result to its fix -----------------------------------------------------------------------


def _ack(cluster, **fields):
    payload = {"cluster_id": cluster["id"], "pod_name": "redis-0", "namespace": "team-a", "status": "COMPLETED", "verified": True}
    payload.update(fields)
    res = client.post("/api/v1/telemetry/remediation-ack", json=payload, headers={"X-Zelqora-Agent-Token": cluster["token"]})
    assert res.status_code == 200, res.text


def test_a_result_without_an_action_id_matches_the_dispatched_fix_in_its_namespace(cluster):
    act_id = _action(cluster, "DISPATCHED")
    _ack(cluster, action_type="restart")
    assert _status(act_id) == "COMPLETED"


def test_a_result_without_an_action_id_leaves_another_namespaces_fix_alone(cluster):
    act_id = _action(cluster, "DISPATCHED", ns="team-b")
    _ack(cluster, action_type="restart")
    assert _status(act_id) == "DISPATCHED"


def test_a_result_without_an_action_id_never_matches_a_fix_that_wasnt_dispatched(cluster):
    act_id = _action(cluster, "PENDING")
    _ack(cluster, action_type="restart")
    assert _status(act_id) == "PENDING"


def test_a_result_for_another_action_leaves_the_dispatched_fix_alone(cluster):
    act_id = _action(cluster, "DISPATCHED", action="rollback")
    _ack(cluster, action_type="restart")
    assert _status(act_id) == "DISPATCHED"


def test_a_result_with_an_unknown_action_id_matches_nothing(cluster):
    act_id = _action(cluster, "DISPATCHED")
    _ack(cluster, action_id="act-does-not-exist", action_type="restart")
    assert _status(act_id) == "DISPATCHED"


def test_the_incidents_of_another_namespace_are_not_resolved_by_a_result(cluster):
    _push(cluster, [_issue("team-a"), _issue("team-b")])
    act_id = _action(cluster, "DISPATCHED")
    _ack(cluster, action_id=act_id, action_type="restart")
    assert _status(act_id) == "COMPLETED"
    assert _incidents(cluster) == {("team-a", "redis-0"): "RESOLVED", ("team-b", "redis-0"): "ACTIVE"}
