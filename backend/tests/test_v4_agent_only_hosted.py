"""Issue #75, item 27: on the hosted service the agent is the only way to connect a real cluster.

Connecting with a kubeconfig makes the service store the cluster's credentials and call its API server. It is on in
development and off elsewhere unless KUBECONFIG_CLUSTERS_ENABLED turns it on. While it is off:
- registration, the connection test and server-side discovery refuse kubeconfigs (403);
- the worker never calls an existing kubeconfig cluster; the cluster shows how to switch to the agent;
- onboarding is told (GET /api/v1/clusters/connection-options, signed in) not to offer the kubeconfig option.
A cluster's stored kubeconfig is deleted when its agent first reports, whatever the setting.
"""

import asyncio
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.cache import response_cache
from app.core.crypto import encrypt_secret
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, ClusterTokenDB, IncidentDB
from app.main import app
from app.models.schemas import ClusterOverview
from app.services import direct_collection as dc
from app.services.fix_planner import plan_fix
from app.services.poller import ClusterPollerService
from tests.db_cleanup import purge_clusters

client = TestClient(app)
KUBECONFIG = "apiVersion: v1\nkind: Config\nclusters: []\n"
SETTING = "KUBECONFIG_CLUSTERS_ENABLED"


@pytest.fixture
def user():
    email = f"hosted-{uuid.uuid4().hex[:10]}@example.com"
    res = client.post("/api/v1/auth/register", json={"email": email, "password": "Sup3r-Secret-Passw0rd!"})
    assert res.status_code == 200, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    org_id = client.get("/api/v1/auth/me", headers=headers).json()["org_id"]
    return headers, org_id


@pytest.fixture
def kubeconfig_off(monkeypatch):
    monkeypatch.setenv(SETTING, "false")


class Explodes:
    def __init__(self, *a, **k):
        raise AssertionError("ZELQORA called a kubeconfig cluster while kubeconfig connections are off")


def _direct_cluster(org_id, token=None) -> str:
    cid = f"cluster-hosted-{uuid.uuid4().hex[:8]}"
    collected = datetime.now(timezone.utc) - timedelta(minutes=5)
    stored = ClusterOverview(
        cluster_id=cid, name="Direct", provider="EKS", overall_status="Healthy", total_nodes=3, ready_nodes=3,
        total_pods=12, problematic_pods_count=0, nodes=[], issues=[], namespaces=[], last_checked_at="x",
    )
    with SessionLocal() as db:
        db.add(ClusterDB(
            id=cid, name="Direct", org_id=org_id, provider="EKS", connection_mode="direct", is_mock=False,
            kubeconfig_content=encrypt_secret(KUBECONFIG), overall_status="Healthy", total_nodes=3, ready_nodes=3,
            total_pods=12, raw_telemetry_json=dc.telemetry_json(stored), last_telemetry_pushed_at=collected,
        ))
        if token:
            db.add(ClusterTokenDB(
                cluster_id=cid, token_hash=hashlib.sha256(token.encode()).hexdigest(), token_prefix=token[:12] + "...",
                created_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"), is_revoked=False,
            ))
        db.commit()
    return cid


def _stored(cid) -> ClusterDB:
    with SessionLocal() as db:
        c = db.query(ClusterDB).filter(ClusterDB.id == cid).first()
        if c is not None:
            db.expunge(c)
        return c


def _drop(*cids):
    with SessionLocal() as db:
        purge_clusters(db, *cids)


# --------------------------------------------------------------------------- the setting


