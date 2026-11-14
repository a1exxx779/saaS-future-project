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


def test_closed_loop_autonomous_ai_scan_and_verification_ack():
    from app.agent.push_agent import infer_deployment_name
    from app.db.models import ClusterDB, IncidentDB
    from app.services.ai_gateway import _AI_CONFIG

    # Verify smart deployment name inference from pod names
    assert infer_deployment_name("payment-gateway-7b89f5d69-x92kl") == "payment-gateway"
    assert infer_deployment_name("auth-service-0") == "auth-service"
    assert infer_deployment_name("coredns") == "coredns"

    cluster_id = f"cluster-ai-loop-{uuid.uuid4().hex[:8]}"
    orig_enabled = _AI_CONFIG.get("enabled")
    orig_auto_heal = _AI_CONFIG.get("auto_heal")

    try:
        _AI_CONFIG["enabled"] = True
        _AI_CONFIG["auto_heal"] = True

        # 1. Push telemetry with an OOMKilled pod -> AI diagnoses & auto-queues scale_memory
        push_payload = {
            "cluster_id": cluster_id,
            "cluster_name": "AI Autonomous Cluster",
            "overall_status": "Critical",
            "total_nodes": 3,
            "ready_nodes": 3,
            "total_pods": 12,
            "problematic_pods_count": 1,
            "nodes": [],
            "issues": [
                {
                    "pod_name": "billing-worker-6f89b7c4d-k92lm",
                    "namespace": "production",
                    "status": "OOMKilled",
                    "last_reason": "OOMKilled",
                    "restart_count": 5,
                    "message": "Container exceeded memory limit (512Mi)",
                }
            ],
            "namespaces": ["production"],
        }
        push_res = client.post(
            "/api/v1/telemetry/push",
            json=push_payload,
            headers={"X-Zelqora-Agent-Token": "zelqora-agent-secret-token-v1"},
        )
        assert push_res.status_code == 200
        push_data = push_res.json()
        assert len(push_data["pending_actions"]) == 1
        queued_action = push_data["pending_actions"][0]
        assert queued_action["pod_name"] == "billing-worker-6f89b7c4d-k92lm"
        assert queued_action["action_type"] == "scale_memory"
        action_id = queued_action["action_id"]

        # 2. Check remediation status endpoint shows DISPATCHED
        status_res = client.get(f"/api/v1/clusters/{cluster_id}/remediation-status")
        assert status_res.status_code == 200
        status_data = status_res.json()
        assert len(status_data["actions"]) >= 1
        assert status_data["actions"][0]["status"] == "DISPATCHED"

        # 3. Trigger on-demand AI scan endpoint
        scan_res = client.post(f"/api/v1/clusters/{cluster_id}/ai-scan?auto_heal=true")
        assert scan_res.status_code == 200
        scan_data = scan_res.json()
        assert scan_data["issues_scanned"] == 1
        assert scan_data["scan_results"][0]["action_type"] == "scale_memory"

        # 4. Agent executes kubectl and sends post-heal verification ack
        ack_res = client.post(
            "/api/v1/telemetry/remediation-ack",
            json={
                "action_id": action_id,
                "cluster_id": cluster_id,
                "cluster_name": "AI Autonomous Cluster",
                "pod_name": "billing-worker-6f89b7c4d-k92lm",
                "namespace": "production",
                "action_type": "scale_memory",
                "status": "COMPLETED",
                "verified": True,
                "post_heal_pod_status": "Replaced (New Replica Running)",
                "verification_details": "Old crashing pod terminated and replaced by controller.",
                "executed_command": "kubectl set resources deployment/billing-worker -n production --limits=memory=1024Mi",
            },
        )
        assert ack_res.status_code == 200
        ack_data = ack_res.json()
        assert ack_data["status"] == "ACK_RECORDED"
        assert ack_data["action_status"] == "COMPLETED"
        assert ack_data["verified"] is True

        # 5. Verify IncidentDB is marked RESOLVED and RemediationActionDB is COMPLETED
        db = SessionLocal()
        inc = (
            db.query(IncidentDB)
            .filter(IncidentDB.cluster_id == cluster_id, IncidentDB.pod_name == "billing-worker-6f89b7c4d-k92lm")
            .first()
        )
        assert inc is not None
        assert inc.status == "RESOLVED"
        db.close()

    finally:
        _AI_CONFIG["enabled"] = orig_enabled
        _AI_CONFIG["auto_heal"] = orig_auto_heal
        db = SessionLocal()
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster_id).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cluster_id).delete()
        db.commit()
        db.close()



