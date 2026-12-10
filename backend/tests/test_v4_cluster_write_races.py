"""Audit v4 item 26, part F: stored cluster state is never replaced by something older.

- A kubeconfig collection that outlived its timeout finishes later; it no longer replaces a newer result, and later
  passes skip the cluster while it still runs instead of starting a second collection beside it.
- The direct collection lock is renewed during a pass; a worker that loses it starts no more clusters.
- GET /clusters shows an agent cluster as Offline but no longer stores that: a push arriving while the page loads
  could be replaced, and the poller saw no change, so the Offline alert never fired. The poller's own write is
  conditional on no push having arrived since it read the cluster.
"""

import asyncio
import shlex
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.cache import response_cache
from app.core.crypto import encrypt_secret
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.main import app
from app.models.schemas import ClusterOverview
from app.services import direct_collection as dc
from app.services.poller import ClusterPollerService
from app.services.scorecard_service import build_cluster_heartbeat_status
from tests.db_cleanup import purge_clusters

client = TestClient(app)
KUBECONFIG = "apiVersion: v1\nkind: Config\nclusters: []\n"


@pytest.fixture
def user():
    email = f"races-{uuid.uuid4().hex[:10]}@example.com"
    res = client.post("/api/v1/auth/register", json={"email": email, "password": "Sup3r-Secret-Passw0rd!"})
    assert res.status_code == 200, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    org_id = client.get("/api/v1/auth/me", headers=headers).json()["org_id"]
    return headers, org_id


def _overview(cid, name, status):
    return ClusterOverview(
        cluster_id=cid, name=name, provider="Kubernetes Cluster", overall_status=status, total_nodes=3, ready_nodes=3,
        total_pods=12, problematic_pods_count=0, nodes=[], issues=[], namespaces=[], last_checked_at="x",
    )


def _cluster(org_id, **fields) -> str:
    cid = f"cluster-race-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(ClusterDB(id=cid, name="Race", org_id=org_id, is_mock=False, overall_status="Healthy", **fields))
        db.commit()
    return cid


def _direct_cluster(org_id) -> str:
    return _cluster(org_id, provider="EKS", connection_mode="direct", kubeconfig_content=encrypt_secret(KUBECONFIG))


def _agent_cluster(org_id, pushed_seconds_ago) -> str:
    pushed = datetime.now(timezone.utc) - timedelta(seconds=pushed_seconds_ago)
    return _cluster(org_id, connection_mode="agent-push", kubeconfig_content="agent-push", last_telemetry_pushed_at=pushed)


def _stored(cid) -> ClusterDB:
    with SessionLocal() as db:
        c = db.query(ClusterDB).filter(ClusterDB.id == cid).first()
        db.expunge(c)
        return c


def _drop(*cids):
    with SessionLocal() as db:
        purge_clusters(db, *cids)


# --------------------------------------------------------------------------- a late collection


def test_a_late_collection_never_replaces_a_newer_one(user, monkeypatch):
    _, org_id = user
    cid = _direct_cluster(org_id)

    class SlowCollector:
        """Collects "Critical", but a newer collection stores "Healthy" while this one is still reading the cluster."""

        def __init__(self, kubeconfig_str=None, is_mock=False):
            pass

        def get_cluster_overview(self, cluster_id, name):
            with SessionLocal() as db:
                c = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
                dc.store_overview(c, _overview(cluster_id, name, "Healthy"), datetime.now(timezone.utc).isoformat())
                db.commit()
            return _overview(cluster_id, name, "Critical")

    monkeypatch.setattr(dc, "K8sClusterCollector", SlowCollector)
    try:
        assert dc.collect_and_store(cid) is None  # nothing stored, nothing published
        assert _stored(cid).overall_status == "Healthy"
    finally:
        _drop(cid)


def test_a_collection_is_stored_when_nothing_newer_arrived(user, monkeypatch):
    _, org_id = user
    cid = _direct_cluster(org_id)

    class Collector:
        def __init__(self, kubeconfig_str=None, is_mock=False):
            pass

        def get_cluster_overview(self, cluster_id, name):
            return _overview(cluster_id, name, "Critical")

    monkeypatch.setattr(dc, "K8sClusterCollector", Collector)
    try:
        first = dc.collect_and_store(cid)  # no earlier collection
        assert first and first["overall_status"] == "Critical"
        earlier = _stored(cid).last_telemetry_pushed_at
        second = dc.collect_and_store(cid)  # an earlier one, finished before this began
        assert second and second["overall_status"] == "Critical"
        assert _stored(cid).last_telemetry_pushed_at > earlier
    finally:
        _drop(cid)


def test_a_cluster_still_being_collected_is_skipped(monkeypatch):
    release = threading.Event()
    calls = []

    def fake_collect(cid):
        calls.append(cid)
        if cid == "slow":
            release.wait(5)
        return {"event": "CLUSTER_TELEMETRY_UPDATED", "cluster_id": cid}

    monkeypatch.setattr(dc, "_direct_cluster_ids", lambda: ["slow", "fast"])
    monkeypatch.setattr(dc, "collect_and_store", fake_collect)
    monkeypatch.setattr(dc, "collect_timeout_seconds", lambda: 0.2)

    async def publish(event):
        pass

    try:
        assert asyncio.run(dc.collect_direct_clusters(publish)) == {
            "collected": 1, "timed_out": 1, "failed": 0, "busy": 0, "skipped": 0,
        }
        # The slow collection still runs in its thread: the next pass doesn't start a second one beside it.
        assert asyncio.run(dc.collect_direct_clusters(publish)) == {
            "collected": 1, "timed_out": 0, "failed": 0, "busy": 1, "skipped": 0,
        }
        assert calls.count("slow") == 1
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while "slow" in dc._in_flight and time.monotonic() < deadline:
        time.sleep(0.02)
    # Once it ends, the cluster is collected again.
    assert asyncio.run(dc.collect_direct_clusters(publish))["collected"] == 2
    assert calls.count("slow") == 2


