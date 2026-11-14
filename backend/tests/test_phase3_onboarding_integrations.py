"""
Tests for Phase 3 Steps 19 & 20:
- Live onboarding heartbeat probe (`GET /api/v1/clusters/{id}/heartbeat-status`)
- Incident timeline & postmortem export (`GET /api/v1/incidents/{id}`, `GET /api/v1/incidents/{id}/postmortem?format=md`)
- Change-tracking correlation (`POST/GET /api/v1/clusters/{id}/changes` + analysis worker context injection)
- Slack interactive approval/rejection webhook (`POST /api/v1/integrations/slack/actions`)
- Prometheus Alertmanager v4 webhook ingest (`POST /api/v1/integrations/alertmanager/webhook`)
- GitOps controller detection (`GET /api/v1/integrations/gitops/controllers`)
- PagerDuty & Opsgenie webhook dispatch (`dispatch_webhook_notification`)
"""

import asyncio
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.db.database import Base, SessionLocal, engine
from app.db.models import (
    ClusterDB,
    IncidentDB,
    IncidentEventDB,
    RemediationActionDB,
    UserDB,
)
from app.main import app
from app.services.analysis_worker import _DIAGNOSIS_CACHE, process_analysis_job
from app.services.notifier import detect_webhook_type, dispatch_webhook_notification


def _setup_user_and_cluster():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        user_id = f"u-{uuid.uuid4().hex[:8]}"
        user = UserDB(
            id=user_id,
            email=f"{user_id}@zelqora.io",
            hashed_password="x",
            full_name="SRE Admin",
            role="admin",
            org_id="org-phase3",
        )
        cluster_id = f"cls-{uuid.uuid4().hex[:8]}"
        cluster = ClusterDB(
            id=cluster_id,
            name="prod-eks-phase3",
            provider="EKS",
            connection_mode="agent-push",
            is_mock=False,
            overall_status="Healthy",
            org_id="org-phase3",
        )
        db.add(user)
        db.add(cluster)
        db.commit()
        db.refresh(user)
        return user, cluster_id
    finally:
        db.close()


def test_onboarding_heartbeat_status_lifecycle():
    user, cluster_id = _setup_user_and_cluster()
    app.dependency_overrides[require_current_user] = lambda: user
    try:
        client = TestClient(app)
        # 1. Before first push: WAITING_FOR_FIRST_HEARTBEAT
        res1 = client.get(f"/api/v1/clusters/{cluster_id}/heartbeat-status")
        assert res1.status_code == 200
        body1 = res1.json()
        assert body1["heartbeat_received"] is False
        assert body1["onboarding_state"] == "WAITING_FOR_FIRST_HEARTBEAT"
        assert "agent.py" in body1["install_command"]

        # 2. Simulate heartbeat push by updating cluster last_telemetry_pushed_at
        db = SessionLocal()
        try:
            c = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
            c.overall_status = "Healthy"
            c.last_telemetry_pushed_at = datetime.now(timezone.utc).isoformat()
            db.commit()
        finally:
            db.close()

        # 3. After push: CONNECTED
        res2 = client.get(f"/api/v1/clusters/{cluster_id}/heartbeat-status")
        assert res2.status_code == 200
        body2 = res2.json()
        assert body2["heartbeat_received"] is True
        assert body2["onboarding_state"] == "CONNECTED"
        assert body2["last_telemetry_pushed_at"] is not None
    finally:
        app.dependency_overrides.clear()


