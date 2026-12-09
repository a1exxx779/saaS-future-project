import hashlib
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.core.cache import response_cache
from app.db.database import SessionLocal
from app.db.models import (
    ClusterDB,
    ClusterTokenDB,
    IncidentDB,
    IncidentEventDB,
    RemediationActionDB,
    RemediationPolicyDB,
    TelemetrySnapshotDB,
)
from app.main import app
from app.services.ai_gateway import _AI_CONFIG
from app.services.analysis_worker import _DIAGNOSIS_CACHE, compute_restart_bucket, process_analysis_job
from app.services.metrics_trend import purge_expired_metrics
from app.services.self_healing import compute_scaled_memory_limit

AGENT_DIR = str(Path(__file__).resolve().parents[2] / "agent")
if AGENT_DIR not in sys.path:
    sys.path.insert(0, AGENT_DIR)

import main as agent_main  # noqa: E402

client = TestClient(app)


def _create_cluster_with_token(cluster_id: str, name: str, raw_token: str):
    db = SessionLocal()
    try:
        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster_id).delete()
        db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == cluster_id).delete()
        db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == cluster_id).delete()
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster_id).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster_id).delete()
        db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id == cluster_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cluster_id).delete()

        db.add(
            ClusterDB(
                id=cluster_id,
                owner_id="usr-test-runner",
                org_id="org-default",
                name=name,
                provider="Outbound Agent",
                connection_mode="agent-push",
                is_mock=False,
            )
        )
        db.flush()
        db.add(
            ClusterTokenDB(
                cluster_id=cluster_id,
                token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                token_prefix=raw_token[:10],
                is_revoked=False,
            )
        )
        db.commit()
    finally:
        db.close()


def _cleanup_cluster(cluster_id: str):
    db = SessionLocal()
    try:
        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster_id).delete()
        db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == cluster_id).delete()
        db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == cluster_id).delete()
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster_id).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster_id).delete()
        db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id == cluster_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cluster_id).delete()
        db.commit()
    finally:
        db.close()


def test_step13_no_llm_on_push_or_get_and_worker_caches_by_restart_bucket():
    cid = "c-step13-async"
    tok = "zq_step13_token_123456"
    _create_cluster_with_token(cid, "Async Worker Cluster", tok)
    _DIAGNOSIS_CACHE.clear()

    orig_enabled = _AI_CONFIG.get("enabled")
    orig_key = _AI_CONFIG.get("api_key")
    orig_auto = _AI_CONFIG.get("auto_heal")
    _AI_CONFIG["enabled"] = True
    _AI_CONFIG["api_key"] = "sk-test-fake-key"
    _AI_CONFIG["auto_heal"] = True

    mock_copilot = AsyncMock(
        return_value={
            "root_cause": "Container failed DB connection",
            "action_type": "restart",
            "suggested_action": "Restart pod",
            "kubectl_fix_cmd": "kubectl rollout restart deployment/api -n default",
            "blast_radius": ["api"],
            "confidence_score": 0.95,
            "ai_provider": "OpenAI (gpt-4o)",
        }
    )

    try:
        with patch("app.services.analysis_worker.call_custom_ai_copilot", mock_copilot):
            payload = {
                "cluster_id": cid,
                "cluster_name": "Async Worker Cluster",
                "overall_status": "Critical",
                "total_nodes": 2,
                "ready_nodes": 2,
                "total_pods": 10,
                "problematic_pods_count": 1,
                "issues": [
                    {
                        "pod_name": "api-pod-1",
                        "namespace": "default",
                        "status": "CrashLoopBackOff",
                        "restart_count": 5,
                        "message": "Back-off",
                    }
                ],
                "namespaces": [
                    {
                        "namespace": "default",
                        "pod_count": 10,
                        "cpu_request_cores": 2.0,
                        "cpu_usage_cores": 1.0,
                        "memory_request_mb": 1000.0,
                        "memory_usage_mb": 500.0,
                    }
                ],
            }
            push_res = client.post(
                "/api/v1/telemetry/push",
                json=payload,
                headers={"X-Zelqora-Agent-Token": tok},
            )
            assert push_res.status_code == 200
            # Step 13: zero LLM calls on POST /telemetry/push
            assert mock_copilot.call_count == 0

            # Step 13: zero LLM calls on GET /clusters/{id}
            get_res = client.get(f"/api/v1/clusters/{cid}")
            assert get_res.status_code == 200
            assert mock_copilot.call_count == 0

            # Now run the worker job (restarts=5 -> bucket 4)
            import asyncio

            res_job = asyncio.run(
                process_analysis_job(
                    {"cluster_id": cid, "cluster_name": "Async Worker Cluster", "org_id": "org-default", "issues": payload["issues"]}
                )
            )
            assert res_job["diagnosed_count"] == 1
            assert mock_copilot.call_count == 1

            # Second job in same restart_bucket (restarts=7 -> bucket 4) hits cache, no 2nd LLM call
            assert compute_restart_bucket(5) == compute_restart_bucket(7) == 4
            payload["issues"][0]["restart_count"] = 7
            asyncio.run(
                process_analysis_job(
                    {"cluster_id": cid, "cluster_name": "Async Worker Cluster", "org_id": "org-default", "issues": payload["issues"]}
                )
            )
            assert mock_copilot.call_count == 1
    finally:
        _AI_CONFIG["enabled"] = orig_enabled
        _AI_CONFIG["api_key"] = orig_key
        _AI_CONFIG["auto_heal"] = orig_auto
        _DIAGNOSIS_CACHE.clear()
        _cleanup_cluster(cid)