def test_a_failed_collection_clears_its_mark(monkeypatch):
    def broken(cid):
        raise RuntimeError("database gone")

    monkeypatch.setattr(dc, "collect_and_store", broken)
    with pytest.raises(RuntimeError):
        dc._collect_unless_busy("c-1")
    assert "c-1" not in dc._in_flight


def test_no_more_clusters_start_once_told_to_stop(monkeypatch):
    monkeypatch.setattr(dc, "_direct_cluster_ids", lambda: ["a", "b", "c"])
    monkeypatch.setattr(dc, "collect_and_store", lambda cid: {"cluster_id": cid})
    monkeypatch.setattr(dc, "collect_concurrency", lambda: 1)
    started = []

    async def publish(event):
        started.append(event["cluster_id"])

    counts = asyncio.run(dc.collect_direct_clusters(publish, should_continue=lambda: not started))
    assert counts["collected"] == 1 and counts["skipped"] == 2
    assert started == ["a"]


# --------------------------------------------------------------------------- the direct collection lock


class FakeLock:
    ttl_seconds = 60

    def __init__(self, renew_ok=True):
        self.renew_ok, self.renewals, self.released = renew_ok, 0, False

    def try_acquire(self):
        return True

    def renew(self):
        self.renewals += 1
        return self.renew_ok

    def release(self):
        self.released = True


def test_the_lock_is_renewed_during_a_long_pass(monkeypatch):
    poller = ClusterPollerService(poll_interval_seconds=60)
    poller.direct_lock, poller.direct_renew_seconds = FakeLock(), 0.05

    async def long_pass(publish, should_continue=None):
        await asyncio.sleep(0.4)
        return {"collected": 1, "timed_out": 0, "failed": 0}

    monkeypatch.setattr("app.services.poller.collect_direct_clusters", long_pass)
    assert asyncio.run(poller.collect_direct_clusters_job())["collected"] == 1
    renewals = poller.direct_lock.renewals
    assert renewals >= 3 and poller.direct_lock.released
    time.sleep(0.15)
    assert poller.direct_lock.renewals == renewals  # renewal stopped with the pass


def test_a_worker_that_loses_the_lock_starts_no_more_clusters(monkeypatch):
    poller = ClusterPollerService(poll_interval_seconds=60)
    poller.direct_lock, poller.direct_renew_seconds = FakeLock(renew_ok=False), 0.05
    seen = []

    async def watching_pass(publish, should_continue=None):
        for _ in range(40):
            seen.append(should_continue())
            if not seen[-1]:
                break
            await asyncio.sleep(0.02)
        return {"collected": 0, "timed_out": 0, "failed": 0}

    monkeypatch.setattr("app.services.poller.collect_direct_clusters", watching_pass)
    asyncio.run(poller.collect_direct_clusters_job())
    assert seen[0] is True and seen[-1] is False
    assert poller.direct_lock.renewals == 1  # no renewing after the lock is gone


# --------------------------------------------------------------------------- agent cluster status


def test_listing_clusters_shows_offline_without_storing_it(user):
    headers, org_id = user
    response_cache.clear()
    cid = _agent_cluster(org_id, pushed_seconds_ago=120)
    try:
        listed = client.get("/api/v1/clusters?limit=200", headers=headers)
        assert listed.status_code == 200, listed.text
        row = next(c for c in listed.json() if c["cluster_id"] == cid)
        assert row["overall_status"] == "Offline"
        assert _stored(cid).overall_status == "Healthy"  # the page load wrote nothing

        # So the poller still sees the change, stores it and sends the Offline alert.
        poller = ClusterPollerService(poll_interval_seconds=60)
        with SessionLocal() as db:
            cluster = db.query(ClusterDB).filter(ClusterDB.id == cid).first()
            asyncio.run(poller._evaluate_cluster_health(db, cluster))
            db.commit()
        assert _stored(cid).overall_status == "Offline"
        assert len(poller.pending_alerts) == 1
    finally:
        _drop(cid)


def test_the_poller_never_marks_offline_over_a_push_that_just_arrived(user):
    _, org_id = user
    cid = _agent_cluster(org_id, pushed_seconds_ago=120)
    poller = ClusterPollerService(poll_interval_seconds=60)
    try:
        with SessionLocal() as db:
            cluster = db.query(ClusterDB).filter(ClusterDB.id == cid).first()  # the poll reads the silent cluster
            with SessionLocal() as push:  # then a push arrives and commits
                pushed = push.query(ClusterDB).filter(ClusterDB.id == cid).first()
                pushed.last_telemetry_pushed_at = datetime.now(timezone.utc)
                pushed.overall_status = "Warning"
                push.commit()
            asyncio.run(poller._evaluate_cluster_health(db, cluster))
            db.commit()
        assert _stored(cid).overall_status == "Warning"  # the push's status, not Offline
        assert poller.pending_alerts == []
    finally:
        _drop(cid)


# --------------------------------------------------------------------------- install command


def test_the_onboarding_install_command_quotes_the_cluster_name():
    name = "eu,prod $(id) `whoami` it's"
    cmd = build_cluster_heartbeat_status(ClusterDB(id="c-1", name=name, is_mock=False))["install_command"]
    args = shlex.split(cmd)  # how a POSIX shell splits it
    assert args[args.index("--cluster") + 1] == name
    assert args[args.index("--cluster-id") + 1] == "c-1"
    assert "$(id)" not in cmd.replace(shlex.quote(name), "")
