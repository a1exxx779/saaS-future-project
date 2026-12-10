"""Audit v4 item 10, part A: clusters connected with a kubeconfig are collected by the worker, not by requests.

- GET /clusters and GET /clusters/{id} only read what is stored; they never call a cluster.
- The worker collects every direct cluster on its own interval, a few at a time, each within a timeout, stores the
  result and publishes it.
- The agent token is never stored with a cluster's telemetry (and migration 017 removes tokens stored earlier).
"""

import asyncio
import json
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.api import cluster_routes
from app.core.cache import response_cache
from app.core.crypto import encrypt_secret
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.main import app
from app.models.schemas import ClusterOverview, PodIssue
from app.services import direct_collection as dc
from app.services.poller import ClusterPollerService
from tests.db_cleanup import purge_clusters

BACKEND = Path(__file__).resolve().parents[1]
client = TestClient(app)
KUBECONFIG = "apiVersion: v1\nkind: Config\nclusters: []\n"


class NoNetworkCollector:
    """Stands in for K8sClusterCollector: fails the test if a real (direct) cluster would be called."""

    def __init__(self, kubeconfig_str=None, is_mock=False):
        if not is_mock and kubeconfig_str != "agent-push":
            raise AssertionError("a request called a kubeconfig cluster")
        self.kubeconfig_str, self.is_mock = kubeconfig_str, is_mock

    def get_cluster_overview(self, cluster_id, name):
        return ClusterOverview(
            cluster_id=cluster_id, name=name, provider="Outbound Agent", overall_status="Healthy", total_nodes=0,
            ready_nodes=0, total_pods=0, problematic_pods_count=0, nodes=[], issues=[], namespaces=[], last_checked_at="now",
        )


def _overview(cid, name, status="Warning", issues=1):
    return ClusterOverview(
        cluster_id=cid, name=name, provider="Kubernetes Cluster", overall_status=status, total_nodes=3, ready_nodes=3,
        total_pods=12, problematic_pods_count=issues, nodes=[], namespaces=[], last_checked_at="x",
        issues=[PodIssue(pod_name="api-0", namespace="prod", status="CrashLoopBackOff", restart_count=4)][:issues],
    )


@pytest.fixture
def user():
    email = f"direct-{uuid.uuid4().hex[:10]}@example.com"
    res = client.post("/api/v1/auth/register", json={"email": email, "password": "Sup3r-Secret-Passw0rd!"})
    assert res.status_code == 200, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    org_id = client.get("/api/v1/auth/me", headers=headers).json()["org_id"]
    return headers, org_id


def _direct_cluster(org_id, **extra) -> str:
    cid = f"cluster-direct-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(ClusterDB(
            id=cid, name="Direct", org_id=org_id, provider="EKS", connection_mode="direct", is_mock=False,
            kubeconfig_content=encrypt_secret(KUBECONFIG), overall_status="Healthy", **extra,
        ))
        db.commit()
    return cid


def _drop(*cids):
    with SessionLocal() as db:
        purge_clusters(db, *cids)


# --------------------------------------------------------------------------- requests read stored data only


def test_requests_never_call_a_kubeconfig_cluster(user, monkeypatch):
    headers, org_id = user
    monkeypatch.setattr(cluster_routes, "K8sClusterCollector", NoNetworkCollector)
    response_cache.clear()
    cid = _direct_cluster(org_id)
    try:
        listed = client.get("/api/v1/clusters", headers=headers)
        assert listed.status_code == 200, listed.text
        row = next(c for c in listed.json() if c["cluster_id"] == cid)
        assert row["last_checked_at"] == dc.AWAITING_COLLECTION
        detail = client.get(f"/api/v1/clusters/{cid}", headers=headers)
        assert detail.status_code == 200 and detail.json()["last_checked_at"] == dc.AWAITING_COLLECTION
    finally:
        _drop(cid)


def test_requests_serve_what_the_worker_stored(user, monkeypatch):
    headers, org_id = user
    monkeypatch.setattr(cluster_routes, "K8sClusterCollector", NoNetworkCollector)
    response_cache.clear()
    cid = _direct_cluster(org_id, raw_telemetry_json=dc.telemetry_json(_overview("x", "Direct")))
    try:
        detail = client.get(f"/api/v1/clusters/{cid}", headers=headers).json()
        assert [i["pod_name"] for i in detail["issues"]] == ["api-0"]
    finally:
        _drop(cid)