def test_step14_snapshots_trends_mttr_purge_and_per_cluster_cache():
    cid = "c-step14-hist"
    tok = "zq_step14_token_123456"
    _create_cluster_with_token(cid, "History Cluster", tok)

    try:
        # Per-cluster cache invalidation check
        response_cache.clear()
        response_cache.set(f"cluster_detail_org-default_{cid}", {"id": cid})
        response_cache.set("cluster_detail_org-default_c-other", {"id": "c-other"})

        # Push 1 with an active issue
        r1 = client.post(
            "/api/v1/telemetry/push",
            json={
                "cluster_id": cid,
                "cluster_name": "History Cluster",
                "overall_status": "Warning",
                "total_nodes": 3,
                "ready_nodes": 3,
                "total_pods": 12,
                "problematic_pods_count": 1,
                "issues": [{"pod_name": "worker-1", "namespace": "prod", "status": "CrashLoopBackOff", "restart_count": 2}],
                "namespaces": [{"namespace": "prod", "pod_count": 12, "cpu_request_cores": 4.0, "cpu_usage_cores": 2.0, "memory_request_mb": 2000.0, "memory_usage_mb": 1200.0}],
            },
            headers={"X-Zelqora-Agent-Token": tok},
        )
        assert r1.status_code == 200

        # Other cluster's cache entry must remain untouched
        assert response_cache.get(f"cluster_detail_org-default_{cid}") is None
        assert response_cache.get("cluster_detail_org-default_c-other") == {"id": "c-other"}

        # Push 2 with healthy state (resolves incident)
        r2 = client.post(
            "/api/v1/telemetry/push",
            json={
                "cluster_id": cid,
                "cluster_name": "History Cluster",
                "overall_status": "Healthy",
                "total_nodes": 3,
                "ready_nodes": 3,
                "total_pods": 12,
                "problematic_pods_count": 0,
                "issues": [],
                "namespaces": [{"namespace": "prod", "pod_count": 12, "cpu_request_cores": 4.0, "cpu_usage_cores": 1.0, "memory_request_mb": 2000.0, "memory_usage_mb": 800.0}],
            },
            headers={"X-Zelqora-Agent-Token": tok},
        )
        assert r2.status_code == 200

        # Real trends from TelemetrySnapshotDB
        trends_res = client.get(f"/api/v1/clusters/{cid}/trends")
        assert trends_res.status_code == 200
        trends = trends_res.json()
        assert trends["source"] == "telemetry_snapshots"
        assert len(trends["points"]) >= 2
        assert trends["points"][0]["cpu_usage_pct"] == 50.0
        assert trends["points"][1]["cpu_usage_pct"] == 25.0

        # MTTR breakdown per namespace & pod
        mttr_res = client.get(f"/api/v1/clusters/{cid}/mttr")
        assert mttr_res.status_code == 200
        mttr_data = mttr_res.json()
        assert mttr_data["resolved_count"] >= 1
        assert len(mttr_data["by_namespace"]) >= 1
        assert mttr_data["by_namespace"][0]["namespace"] == "prod"
        assert len(mttr_data["by_pod"]) >= 1

        # Purge expired snapshots & events
        db = SessionLocal()
        old_ts = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
        db.add(TelemetrySnapshotDB(cluster_id=cid, org_id="org-default", ts=old_ts, nodes=1, pods_total=1, issues_count=0, cpu_used=10.0, mem_used=20.0))
        db.add(IncidentEventDB(cluster_id=cid, org_id="org-default", pod_name="old-pod", event_type="DETECTED", ts=old_ts))
        db.commit()
        purged = purge_expired_metrics(db, retention_days=7)
        assert purged >= 2
        assert db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == cid).count() == 2
        db.close()
    finally:
        response_cache.clear()
        _cleanup_cluster(cid)


