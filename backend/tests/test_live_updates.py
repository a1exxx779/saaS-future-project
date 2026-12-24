"""Each agent push reaches open dashboards at once. The event carried a datetime, which JSON can't: the browser's live
connection broke on every push (and Redis was marked as failed), so dashboards only caught up on the 30 s refresh.

Also what an issue shows about the runbook proposed for it, which the API dropped."""

import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.api import telemetry_routes as tr
from app.core.cache import response_cache
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.services import analysis_worker as aw
from app.services import remediation_policy
from tests.test_v4_item19a_dry_run import _register_cluster, client
from tests.test_v4_item20b_runbook_triggers import (  # noqa: F401  (fixtures)
    OOM,
    _clean_runbooks,
    _push_issue,
    _runbook,
    _stored_issue,
    ai_on,
)


@pytest.fixture
def events():
    """The live events sent during the test."""
    queue = tr.broadcaster.subscribe()
    yield lambda kind: [e for e in iter(lambda: None if queue.empty() else queue.get_nowait(), None) if e.get("event") == kind]
    tr.broadcaster.unsubscribe(queue)


@pytest.fixture
def worker_on(monkeypatch):
    """As in production: the push leaves the analysis to the worker."""
    jobs = []

    async def _enqueue(job):
        jobs.append(job)

    monkeypatch.setattr(tr.analysis_worker, "is_running", lambda: True)
    monkeypatch.setattr(tr.analysis_worker, "enqueue", _enqueue)
    return jobs


def _detail(cluster):
    response_cache.clear()
    res = client.get(f"/api/v1/clusters/{cluster['id']}")
    assert res.status_code == 200, res.text
    return res.json()


def _listed(cluster):
    response_cache.clear()
    res = client.get("/api/v1/clusters?limit=500")
    assert res.status_code == 200, res.text
    return next(c for c in res.json() if c["cluster_id"] == cluster["id"])


def test_a_push_sends_dashboards_what_the_cluster_list_returns(events):
    cluster = _register_cluster(agent_version="1.11.0")
    events("")
    _push_issue(cluster)
    [event] = events("CLUSTER_TELEMETRY_UPDATED")
    sent = json.loads(json.dumps(event))
    assert (sent["cluster_id"], sent["org_id"]) == (cluster["id"], cluster["org"])
    assert "agent_token" not in sent["cluster_data"]
    assert sent["cluster_data"] == _listed(cluster)
    assert sent["cluster_data"]["top_issue"]["fix_plan"]
    # An open cluster loads the rest again when the event arrives.
    detail = _detail(cluster)
    assert detail["issues"][0]["fix_plan"] and detail["deployments"]


def test_stored_telemetry_the_api_cant_read_makes_the_browser_reload_instead(events):
    cluster = _register_cluster(agent_version="1.11.0")
    events("")
    res = client.post(
        "/api/v1/telemetry/push",
        json={"cluster_id": cluster["id"], "cluster_name": "rb", "issues": [{**OOM, "configmap_refs": "not a list"}]},
        headers={"X-Zelqora-Agent-Token": cluster["token"]},
    )
    assert res.status_code == 200, res.text
    [event] = events("CLUSTER_TELEMETRY_UPDATED")
    assert event["cluster_data"] is None and event["cluster_id"] == cluster["id"]


def test_an_event_that_cant_be_sent_breaks_neither_the_stream_nor_redis(monkeypatch):
    failed = []
    monkeypatch.setattr(tr, "redis_failed", lambda component, exc: failed.append(component))
    monkeypatch.setattr(tr, "redis_usable", lambda: True)
    broadcaster = tr.EventBroadcaster()
    broadcaster.redis_url = "redis://stand-in"
    broadcaster._redis_client = MagicMock(publish=AsyncMock())
    monkeypatch.setattr(tr, "broadcaster", broadcaster)

    async def _listen():
        response = await tr.stream_live_telemetry_events(max_events=2, user=SimpleNamespace(org_id="org-a"))
        stream = response.body_iterator
        first = await anext(stream)
        await broadcaster.broadcast({"event": "BAD", "org_id": "org-a", "at": datetime.now(timezone.utc)})
        await broadcaster.broadcast({"event": "GOOD", "org_id": "org-a"})
        return [first] + [line async for line in stream]

    lines = asyncio.run(asyncio.wait_for(_listen(), 5))
    assert [json.loads(line.removeprefix("data: "))["event"] for line in lines] == ["CONNECTED", "GOOD"]
    assert failed == [] and broadcaster._redis_client.publish.await_count == 1


