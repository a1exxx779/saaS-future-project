"""Many clusters reporting at the same moment must not stop the server.

Database calls are synchronous. Made on the server's event loop, one that waits for a free connection stops every request,
and those that hold the connections can't go on to give them back. So reports, the analysis of them, alert webhooks and
the live stream's sign-in take no connection there, and a report keeps none while it goes on to other work."""

import asyncio
import threading
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.api import telemetry_routes as tr
from app.api.auth import require_stream_user
from app.core.background_loop import BackgroundLoop
from app.core.security import create_stream_token, get_password_hash
from app.db.database import SessionLocal, engine
from app.db.models import UserDB
from app.main import app
from app.services import analysis_worker as aw
from tests.test_v4_item19a_dry_run import _register_cluster, client
from tests.test_v4_item20b_runbook_triggers import _push_issue


@pytest.fixture
def running(monkeypatch):
    """The whole app with its worker, as a single process runs it, and where its connections were taken."""
    monkeypatch.delenv("ZELQORA_ROLE", raising=False)
    monkeypatch.setattr(aw.settings, "REDIS_URL", None)
    monkeypatch.setattr(aw.analysis_worker, "_queue", asyncio.Queue())  # an earlier test's belongs to its loop
    threads = []

    def taken(*_args):
        threads.append(threading.get_ident())

    with TestClient(app, headers=dict(client.headers)) as live:
        server = live.portal.call(threading.get_ident)
        event.listen(engine, "checkout", taken)
        try:
            yield live, server, threads
        finally:
            event.remove(engine, "checkout", taken)


def _wait_for(condition, seconds=10.0):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if condition():
            return True
        time.sleep(0.02)
    return False


def _issue(cluster):
    return {"cluster_id": cluster["id"], "cluster_name": "busy", "agent_version": "1.24.0", "problematic_pods_count": 1,
            "issues": [{"pod_name": "web-7c9d8f6b5-q2w4z", "namespace": "shop", "status": "CrashLoopBackOff",
                        "restart_count": 9, "message": "x"}]}


def test_a_report_and_its_analysis_take_no_connection_on_the_servers_loop(running, monkeypatch):
    live, server, threads = running
    cluster, done = _register_cluster(), []
    original = aw.process_analysis_job

    async def job_seen(job, db=None):
        result = await original(job, db)
        done.append((threading.get_ident(), result))
        return result

    monkeypatch.setattr(aw, "process_analysis_job", job_seen)
    threads.clear()
    res = live.post("/api/v1/telemetry/push", json=_issue(cluster), headers={"X-Zelqora-Agent-Token": cluster["token"]})
    assert res.status_code == 200, res.text
    assert _wait_for(lambda: done), "the analysis never ran"
    thread, result = done[0]
    assert result["diagnosed_count"] == 1 and "error" not in result
    assert thread != server
    assert threads and server not in threads


@pytest.mark.parametrize("provider, body, kind", [
    ("alertmanager", {"alerts": [{"status": "firing", "labels": {"alertname": "Down", "pod": "api-1"}}]}, "ALERTMANAGER_WEBHOOK_INGESTED"),
    ("pagerduty", {"event_action": "trigger", "dedup_key": "api-2", "payload": {"summary": "Down"}}, "PAGERDUTY_WEBHOOK_INGESTED"),
    ("opsgenie", {"action": "Create", "alert": {"alias": "api-3", "message": "Down"}}, "OPSGENIE_WEBHOOK_INGESTED"),
])
def test_alert_webhooks_take_none_there_and_still_reach_open_dashboards(running, provider, body, kind):
    live, server, threads = running
    cluster = _register_cluster()
    token = client.post("/api/v1/integrations/configs", json={"provider": provider, "name": provider}).json()["webhook_token"]
    queue = live.portal.call(tr.broadcaster.subscribe)
    threads.clear()
    try:
        res = live.post(f"/api/v1/integrations/{provider}/webhook", json={**body, "cluster_id": cluster["id"]},
                        headers={"X-Zelqora-Integration-Token": token})
        assert res.status_code == 200, res.text
        assert len(res.json()["created_incidents"]) == 1
        seen = []
        assert _wait_for(lambda: (not queue.empty() and seen.append(queue.get_nowait()["event"])) or kind in seen), seen
    finally:
        tr.broadcaster.unsubscribe(queue)
    assert threads and server not in threads


