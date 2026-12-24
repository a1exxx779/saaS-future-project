import uuid

from fastapi.testclient import TestClient

from app.db.database import SessionLocal, init_db
from app.db.models import ClusterDB
from app.main import app
from tests.db_cleanup import purge_clusters

init_db()
client = TestClient(app)


def test_discover_local_kubeconfig_clusters():
    response = client.get("/api/v1/clusters/discover")
    assert response.status_code == 200
    data = response.json()
    assert "count" in data
    assert "kubeconfig_found" in data
    assert "discovered_clusters" in data
    assert isinstance(data["discovered_clusters"], list)
    if data["discovered_clusters"]:
        assert data["discovered_clusters"][0]["status"] == "Ready to Connect"


def test_generate_executive_fleet_summary_report_json():
    response = client.get("/api/v1/reports/fleet-summary?format=json")
    assert response.status_code == 200
    data = response.json()
    assert "report_id" in data
    assert "executive_summary" in data
    free = data["executive_summary"]["incident_free_pct"]
    assert free is None or 0.0 <= free <= 100.0
    assert data["executive_summary"]["idle_cost_detected_usd"] >= 0
    assert "not an SLA" in data["methodology"]


def test_generate_executive_fleet_summary_report_markdown():
    response = client.get("/api/v1/reports/fleet-summary?format=markdown")
    assert response.status_code == 200
    text = response.text
    assert "# ZELQORA Executive Fleet Report" in text
    assert "Incident-free time" in text
    assert "SLA Uptime" not in text and "Target: 99.90%" not in text


def _event(cluster_id):
    return {
        "cluster_id": cluster_id,
        "cluster_name": "prod-us-west",
        "event_reason": "OOMKilled",
        "message": "Pod payment-processor exceeded 512Mi memory limit and was terminated.",
        "namespace": "finance",
        "pod_name": "payment-processor-7b89f5d69-x92kl",
        "severity": "CRITICAL",
    }


def test_ingest_kubernetes_event_webhook():
    cid = f"c-evt-{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(ClusterDB(id=cid, name="prod-us-west", org_id="org-default"))
    db.commit()
    try:
        response = client.post("/api/v1/k8s/events-webhook", json=_event(cid))
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "INGESTED"
        assert data["event_reason"] == "OOMKilled"
        assert data["latency_ms"] < 10
    finally:
        purge_clusters(db, cid)
        db.close()


def test_an_event_for_an_unknown_cluster_is_rejected_on_every_database():
    # It used to be stored on SQLite, as an incident of a cluster that doesn't exist, and rejected on PostgreSQL.
    assert client.post("/api/v1/k8s/events-webhook", json=_event("no-such-cluster")).status_code == 404


def test_self_heal_of_an_unknown_cluster_is_rejected_on_every_database():
    # It used to queue a fix (and its events) for the missing cluster on SQLite.
    res = client.post("/api/v1/clusters/no-such-cluster/self-heal?action=restart&pod_name=api-7b89f5d69-x92kl&namespace=prod")
    assert res.status_code == 404