def test_the_issue_shows_the_runbook_proposed_for_it(ai_on):  # noqa: F811
    cluster = _register_cluster(agent_version="1.11.0")
    runbook = _runbook(["oom_killed"])
    _push_issue(cluster)
    shown = _detail(cluster)["issues"][0]["runbook_proposal"]
    assert shown == _stored_issue(cluster)["runbook_proposal"]
    assert (shown["name"], shown["status"]) == (runbook["name"], "PENDING_APPROVAL") and shown["action_id"]


def test_what_the_worker_decided_stays_until_it_decides_again(ai_on, worker_on, events):  # noqa: F811
    """The worker runs after each push: without this, its result would vanish from the issue every 15 seconds."""
    cluster = _register_cluster(agent_version="1.11.0")
    runbook = _runbook(["oom_killed"])
    _push_issue(cluster)
    assert _detail(cluster)["issues"][0]["runbook_proposal"] is None  # not analyzed yet
    with SessionLocal() as db:
        asyncio.run(aw.process_analysis_job(worker_on[-1], db=db))
    proposal = _detail(cluster)["issues"][0]["runbook_proposal"]
    assert proposal["name"] == runbook["name"]

    events("")
    _push_issue(cluster)
    [event] = events("CLUSTER_TELEMETRY_UPDATED")
    assert event["cluster_data"]["top_issue"]["runbook_proposal"] == proposal
    assert _detail(cluster)["issues"][0]["runbook_proposal"] == proposal
    assert "runbook_proposal" not in worker_on[-1]["issues"][0]  # the worker decides from what the agent reported

    # Another error on the same pod: the proposal was for the old one.
    _push_issue(cluster, {**OOM, "status": "ImagePullBackOff", "last_reason": "ErrImagePull"})
    assert _detail(cluster)["issues"][0]["runbook_proposal"] is None


def test_the_worker_clears_a_proposal_that_no_longer_applies(ai_on, worker_on):  # noqa: F811
    cluster = _register_cluster(agent_version="1.11.0")
    runbook = _runbook(["oom_killed"])
    _push_issue(cluster)
    with SessionLocal() as db:
        asyncio.run(aw.process_analysis_job(worker_on[-1], db=db))
    assert client.delete(f"/api/v1/runbooks/{runbook['id']}").status_code in (200, 204)
    _push_issue(cluster)
    with SessionLocal() as db:
        asyncio.run(aw.process_analysis_job(worker_on[-1], db=db))
    assert _detail(cluster)["issues"][0]["runbook_proposal"] is None


@pytest.mark.parametrize("inline", [True, False])
def test_an_agent_cant_write_what_the_server_decides(monkeypatch, request, inline):
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda org_id: {"enabled": False})
    jobs = None if inline else request.getfixturevalue("worker_on")
    cluster = _register_cluster(agent_version="1.11.0")
    fake = {"name": "Approve me", "version": 1, "action_id": "a-1", "status": "PENDING_APPROVAL"}
    _push_issue(cluster, {**OOM, "runbook_proposal": fake, "auto_heal_throttled": True})
    assert "Approve me" not in json.dumps(_detail(cluster))
    if jobs is not None:
        assert "Approve me" not in json.dumps(jobs)
        assert not _detail(cluster)["issues"][0]["auto_heal_throttled"]


def test_the_cooldown_note_stays_between_pushes_too(worker_on):
    cluster = _register_cluster(agent_version="1.11.0")
    _push_issue(cluster)
    with SessionLocal() as db:
        row = db.query(ClusterDB).filter(ClusterDB.id == cluster["id"]).one()
        stored = json.loads(row.raw_telemetry_json)
        stored["issues"][0]["auto_heal_throttled"] = True  # as the worker stores it
        row.raw_telemetry_json = json.dumps(stored)
        db.commit()
    _push_issue(cluster)
    assert _detail(cluster)["issues"][0]["auto_heal_throttled"] is True
