import uuid

from fastapi.testclient import TestClient

from app.db.database import SessionLocal
from app.db.models import RemediationActionDB
from app.main import app

client = TestClient(app)


def test_two_way_remote_self_healing_dispatch():
    cluster_id = f"cluster-airgap-test-{uuid.uuid4().hex[:8]}"

    # Clean up any potential stale records for isolation
    db = SessionLocal()
    db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster_id).delete()
    db.commit()
    db.close()

    # 1. Trigger self-healing from SaaS dashboard
    res = client.post(
        f"/api/v1/clusters/{cluster_id}/self-heal",
        params={
            "pod_name": "payment-processor-7b89f5d69-x92kl",
            "namespace": "finance",
            "action": "restart",
            "dry_run": False,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "SUCCESS"
    assert data["remote_agent_queued"] is True

    db = SessionLocal()
    pending = (
        db.query(RemediationActionDB)
        .filter(
            RemediationActionDB.cluster_id == cluster_id,
            RemediationActionDB.status == "PENDING",
        )
        .all()
    )
    assert len(pending) == 1
    db.close()

    # 2. Outbound agent sends its regular heartbeat telemetry push
    push_payload = {
        "cluster_id": cluster_id,
        "cluster_name": "Airgap Cluster",
        "overall_status": "Healthy",
        "total_nodes": 2,
        "ready_nodes": 2,
        "total_pods": 8,
        "problematic_pods_count": 0,
        "nodes": [],
        "issues": [],
        "namespaces": [],
    }
    push_res = client.post(
        "/api/v1/telemetry/push",
        json=push_payload,
        headers={"X-Zelqora-Agent-Token": "zelqora-agent-secret-token-v1"},
    )
    assert push_res.status_code == 200
    push_data = push_res.json()
    assert push_data["status"] == "success"
    assert "pending_actions" in push_data
    assert len(push_data["pending_actions"]) == 1
    assert push_data["pending_actions"][0]["pod_name"] == "payment-processor-7b89f5d69-x92kl"
    assert push_data["pending_actions"][0]["action_type"] == "restart"

    # Clean up after test
    db = SessionLocal()
    db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster_id).delete()
    db.commit()
    db.close()


def test_tailored_action_execution_types():
    from app.services.self_healing import execute_self_healing

    # 1. Scale memory
    r1 = execute_self_healing("c-test", "api-pod-123", "default", "scale_memory", dry_run=True)
    assert "set resources" in r1["proposed_command"]
    assert "SCALE_MEMORY" in r1["action_executed"]

    # 2. Rollback
    r2 = execute_self_healing("c-test", "api-pod-123", "default", "rollback", dry_run=True)
    assert "rollout undo" in r2["proposed_command"]
    assert "ROLLBACK" in r2["action_executed"]

    # 3. Clear finalizers
    r3 = execute_self_healing("c-test", "api-pod-123", "default", "clear_finalizers", dry_run=True)
    assert "finalizers" in r3["proposed_command"]
    assert "CLEAR_STUCK_FINALIZERS" in r3["action_executed"]

    # 4. CoreDNS reload
    r4 = execute_self_healing("c-test", "api-pod-123", "kube-system", "coredns_reload", dry_run=True)
    assert "coredns" in r4["proposed_command"]
    assert "COREDNS_ROUTING_RELOAD" in r4["action_executed"]


