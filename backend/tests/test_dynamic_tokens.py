from fastapi.testclient import TestClient

from app.db.database import init_db
from app.main import app

init_db()
client = TestClient(app)



def test_cluster_registration_issues_dynamic_token():
    """Registering a cluster must issue a unique zq_live_ token."""
    res = client.post(
        "/api/v1/clusters",
        json={
            "name": "Dynamic Token Test Cluster",
            "provider": "Bare-Metal / On-Prem",
            "is_mock": True,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert "agent_token" in data
    assert data["agent_token"] is not None
    assert data["agent_token"].startswith("zq_live_")
    assert data["token_prefix"] is not None
    assert data["token_prefix"].startswith("zq_live_")


def test_telemetry_push_with_valid_dynamic_token():
    """Telemetry push with matching cluster token succeeds."""
    # 1. Register cluster
    reg_res = client.post(
        "/api/v1/clusters",
        json={
            "name": "Live Push Cluster",
            "provider": "Bare-Metal / On-Prem",
            "is_mock": True,
        },
    )
    assert reg_res.status_code == 200
    cluster_id = reg_res.json()["cluster_id"]
    agent_token = reg_res.json()["agent_token"]

    # 2. Push telemetry with this token
    push_payload = {
        "cluster_id": cluster_id,
        "cluster_name": "Live Push Cluster",
        "overall_status": "Healthy",
        "total_nodes": 2,
        "ready_nodes": 2,
        "total_pods": 12,
        "problematic_pods_count": 0,
    }
    push_res = client.post(
        "/api/v1/telemetry/push",
        json=push_payload,
        headers={"X-Zelqora-Agent-Token": agent_token},
    )
    assert push_res.status_code == 200
    push_data = push_res.json()
    assert push_data["status"] == "success"
    assert push_data["cluster_id"] == cluster_id


def test_telemetry_push_wrong_cluster_rejected_403():
    """Pushing telemetry with another cluster's token must be rejected with 403."""
    # Cluster A
    res_a = client.post("/api/v1/clusters", json={"name": "Cluster A", "is_mock": True})
    cluster_a_id = res_a.json()["cluster_id"]
    token_a = res_a.json()["agent_token"]

    # Cluster B
    res_b = client.post("/api/v1/clusters", json={"name": "Cluster B", "is_mock": True})
    cluster_b_id = res_b.json()["cluster_id"]

    # Attempt pushing to Cluster B using Token A
    push_res = client.post(
        "/api/v1/telemetry/push",
        json={
            "cluster_id": cluster_b_id,
            "cluster_name": "Cluster B",
            "overall_status": "Healthy",
            "total_nodes": 3,
            "ready_nodes": 3,
        },
        headers={"X-Zelqora-Agent-Token": token_a},
    )
    assert push_res.status_code == 403
    assert f"authorized for cluster '{cluster_a_id}'" in push_res.json()["detail"]


def test_telemetry_push_invalid_token_rejected_403():
    """Unrecognized or arbitrary token is rejected with 403."""
    push_res = client.post(
        "/api/v1/telemetry/push",
        json={
            "cluster_id": "cluster-unauthorized",
            "cluster_name": "Unauthorized Cluster",
            "overall_status": "Healthy",
        },
        headers={"X-Zelqora-Agent-Token": "zq_live_fake_invalid_token_9999"},
    )
    assert push_res.status_code == 403
    assert "Invalid or revoked agent token" in push_res.json()["detail"]


def test_get_and_rotate_cluster_token():
    """Token info retrieval and rotation lifecycle."""
    # 1. Register cluster
    reg_res = client.post("/api/v1/clusters", json={"name": "Rotate Test Cluster", "is_mock": True})
    c_id = reg_res.json()["cluster_id"]
    old_token = reg_res.json()["agent_token"]

    # 2. Get token info
    info_res = client.get(f"/api/v1/clusters/{c_id}/token")
    assert info_res.status_code == 200
    info_data = info_res.json()
    assert info_data["cluster_id"] == c_id
    assert info_data["is_revoked"] is False
    assert info_data["token_prefix"].startswith("zq_live_")

    # 3. Rotate token
    rotate_res = client.post(f"/api/v1/clusters/{c_id}/token/rotate")
    assert rotate_res.status_code == 200
    new_token = rotate_res.json()["agent_token"]
    assert new_token != old_token
    assert new_token.startswith("zq_live_")
    assert len(new_token) == 40  # the install commands check it: AGENT_TOKEN_LENGTH in frontend/src/utils/agentInstall.ts

    # 4. Verify old token is rejected
    push_old = client.post(
        "/api/v1/telemetry/push",
        json={"cluster_id": c_id, "cluster_name": "Rotate Test Cluster"},
        headers={"X-Zelqora-Agent-Token": old_token},
    )
    assert push_old.status_code == 403

    # 5. Verify new token is accepted
    push_new = client.post(
        "/api/v1/telemetry/push",
        json={"cluster_id": c_id, "cluster_name": "Rotate Test Cluster"},
        headers={"X-Zelqora-Agent-Token": new_token},
    )
    assert push_new.status_code == 200
