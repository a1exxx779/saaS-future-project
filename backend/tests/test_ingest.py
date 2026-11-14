from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_telemetry_push_missing_header():
    resp = client.post("/api/v1/telemetry/push", json={"cluster_name": "Test"})
    assert resp.status_code == 401


def test_telemetry_push_successful_ingestion():
    reg = client.post("/api/v1/clusters", json={"name": "Private VNet AKS", "is_mock": True})
    assert reg.status_code == 200
    reg_data = reg.json()
    token = reg_data["agent_token"]
    cluster_id = reg_data["cluster_id"]

    payload = {
        "cluster_id": cluster_id,
        "cluster_name": "Private VNet AKS",
        "overall_status": "Warning",
        "total_nodes": 3,
        "ready_nodes": 3,
        "total_pods": 25,
        "problematic_pods_count": 1,
        "nodes": [{"name": "agent-node-01", "status": "Ready", "kubelet_version": "v1.29.2", "cpu_capacity": "4", "memory_capacity": "16Gi"}],
        "issues": [{"pod_name": "failing-backend-worker-x", "namespace": "default", "status": "CrashLoopBackOff", "message": "Exit code 137 OOMKilled"}],
        "namespaces": [],
    }

    headers = {"X-Cluster-Token": token}
    resp = client.post("/api/v1/telemetry/push", json=payload, headers=headers)

    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert "cluster_id" in data