@pytest.mark.parametrize(
    "environment, setting, enabled",
    [
        (None, None, True),  # development by default
        ("development", None, True),
        ("production", None, False),  # the hosted service
        ("staging", None, False),
        ("production", "true", True),  # a self-hosted trial turns it on
        ("production", "1", True),
        ("development", "false", False),
        ("production", "maybe", False),  # unreadable: the environment decides
        ("development", "maybe", True),
    ],
)
def test_kubeconfig_clusters_are_off_outside_development(monkeypatch, environment, setting, enabled):
    for name, value in (("ENVIRONMENT", environment), ("ENV", None), (SETTING, setting)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    assert dc.kubeconfig_clusters_enabled() is enabled


def test_onboarding_is_told_whether_kubeconfig_clusters_are_allowed(user, monkeypatch):
    headers, _ = user
    monkeypatch.setenv(SETTING, "false")
    res = client.get("/api/v1/clusters/connection-options", headers=headers)
    assert res.status_code == 200 and res.json() == {"kubeconfig_clusters": False}
    monkeypatch.setenv(SETTING, "true")
    assert client.get("/api/v1/clusters/connection-options", headers=headers).json() == {"kubeconfig_clusters": True}
    # The public status endpoint stays as it was: it says nothing about this.
    assert "kubeconfig_clusters" not in client.get("/api/v1/system/status").json()


# --------------------------------------------------------------------------- no kubeconfig is accepted


@pytest.mark.parametrize(
    "body",
    [
        {"is_mock": False, "kubeconfig_content": KUBECONFIG, "connection_mode": "direct"},
        {"is_mock": False, "kubeconfig_content": KUBECONFIG},  # mode left out: a kubeconfig means direct
        {"is_mock": False, "kubeconfig_content": KUBECONFIG, "connection_mode": "mock"},  # not a demo: is_mock is false
        {"is_mock": False},
    ],
)
def test_registering_with_a_kubeconfig_is_refused(user, kubeconfig_off, monkeypatch, body):
    headers, org_id = user
    monkeypatch.setattr("app.api.cluster_routes.validate_kubeconfig_connection", Explodes)
    name = f"refused-{uuid.uuid4().hex[:6]}"
    res = client.post("/api/v1/clusters", json={"name": name, **body}, headers=headers)
    assert res.status_code == 403, res.text
    assert "Install the ZELQORA agent" in res.json()["detail"]
    with SessionLocal() as db:
        assert db.query(ClusterDB).filter(ClusterDB.org_id == org_id, ClusterDB.name == name).count() == 0


def test_agent_and_demo_clusters_still_register_and_store_no_kubeconfig(user, kubeconfig_off):
    headers, _ = user
    agent = client.post(
        "/api/v1/clusters",
        json={"name": "agent", "is_mock": False, "kubeconfig_content": "agent-push", "connection_mode": "agent-push"},
        headers=headers,
    )
    # A demo cluster sent with a kubeconfig never uses it, so it isn't stored either.
    demo = client.post("/api/v1/clusters", json={"name": "demo", "is_mock": True, "kubeconfig_content": KUBECONFIG}, headers=headers)
    try:
        assert agent.status_code == 200, agent.text
        assert demo.status_code == 200, demo.text
        assert _stored(agent.json()["cluster_id"]).kubeconfig_content is None
        assert _stored(demo.json()["cluster_id"]).kubeconfig_content is None
    finally:
        _drop(agent.json().get("cluster_id"), demo.json().get("cluster_id"))


def test_the_connection_test_is_refused(user, kubeconfig_off, monkeypatch):
    headers, _ = user
    monkeypatch.setattr("app.api.cluster_routes.validate_kubeconfig_connection", Explodes)
    res = client.post(
        "/api/v1/clusters/validate", json={"name": "x", "is_mock": False, "kubeconfig_content": KUBECONFIG}, headers=headers
    )
    assert res.status_code == 403, res.text
    demo = client.post("/api/v1/clusters/validate", json={"name": "x", "is_mock": True}, headers=headers)
    assert demo.status_code == 200 and demo.json()["ok"] is True


def test_server_side_discovery_is_refused(user, kubeconfig_off, monkeypatch):
    headers, _ = user
    monkeypatch.setenv("ENVIRONMENT", "development")  # past discovery's own development-only check
    res = client.get("/api/v1/clusters/discover", headers=headers)
    assert res.status_code == 403, res.text


# --------------------------------------------------------------------------- existing kubeconfig clusters


def test_existing_kubeconfig_clusters_are_not_called_and_show_how_to_switch(user, kubeconfig_off, monkeypatch):
    headers, org_id = user
    cid = _direct_cluster(org_id)
    before = _stored(cid).last_telemetry_pushed_at
    monkeypatch.setattr(dc, "K8sClusterCollector", Explodes)
    monkeypatch.setattr(dc, "_direct_cluster_ids", lambda: [cid])
    published = []

    async def publish(event):
        published.append(event)

    try:
        counts = asyncio.run(dc.collect_direct_clusters(publish))
        assert counts["agent_required"] == 1 and counts["collected"] == 0 and counts["failed"] == 0
        assert [e["cluster_id"] for e in published] == [cid]
        c = _stored(cid)
        assert c.overall_status == "Unreachable"
        stored = json.loads(c.raw_telemetry_json)
        assert [i["status"] for i in stored["issues"]] == [dc.AGENT_REQUIRED_STATUS]
        assert c.last_telemetry_pushed_at == before  # when ZELQORA last saw the cluster, kept
        assert c.kubeconfig_content is not None  # kept until the cluster switches (or the setting comes back on)

        # Shown once: the next pass changes and publishes nothing.
        asyncio.run(dc.collect_direct_clusters(publish))
        assert len(published) == 1

        response_cache.clear()
        detail = client.get(f"/api/v1/clusters/{cid}", headers=headers).json()
        plan = detail["issues"][0]["fix_plan"]
        assert plan["kind"] == "agent_required" and plan["action"] is None
        assert "Agent and token tab" in plan["fix"]
    finally:
        _drop(cid)


def test_turning_kubeconfig_clusters_back_on_collects_them_again(user, monkeypatch):
    _, org_id = user
    cid = _direct_cluster(org_id)
    monkeypatch.setattr(dc, "_direct_cluster_ids", lambda: [cid])

    class Collector:
        def __init__(self, kubeconfig_str=None, is_mock=False):
            assert kubeconfig_str == KUBECONFIG

        def get_cluster_overview(self, cluster_id, name):
            return ClusterOverview(
                cluster_id=cluster_id, name=name, provider="EKS", overall_status="Healthy", total_nodes=3,
                ready_nodes=3, total_pods=12, problematic_pods_count=0, nodes=[], issues=[], namespaces=[],
                last_checked_at="x",
            )

    async def publish(event):
        pass

    try:
        monkeypatch.setenv(SETTING, "false")
        monkeypatch.setattr(dc, "K8sClusterCollector", Explodes)
        asyncio.run(dc.collect_direct_clusters(publish))
        assert _stored(cid).overall_status == "Unreachable"
        monkeypatch.setenv(SETTING, "true")
        monkeypatch.setattr(dc, "K8sClusterCollector", Collector)
        assert asyncio.run(dc.collect_direct_clusters(publish))["collected"] == 1
        assert _stored(cid).overall_status == "Healthy"
    finally:
        _drop(cid)


def test_the_poller_neither_opens_nor_resolves_incidents_for_a_cluster_it_no_longer_reads(user, kubeconfig_off, monkeypatch):
    _, org_id = user
    cid = _direct_cluster(org_id)
    monkeypatch.setattr(dc, "K8sClusterCollector", Explodes)
    monkeypatch.setattr(dc, "_direct_cluster_ids", lambda: [cid])

    async def publish(event):
        pass

    try:
        with SessionLocal() as db:
            db.add(IncidentDB(
                cluster_id=cid, org_id=org_id, cluster_name="Direct", issue_type="CrashLoopBackOff", namespace="shop",
                pod_name="web-1", severity="CRITICAL", message="boom", status="ACTIVE",
            ))
            db.commit()
        asyncio.run(dc.collect_direct_clusters(publish))  # the cluster now shows AgentRequired
        poller = ClusterPollerService(poll_interval_seconds=60)
        with SessionLocal() as db:
            cluster = db.query(ClusterDB).filter(ClusterDB.id == cid).first()
            asyncio.run(poller._evaluate_cluster_health(db, cluster))
            db.commit()
            incidents = db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).all()
            # web-1 isn't known to be healthy: still open. No incident for the agent requirement itself.
            assert [(i.pod_name, i.status) for i in incidents] == [("web-1", "ACTIVE")]
        assert poller.pending_alerts == []
    finally:
        _drop(cid)


