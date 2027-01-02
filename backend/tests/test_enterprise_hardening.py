from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_prometheus_metrics_endpoint():
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "zelqora_active_clusters" in response.text
    assert "zelqora_fleet_health_score_pct" in response.text


def test_agent_telemetry_push_token_auth():
    reg = client.post("/api/v1/clusters", json={"name": "test-agent-cluster", "is_mock": True})
    assert reg.status_code == 200
    reg_data = reg.json()
    cluster_id = reg_data["cluster_id"]
    agent_token = reg_data["agent_token"]

    payload = {
        "cluster_id": cluster_id,
        "cluster_name": "test-agent-cluster",
        "overall_status": "Healthy",
        "total_nodes": 2,
        "ready_nodes": 2,
        "problematic_pods_count": 0,
    }
    headers = {"X-Zelqora-Agent-Token": agent_token}
    response = client.post("/api/v1/telemetry/push", json=payload, headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ["success", "ACK"]
    assert data["token_verified"] is True


def _demo_cluster() -> str:
    return client.post("/api/v1/clusters", json={"name": "hardening-demo", "is_mock": True}).json()["cluster_id"]


def test_self_healing_of_an_unknown_cluster_is_refused_also_as_a_dry_run():
    for extra in ("dry_run=true", "simulate_error=K8S_ERR_PROGRESS_TIMEOUT"):
        response = client.post(f"/api/v1/clusters/cluster-nowhere/self-heal?action=restart&pod_name=api&{extra}")
        assert response.status_code == 404


def test_self_healing_dry_run():
    response = client.post(f"/api/v1/clusters/{_demo_cluster()}/self-heal?action_type=rolling_restart&target_resource=payments-api&dry_run=true")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "DRY_RUN_PREVIEW"
    assert data["dry_run"] is True
    assert "kubectl" in data["proposed_command"]


def test_self_healing_error_endpoint():
    response = client.post(f"/api/v1/clusters/{_demo_cluster()}/self-heal?action=restart&pod_name=payment-processor&namespace=finance&simulate_error=K8S_ERR_PROGRESS_TIMEOUT")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "FAILED"
    assert data["error_code"] == "K8S_ERR_PROGRESS_TIMEOUT"
    assert "Rollout Progress Timeout" in data["error_category"]
    assert "Existing pods were left running" in data["blast_radius"]
    assert "kubectl rollout undo" in data["suggested_fix"]


def test_metrics_retention_purge():
    response = client.post("/api/v1/system/purge-metrics?days=7")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "SUCCESS"