def test_step15_policy_approvals_dynamic_memory_and_auto_rollback():
    # 1. Dynamic scale_memory calculation: max(current * 1.5, current + 256Mi)
    assert compute_scaled_memory_limit(256) == ("512Mi", "256Mi")
    assert compute_scaled_memory_limit(512) == ("768Mi", "384Mi")
    assert compute_scaled_memory_limit(1024) == ("1536Mi", "768Mi")

    cid = "c-step15-pol"
    tok = "zq_step15_token_123456"
    _create_cluster_with_token(cid, "Policy Cluster", tok)

    orig_enabled = _AI_CONFIG.get("enabled")
    orig_auto = _AI_CONFIG.get("auto_heal")
    orig_key = _AI_CONFIG.get("api_key")
    _AI_CONFIG["enabled"] = True
    _AI_CONFIG["auto_heal"] = True
    _AI_CONFIG["api_key"] = None

    try:
        # 2. Configure cluster policy to 'approve' mode
        pol_res = client.put(
            f"/api/v1/clusters/{cid}/policy",
            json={
                "mode": "approve",
                "allowed_actions": ["restart", "scale_memory"],
                "allowed_namespaces": ["default"],
                "max_actions_per_hour": 5,
            },
        )
        assert pol_res.status_code == 200
        assert pol_res.json()["mode"] == "approve"

        # 3. Push OOMKilled issue -> must NOT dispatch immediately; creates PENDING_APPROVAL
        push_res = client.post(
            "/api/v1/telemetry/push",
            json={
                "cluster_id": cid,
                "cluster_name": "Policy Cluster",
                "overall_status": "Critical",
                "total_nodes": 1,
                "ready_nodes": 1,
                "total_pods": 2,
                "problematic_pods_count": 1,
                "issues": [{"pod_name": "oom-api-1", "namespace": "default", "status": "OOMKilled", "restart_count": 1}],
            },
            headers={"X-Zelqora-Agent-Token": tok},
        )
        assert push_res.status_code == 200
        assert push_res.json()["pending_actions"] == []

        # 4. Approvals inbox lists the PENDING_APPROVAL action
        inbox_res = client.get("/api/v1/remediations/approvals?status=PENDING_APPROVAL")
        assert inbox_res.status_code == 200
        items = [a for a in inbox_res.json()["approvals"] if a["cluster_id"] == cid]
        assert len(items) == 1
        act_id = items[0]["action_id"]
        # The current limit isn't reported, so no target is sent: the agent raises the live limit by 50%.
        assert items[0]["target_memory_limit"] is None

        # 5. Approve it -> transitions to PENDING, dispatched on next push
        app_res = client.post(f"/api/v1/remediations/{act_id}/approve")
        assert app_res.status_code == 200
        assert app_res.json()["next_status"] == "PENDING"

        push_res2 = client.post(
            "/api/v1/telemetry/push",
            json={
                "cluster_id": cid,
                "cluster_name": "Policy Cluster",
                "overall_status": "Critical",
                "total_nodes": 1,
                "ready_nodes": 1,
                "total_pods": 2,
                "problematic_pods_count": 1,
                "issues": [{"pod_name": "oom-api-1", "namespace": "default", "status": "OOMKilled", "restart_count": 1}],
            },
            headers={"X-Zelqora-Agent-Token": tok},
        )
        assert len(push_res2.json()["pending_actions"]) == 1
        assert push_res2.json()["pending_actions"][0]["action_id"] == act_id

        # 6. Agent rollout verification timeout triggers auto-rollback
        def fake_subprocess_run(cmd, **kwargs):
            m = MagicMock()
            if cmd[:3] == ["kubectl", "rollout", "status"]:
                m.returncode = 1
                m.stdout = ""
                m.stderr = "error: timed out waiting for the condition"
            elif cmd[:3] == ["kubectl", "rollout", "undo"]:
                m.returncode = 0
                m.stdout = "deployment.apps/oom-api-1 rolled back"
                m.stderr = ""
            else:
                m.returncode = 0
                m.stdout = "ok"
                m.stderr = ""
            return m

        with patch.dict(os.environ, {"ROLLOUT_VERIFY_TIMEOUT": "1"}):
            with patch.object(agent_main.subprocess, "run", side_effect=fake_subprocess_run):
                ack_payload = agent_main.execute_and_verify_remediation(
                    {"action_id": act_id, "action_type": "restart", "pod_name": "oom-api-1", "namespace": "default"},
                    cluster_name="Policy Cluster",
                    target_push_url=None,
                )
        assert ack_payload["rolled_back"] is True
        assert ack_payload["verified"] is False
        assert ack_payload["status"] == "FAILED"

        # 7. Server records ROLLED_BACK event on remediation-ack
        ack_res = client.post(
            "/api/v1/telemetry/remediation-ack",
            json={
                "action_id": act_id,
                "cluster_id": cid,
                "cluster_name": "Policy Cluster",
                "pod_name": "oom-api-1",
                "namespace": "default",
                "action_type": "restart",
                "status": "FAILED",
                "verified": False,
                "rolled_back": True,
                "verification_details": ack_payload["verification_details"],
            },
            headers={"X-Zelqora-Agent-Token": tok},
        )
        assert ack_res.status_code == 200
        assert ack_res.json()["action_status"] == "FAILED"
    finally:
        _AI_CONFIG["enabled"] = orig_enabled
        _AI_CONFIG["auto_heal"] = orig_auto
        _AI_CONFIG["api_key"] = orig_key
        _cleanup_cluster(cid)