def test_detect_gitops_drift():
    # 1. Test GitOps Config endpoint
    cfg_res = client.get("/api/v1/gitops/config")
    assert cfg_res.status_code == 200
    cfg_data = cfg_res.json()
    assert "target_branch" in cfg_data
    assert "available_branches" in cfg_data
    assert "develop" not in cfg_data["available_branches"]  # nothing is connected, so no branch is known

    # 2. Update default GitOps branch to develop
    post_cfg = client.post("/api/v1/gitops/config", json={"target_branch": "develop"})
    assert post_cfg.status_code == 200
    assert post_cfg.json()["target_branch"] == "develop"

    # 3. Clean state check with explicit branch param
    response = client.get("/api/v1/gitops/drift?branch=develop")
    assert response.status_code == 200
    data = response.json()
    assert "gitops_engine" in data
    assert data["target_branch"] == "develop"
    assert "drifts" in data
    assert isinstance(data["drifts"], list)

    # 4. A failing workload
    import json

    from app.db.database import SessionLocal
    from app.db.models import ClusterDB
    db = SessionLocal()
    c = ClusterDB(
        org_id="org-default",
        id="cluster-drift-test",
        name="GitOps Test Cluster",
        provider="Kubernetes",
        total_pods=10,
        raw_telemetry_json=json.dumps({
            "nodes": [],
            "issues": [{"pod_name": "payments-api", "namespace": "finance", "status": "CrashLoopBackOff", "message": "Container error"}],
            "namespaces": []
        }),
        is_mock=False
    )
    db.add(c)
    db.commit()
    try:
        res = client.get("/api/v1/gitops/drift?branch=develop")
        assert res.status_code == 200
        d = res.json()
        # A failing pod isn't drift: without a repository nothing was compared, and nothing is claimed.
        assert d["git_status"] == "NOT_CONNECTED"
        assert d["drifts"] == [] and d["drifted_workloads_count"] == 0
        assert d["fleet_sync_status"] is None
    finally:
        # Reset back to main branch
        client.post("/api/v1/gitops/config", json={"target_branch": "main"})
        db.delete(c)
        db.commit()
        db.close()



def test_delete_cluster_lifecycle():
    # 1. Register a temporary cluster
    add_payload = {
        "name": "Temp Test Cluster To Delete",
        "provider": "Bare-Metal / On-Prem",
        "kubeconfig_content": "temp-test-kubeconfig",
        "is_mock": True,
    }
    create_res = client.post("/api/v1/clusters", json=add_payload)
    assert create_res.status_code == 200
    created_id = create_res.json()["cluster_id"]

    # 2. Delete the cluster
    del_res = client.delete(f"/api/v1/clusters/{created_id}")
    assert del_res.status_code == 200
    del_data = del_res.json()
    assert del_data["status"] == "DELETED"
    assert del_data["cluster_id"] == created_id

    # 3. Verify it is no longer found
    get_res = client.get(f"/api/v1/clusters/{created_id}")
    assert get_res.status_code == 404


def test_delete_all_clusters_bulk():
    """Verify bulk removal of all clusters from the fleet."""
    # 1. Register multiple clusters
    client.post("/api/v1/clusters", json={"name": "Bulk Cluster Alpha", "is_mock": True})
    client.post("/api/v1/clusters", json={"name": "Bulk Cluster Beta", "is_mock": True})

    list_res = client.get("/api/v1/clusters")
    assert list_res.status_code == 200
    assert len(list_res.json()) >= 2

    # 2. Delete all clusters
    del_all_res = client.delete("/api/v1/clusters")
    assert del_all_res.status_code == 200
    del_data = del_all_res.json()
    assert del_data["status"] == "ALL_DELETED"
    assert del_data["deleted_count"] >= 2

    # 3. Verify fleet is now empty
    empty_res = client.get("/api/v1/clusters")
    assert empty_res.status_code == 200
    assert len(empty_res.json()) == 0


def test_healthz_and_readyz_cloud_probes():
    """Verify Kubernetes liveness and readiness cloud probes."""
    # 1. Test /healthz (Liveness)
    h_res = client.get("/healthz")
    assert h_res.status_code == 200
    h_data = h_res.json()
    assert h_data["status"] == "pass"
    assert h_data["service"] == "zelqora-backend"

    # 2. Test /readyz (Readiness with database probe)
    r_res = client.get("/readyz")
    assert r_res.status_code == 200
    r_data = r_res.json()
    assert r_data["status"] == "pass"
    assert r_data["database"] == "healthy"


def test_agent_handshake_endpoint():
    """Verify push agent capability handshake endpoint."""
    res = client.get("/api/v1/agent/handshake")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "online"
    assert data["protocol"] == "outbound-push-v1"
    assert data["recommended_push_interval_sec"] == 15
    assert "two_way_remediation" in data["supported_features"]