def test_the_agent_required_plan():
    plan = plan_fix({"pod_name": "zelqora-agent", "namespace": "zelqora-system", "status": "AgentRequired", "restart_count": 0})
    assert plan["kind"] == "agent_required" and plan["action"] is None and not plan["automatic"]


# --------------------------------------------------------------------------- switching to the agent


@pytest.mark.parametrize("setting", ["false", "true"])
def test_the_kubeconfig_is_deleted_when_the_agent_takes_over(user, monkeypatch, setting):
    monkeypatch.setenv(SETTING, setting)
    _, org_id = user
    token = f"zq_live_{uuid.uuid4().hex}"
    cid = _direct_cluster(org_id, token=token)
    try:
        res = client.post(
            "/api/v1/telemetry/push",
            json={"cluster_id": cid, "cluster_name": "Direct", "problematic_pods_count": 0, "issues": []},
            headers={"X-Zelqora-Agent-Token": token},
        )
        assert res.status_code == 200, res.text
        c = _stored(cid)
        assert c.connection_mode == "agent-push" and c.kubeconfig_content is None
        with SessionLocal() as db:
            audit = db.query(AuditLogDB).filter(AuditLogDB.target == cid, AuditLogDB.action == "CLUSTER_KUBECONFIG_DELETED").all()
            assert len(audit) == 1 and audit[0].org_id == org_id and audit[0].actor_id == f"agent:{cid}"
            assert "apiVersion" not in (audit[0].details or "")  # never the credentials themselves

        # Later pushes delete nothing more and audit nothing more.
        again = client.post(
            "/api/v1/telemetry/push",
            json={"cluster_id": cid, "cluster_name": "Direct", "problematic_pods_count": 0, "issues": []},
            headers={"X-Zelqora-Agent-Token": token},
        )
        assert again.status_code == 200
        with SessionLocal() as db:
            assert db.query(AuditLogDB).filter(AuditLogDB.target == cid, AuditLogDB.action == "CLUSTER_KUBECONFIG_DELETED").count() == 1
    finally:
        _drop(cid)