@pytest.mark.parametrize("path", ["slack/actions", "slack/commands"])
def test_slack_callbacks_take_none_there(running, path):
    live, server, threads = running
    token = client.post("/api/v1/integrations/configs", json={"provider": "slack", "name": "slack"}).json()["webhook_token"]
    threads.clear()
    res = live.post(f"/api/v1/integrations/{path}", json={"action_id": "act-missing", "decision": "approve"},
                    headers={"X-Zelqora-Integration-Token": token})
    assert res.status_code < 500
    assert threads and server not in threads


def test_the_live_streams_sign_in_takes_none_there(running, monkeypatch):
    live, server, threads = running
    monkeypatch.delitem(app.dependency_overrides, require_stream_user)
    user_id = f"u-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(UserDB(id=user_id, email=f"{user_id}@example.com", hashed_password=get_password_hash("Secret123!"),
                      org_id="org-default", role="admin", is_active=True))
        db.commit()
    threads.clear()
    opened = live.get("/api/v1/stream/events", params={"max_events": 1, "token": create_stream_token({"sub": user_id})}, headers={"Authorization": ""})
    assert opened.status_code == 200 and "CONNECTED" in opened.text
    assert threads and server not in threads


def test_a_report_holds_no_connection_while_it_goes_on(monkeypatch):
    held = []

    async def enqueue(_job):
        held.append(engine.pool.checkedout())

    cluster = _register_cluster()
    monkeypatch.setattr(tr.analysis_worker, "is_running", lambda: True)
    monkeypatch.setattr(tr.analysis_worker, "enqueue", enqueue)
    before = engine.pool.checkedout()
    _push_issue(cluster)
    assert held == [before]


# --- the loop of its own --------------------------------------------------------------------------------------------


def test_work_that_waits_there_doesnt_hold_up_the_caller():
    async def main():
        jobs = BackgroundLoop("test")
        jobs.start()

        async def slow():
            time.sleep(0.3)
            return "done"

        ticks, work = 0, asyncio.ensure_future(jobs.run(slow()))
        while not work.done():
            await asyncio.sleep(0.01)
            ticks += 1
        await jobs.stop()
        return ticks, work.result()

    ticks, result = asyncio.run(main())
    assert result == "done" and ticks >= 5


def test_an_error_reaches_the_caller_and_the_loop_goes_on():
    async def main():
        jobs = BackgroundLoop("test")
        jobs.start()

        async def fails():
            raise ValueError("no")

        async def works():
            return 1

        with pytest.raises(ValueError, match="no"):
            await jobs.run(fails())
        assert await jobs.run(works()) == 1
        await jobs.stop()
        with pytest.raises(RuntimeError, match="isn't running"):
            await jobs.run(works())
        jobs.start()  # as when a server is started again
        assert await jobs.run(works()) == 1
        await jobs.stop()

    asyncio.run(main())


@pytest.mark.parametrize("how", ["the wait is cancelled", "the loop is stopped"])
def test_unfinished_work_is_cancelled_and_cleans_up(how):
    async def main():
        jobs, began, cleaned = BackgroundLoop("test"), threading.Event(), threading.Event()
        jobs.start()

        async def work():
            began.set()
            try:
                await asyncio.sleep(60)
            finally:
                cleaned.set()

        wait = asyncio.ensure_future(jobs.run(work()))
        assert await asyncio.to_thread(began.wait, 5)
        if how == "the wait is cancelled":
            wait.cancel()
            assert await asyncio.to_thread(cleaned.wait, 5)
        await jobs.stop()
        assert cleaned.is_set()
        with pytest.raises(asyncio.CancelledError):
            await wait

    asyncio.run(main())


def test_an_event_sent_from_there_is_delivered_on_the_servers_loop():
    async def main():
        live, jobs = tr.EventBroadcaster(redis_url=""), BackgroundLoop("test")
        live.redis_url = None
        await live.start()
        jobs.start()
        delivered, original = [], live._fanout_local

        async def fanout(data):
            delivered.append(threading.get_ident())
            await original(data)

        live._fanout_local = fanout
        queue = live.subscribe()

        async def send():
            return live.publish_nowait({"event": "X"})

        assert await jobs.run(send()) is True
        assert (await asyncio.wait_for(queue.get(), 5)) == {"event": "X"}
        assert delivered == [threading.get_ident()]
        await jobs.stop()
        await live.close()

    asyncio.run(main())