def test_unreadable_stored_telemetry_waits_for_the_next_collection(user, monkeypatch):
    headers, org_id = user
    monkeypatch.setattr(cluster_routes, "K8sClusterCollector", NoNetworkCollector)
    response_cache.clear()
    cid = _direct_cluster(org_id, raw_telemetry_json="{not json")
    try:
        detail = client.get(f"/api/v1/clusters/{cid}", headers=headers)
        assert detail.status_code == 200 and detail.json()["last_checked_at"] == dc.AWAITING_COLLECTION
    finally:
        _drop(cid)


# --------------------------------------------------------------------------- the worker's collection


class FakeCollector:
    def __init__(self, kubeconfig_str=None, is_mock=False):
        assert kubeconfig_str == KUBECONFIG and is_mock is False  # decrypted kubeconfig, a real collection
        FakeCollector.created += 1

    def get_cluster_overview(self, cluster_id, name):
        return _overview(cluster_id, name, status="Critical", issues=1)


def test_collect_and_store_saves_the_overview_and_returns_the_event(user, monkeypatch):
    _, org_id = user
    FakeCollector.created = 0
    monkeypatch.setattr(dc, "K8sClusterCollector", FakeCollector)
    cid = _direct_cluster(org_id)
    response_cache.set(f"cluster_detail_{org_id}_{cid}", {"stale": True})
    try:
        event = dc.collect_and_store(cid)
        assert event["event"] == "CLUSTER_TELEMETRY_UPDATED" and event["org_id"] == org_id
        assert event["cluster_data"]["overall_status"] == "Critical"
        assert "agent_token" not in event["cluster_data"]
        assert response_cache.get(f"cluster_detail_{org_id}_{cid}") is None
        with SessionLocal() as db:
            c = db.query(ClusterDB).filter(ClusterDB.id == cid).first()
            stored = json.loads(c.raw_telemetry_json)
            assert stored["issues"][0]["pod_name"] == "api-0" and "agent_token" not in stored
            assert (c.overall_status, c.total_nodes, c.problematic_pods_count) == ("Critical", 3, 1)
            assert c.last_telemetry_pushed_at is not None
    finally:
        _drop(cid)


def test_only_kubeconfig_clusters_are_collected(user, monkeypatch):
    _, org_id = user
    FakeCollector.created = 0
    monkeypatch.setattr(dc, "K8sClusterCollector", FakeCollector)
    agent, demo = f"cluster-agent-{uuid.uuid4().hex[:6]}", f"cluster-demo-{uuid.uuid4().hex[:6]}"
    direct = _direct_cluster(org_id)
    with SessionLocal() as db:
        db.add(ClusterDB(id=agent, name="A", org_id=org_id, connection_mode="agent-push", is_mock=False, kubeconfig_content=None))
        db.add(ClusterDB(id=demo, name="D", org_id=org_id, connection_mode="mock", is_mock=True))
        db.commit()
    try:
        ids = dc._direct_cluster_ids()
        assert direct in ids and agent not in ids and demo not in ids
        assert dc.collect_and_store(agent) is None and dc.collect_and_store(demo) is None
        assert dc.collect_and_store("no-such-cluster") is None
        assert FakeCollector.created == 0
    finally:
        _drop(direct, agent, demo)


def test_collection_runs_concurrently_with_a_timeout_and_publishes_results(monkeypatch):
    def fake_collect(cid):
        if cid == "slow":
            time.sleep(1.0)
        if cid == "broken":
            raise RuntimeError("database gone")
        return {"event": "CLUSTER_TELEMETRY_UPDATED", "cluster_id": cid}

    monkeypatch.setattr(dc, "_direct_cluster_ids", lambda: ["a", "slow", "b", "broken"])
    monkeypatch.setattr(dc, "collect_and_store", fake_collect)
    monkeypatch.setattr(dc, "collect_timeout_seconds", lambda: 0.3)
    published = []

    async def publish(event):
        published.append(event["cluster_id"])

    started = time.monotonic()
    counts = asyncio.run(dc.collect_direct_clusters(publish))
    assert time.monotonic() - started < 0.9  # the slow cluster didn't hold up the run
    assert counts == {"collected": 2, "timed_out": 1, "failed": 1, "busy": 0, "skipped": 0}
    assert sorted(published) == ["a", "b"]