def test_incident_detail_and_postmortem_markdown_export():
    user, cluster_id = _setup_user_and_cluster()
    app.dependency_overrides[require_current_user] = lambda: user
    inc_id = f"inc-{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        inc = IncidentDB(
            id=inc_id,
            cluster_id=cluster_id,
            org_id="org-phase3",
            cluster_name="prod-eks-phase3",
            pod_name="checkout-7d9f8b",
            namespace="production",
            issue_type="OOMKilled",
            severity="CRITICAL",
            message="Container exceeded 512Mi memory limit during flash sale",
            status="RESOLVED",
        )
        db.add(inc)
        for etype, msg in [
            ("DETECTED", "Pod OOMKilled detected"),
            ("DIAGNOSED", "Root cause identified by SRE engine"),
            ("QUEUED", "Queued rollout restart"),
            ("VERIFIED", "Verified pod stability"),
            ("RESOLVED", "Incident closed"),
        ]:
            db.add(
                IncidentEventDB(
                    id=f"ev-{uuid.uuid4().hex[:8]}",
                    incident_id=inc_id,
                    cluster_id=cluster_id,
                    org_id="org-phase3",
                    pod_name="checkout-7d9f8b",
                    namespace="production",
                    event_type=etype,
                    details=msg,
                )
            )
        db.commit()
    finally:
        db.close()

    try:
        client = TestClient(app)
        res = client.get(f"/api/v1/incidents/{inc_id}")
        assert res.status_code == 200
        data = res.json()
        assert data["id"] == inc_id
        assert data["shareable_url"] == f"/?tab=incidents&incident={inc_id}"
        assert len(data["timeline"]) == 5
        assert "# Incident Postmortem:" in data["postmortem_markdown"]

        res_md = client.get(f"/api/v1/incidents/{inc_id}/postmortem?format=md")
        assert res_md.status_code == 200
        assert "text/markdown" in res_md.headers["content-type"]
        assert "checkout-7d9f8b" in res_md.text
        assert "DETECTED" in res_md.text
        assert "RESOLVED" in res_md.text
    finally:
        app.dependency_overrides.clear()


def test_slack_interactive_approval_and_rejection():
    user, cluster_id = _setup_user_and_cluster()
    app.dependency_overrides[require_current_user] = lambda: user
    job1_id = f"act-{uuid.uuid4().hex[:8]}"
    job2_id = f"act-{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        db.add(
            RemediationActionDB(
                id=job1_id,
                cluster_id=cluster_id,
                org_id="org-phase3",
                namespace="default",
                pod_name="api-pod-1",
                action_type="restart",
                status="PENDING_APPROVAL",
                reason="OOMKilled",
            )
        )
        db.add(
            RemediationActionDB(
                id=job2_id,
                cluster_id=cluster_id,
                org_id="org-phase3",
                namespace="default",
                pod_name="api-pod-2",
                action_type="restart",
                status="PENDING_APPROVAL",
                reason="CrashLoopBackOff",
            )
        )
        db.commit()
    finally:
        db.close()

    try:
        client = TestClient(app)
        res_approve = client.post(
            "/api/v1/integrations/slack/actions",
            json={"action_id": job1_id, "decision": "approve", "slack_user": "alex.sre"},
        )
        assert res_approve.status_code == 200
        assert res_approve.json()["next_status"] == "PENDING"

        res_reject = client.post(
            "/api/v1/integrations/slack/actions",
            json={"action_id": job2_id, "decision": "reject", "slack_user": "alex.sre"},
        )
        assert res_reject.status_code == 200
        assert res_reject.json()["next_status"] == "REJECTED"
    finally:
        app.dependency_overrides.clear()


def test_alertmanager_webhook_and_gitops_controllers():
    user, cluster_id = _setup_user_and_cluster()
    app.dependency_overrides[require_current_user] = lambda: user
    try:
        client = TestClient(app)
        # Firing alert
        res_fire = client.post(
            "/api/v1/integrations/alertmanager/webhook",
            json={
                "status": "firing",
                "alerts": [
                    {
                        "status": "firing",
                        "labels": {
                            "alertname": "KubePodCrashLooping",
                            "cluster_id": cluster_id,
                            "namespace": "payments",
                            "pod": "billing-worker-0",
                            "severity": "critical",
                        },
                        "annotations": {"summary": "Billing worker restarting repeatedly"},
                    }
                ],
            },
        )
        assert res_fire.status_code == 200
        body_fire = res_fire.json()
        assert body_fire["status"] == "INGESTED"
        assert len(body_fire["created_incidents"]) == 1

        # Resolved alert
        res_resolved = client.post(
            "/api/v1/integrations/alertmanager/webhook",
            json={
                "status": "resolved",
                "alerts": [
                    {
                        "status": "resolved",
                        "labels": {
                            "alertname": "KubePodCrashLooping",
                            "cluster_id": cluster_id,
                            "namespace": "payments",
                            "pod": "billing-worker-0",
                            "severity": "critical",
                        },
                        "annotations": {"summary": "Billing worker recovered"},
                    }
                ],
            },
        )
        assert res_resolved.status_code == 200
        assert len(res_resolved.json()["resolved_incidents"]) == 1

        # GitOps controllers
        res_gitops = client.get("/api/v1/integrations/gitops/controllers")
        assert res_gitops.status_code == 200
        controllers = res_gitops.json()["controllers"]
        assert any(c["cluster_id"] == cluster_id for c in controllers)
    finally:
        app.dependency_overrides.clear()