@pytest.mark.parametrize(
    "env, interval",
    [({}, 30), ({"DIRECT_COLLECT_INTERVAL_SECONDS": "45"}, 45), ({"DIRECT_COLLECT_INTERVAL_SECONDS": "2"}, 10),
     ({"DIRECT_COLLECT_INTERVAL_SECONDS": "soon"}, 30)],
)
def test_collection_interval_setting(monkeypatch, env, interval):
    monkeypatch.delenv("DIRECT_COLLECT_INTERVAL_SECONDS", raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert dc.collect_interval_seconds() == interval


def test_the_poller_schedules_collection_and_never_collects_inline(user, monkeypatch):
    _, org_id = user
    poller = ClusterPollerService(poll_interval_seconds=60)

    class Explodes:
        def __init__(self, *a, **k):
            raise AssertionError("the poll called a kubeconfig cluster")

    monkeypatch.setattr("app.services.poller.K8sClusterCollector", Explodes)
    cid = _direct_cluster(org_id)
    try:
        with SessionLocal() as db:
            cluster = db.query(ClusterDB).filter(ClusterDB.id == cid).first()
            asyncio.run(poller._evaluate_cluster_health(db, cluster))  # nothing stored yet: skipped, no call
        ran = []

        async def fake_collect(publish, should_continue=None):
            ran.append(publish)
            assert should_continue() is True  # the job holds the lock: keep going
            return {"collected": 1, "timed_out": 0, "failed": 0}

        monkeypatch.setattr("app.services.poller.collect_direct_clusters", fake_collect)
        assert asyncio.run(poller.collect_direct_clusters_job())["collected"] == 1
        assert len(ran) == 1
    finally:
        _drop(cid)

    async def scheduled():
        poller.start()
        try:
            job = poller.scheduler.get_job("direct_cluster_collection")
            return job.trigger.interval.total_seconds(), job.max_instances
        finally:
            poller.stop()

    assert asyncio.run(scheduled()) == (30, 1)


# --------------------------------------------------------------------------- the agent token is never stored


def test_registering_a_cluster_never_stores_its_agent_token(user):
    headers, _ = user
    res = client.post(
        "/api/v1/clusters", headers=headers,
        json={"name": "Demo", "connection_mode": "mock", "kubeconfig_content": "", "is_mock": True},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["agent_token"]  # shown once, in the response
    try:
        with SessionLocal() as db:
            raw = db.query(ClusterDB).filter(ClusterDB.id == body["cluster_id"]).first().raw_telemetry_json
        assert raw and "agent_token" not in json.loads(raw) and body["agent_token"] not in raw
    finally:
        _drop(body["cluster_id"])


def test_migration_017_removes_stored_agent_tokens(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    db_url = f"sqlite:///{(tmp_path / 'scrub.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(cfg, "016_alert_destinations")
    eng = create_engine(db_url)
    try:
        with eng.begin() as conn:
            conn.execute(text("INSERT INTO organizations (id, name, created_at) VALUES ('org-x', 'X', '2026-01-01')"))
            conn.execute(
                text("INSERT INTO clusters (id, name, org_id, raw_telemetry_json) VALUES (:a, 'a', 'org-x', :ra), (:b, 'b', 'org-x', :rb), (:c, 'c', 'org-x', :rc)"),
                {"a": "c1", "ra": json.dumps({"name": "a", "agent_token": "zq_live_secret"}),
                 "b": "c2", "rb": json.dumps({"name": "b"}), "c": "c3", "rc": '{"agent_token": broken'},
            )
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            rows = dict(conn.execute(text("SELECT id, raw_telemetry_json FROM clusters")).fetchall())
        assert json.loads(rows["c1"]) == {"name": "a"}
        assert json.loads(rows["c2"]) == {"name": "b"}
        assert rows["c3"] == '{"agent_token": broken'  # unreadable documents are left alone
    finally:
        eng.dispose()