def test_change_tracking_and_analysis_worker_correlation():
    user, cluster_id = _setup_user_and_cluster()
    app.dependency_overrides[require_current_user] = lambda: user
    try:
        client = TestClient(app)
        res_post = client.post(
            f"/api/v1/clusters/{cluster_id}/changes",
            json={
                "namespace": "default",
                "pod_name": "payment-service",
                "change_type": "image_update",
                "previous_value": "ghcr.io/org/payment:v1.4.0",
                "new_value": "ghcr.io/org/payment:v1.5.0-broken",
                "revision": "rev-42",
            },
        )
        assert res_post.status_code == 200
        assert res_post.json()["status"] == "RECORDED"

        res_list = client.get(f"/api/v1/clusters/{cluster_id}/changes")
        assert res_list.status_code == 200
        changes = res_list.json()["changes"]
        assert len(changes) >= 1
        assert changes[0]["pod_name"] == "payment-service"

        # Verify process_analysis_job injects [Recent Change] into pod events
        _DIAGNOSIS_CACHE.clear()
        captured_events = []

        def _fake_diagnose(**kwargs):
            captured_events.extend(kwargs.get("recent_events") or [])
            return {
                "root_cause": "Bad image v1.5.0-broken deployed in rev-42",
                "action_type": "restart",
                "suggested_action": "Rollout restart deployment",
                "kubectl_fix_cmd": "kubectl rollout restart deployment/payment-service -n default",
            }

        with patch("app.services.analysis_worker.diagnose_pod_issue", side_effect=_fake_diagnose):
            result = asyncio.run(
                process_analysis_job(
                    {
                        "cluster_id": cluster_id,
                        "cluster_name": "prod-eks-phase3",
                        "org_id": "org-phase3",
                        "issues": [
                            {
                                "pod_name": "payment-service-6c8f9",
                                "namespace": "default",
                                "status": "ImagePullBackOff",
                                "restart_count": 4,
                                "recent_events": ["Failed to pull image ghcr.io/org/payment:v1.5.0-broken"],
                                "log_tail": "Back-off pulling image",
                            }
                        ],
                    }
                )
            )
        assert result["diagnosed_count"] == 1
        assert any("[Recent Change]" in ev and "v1.5.0-broken" in ev for ev in captured_events)
    finally:
        app.dependency_overrides.clear()


def test_pagerduty_and_opsgenie_webhook_routing():
    assert detect_webhook_type("https://events.pagerduty.com/v2/enqueue") == "pagerduty"
    assert detect_webhook_type("https://api.opsgenie.com/v2/alerts") == "opsgenie"

    with patch("app.services.notifier.httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value.status_code = 202
        ok_pd = asyncio.run(
            dispatch_webhook_notification(
                "https://events.pagerduty.com/v2/enqueue?routing_key=rk123",
                cluster_name="prod-eks",
                issue_type="OOMKilled",
                severity="CRITICAL",
                summary="OOMKilled in checkout",
                is_test=True,
            )
        )
        assert ok_pd is True

        ok_og = asyncio.run(
            dispatch_webhook_notification(
                "https://api.opsgenie.com/v2/alerts?api_key=og123",
                cluster_name="prod-eks",
                issue_type="NodeNotReady",
                severity="CRITICAL",
                summary="Node NotReady",
                is_test=True,
            )
        )
        assert ok_og is True
        assert mock_post.call_count == 2
