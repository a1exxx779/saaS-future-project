"""Regression tests for P0-6 (metric honesty, no fake fallbacks) and P0-7 (UUID webhook IDs, non-agent self-heal state, push limits)."""

import os
import sys
import uuid

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.api.auth import require_current_user
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, UserDB
from app.main import app
from tests.db_cleanup import ensure_orgs

client = TestClient(app)


def _with_admin(org_id: str):
    return UserDB(
        id=f"u-{uuid.uuid4().hex[:8]}",
        email=f"admin-{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        role="admin",
        org_id=org_id,
    )


def test_fleet_summary_and_scorecard_have_no_fabricated_metrics():
    org_id = f"org-honest-{uuid.uuid4().hex[:6]}"
    cid = f"c-mock-{uuid.uuid4().hex[:6]}"
    prev = dict(app.dependency_overrides)
    app.dependency_overrides[require_current_user] = lambda: _with_admin(org_id)

    db = SessionLocal()
    ensure_orgs(db, org_id)
    try:
        db.add(
            ClusterDB(
                id=cid,
                org_id=org_id,
                name="HonestMockCluster",
                provider="AWS EKS",
                overall_status="Healthy",
                total_nodes=4,
                ready_nodes=4,
                total_pods=20,
                problematic_pods_count=0,
                is_mock=True,
                raw_telemetry_json="{}",
            )
        )
        db.commit()

        summary_res = client.get("/api/v1/reports/fleet-summary")
        assert summary_res.status_code == 200, summary_res.text
        data = summary_res.json()
        exec_sum = data["executive_summary"]
        assert exec_sum["mean_time_to_detect_seconds"] is None
        assert exec_sum["mean_time_to_remediation_mttr"] == "N/A"
        assert exec_sum["remediations_completed"] == 0
        assert exec_sum["remediation_success_rate_pct"] is None
        assert exec_sum["idle_cost_detected_usd"] == 0.0

        row = data["clusters_breakdown"][0]
        assert row["incidents_resolved"] == 0
        assert row["remediations_completed"] == 0
        assert row["idle_cost_detected_usd"] == 0.0

        score_res = client.get(f"/api/v1/scorecard/{cid}")
        assert score_res.status_code == 200, score_res.text
        sc = score_res.json()
        assert sc["mean_time_to_detect_seconds"] is None
        assert sc["shareable_url"] is None
    finally:
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()
        db.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_webhook_incident_ids_are_unique_and_non_agent_heal_does_not_fake_resolve():
    org_id = f"org-int-{uuid.uuid4().hex[:6]}"
    cid = f"c-direct-{uuid.uuid4().hex[:6]}"
    inc_id = f"inc-direct-{uuid.uuid4().hex[:6]}"
    prev = dict(app.dependency_overrides)
    app.dependency_overrides[require_current_user] = lambda: _with_admin(org_id)

    db = SessionLocal()
    ensure_orgs(db, org_id)
    try:
        db.add(
            ClusterDB(
                id=cid,
                org_id=org_id,
                name="DirectCluster",
                provider="Kubernetes",
                overall_status="Warning",
                is_mock=False,
                raw_telemetry_json="{}",
            )
        )
        db.add(
            IncidentDB(
                org_id="org-default",
                id=inc_id,
                cluster_id=cid,
                cluster_name="DirectCluster",
                issue_type="CrashLoopBackOff",
                namespace="default",
                pod_name="api-0",
                severity="HIGH",
                status="ACTIVE",
            )
        )
        db.commit()

        # Two rapid webhook calls must never collide on incident ID
        payload = {
            "cluster_id": cid,
            "cluster_name": "DirectCluster",
            "event_reason": "BackOff",
            "message": "Container restarted",
            "namespace": "default",
            "pod_name": "api-0",
            "severity": "HIGH",
        }
        r1 = client.post("/api/v1/k8s/events-webhook", json=payload)
        r2 = client.post("/api/v1/k8s/events-webhook", json=payload)
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r1.json()["incident_id"] != r2.json()["incident_id"]

        # Self-heal on a non-mock, non-agent cluster must NOT fabricate VERIFIED_HEALTHY or resolve IncidentDB
        heal_res = client.post(
            f"/api/v1/clusters/{cid}/self-heal?pod_name=api-0&namespace=default&action=restart"
        )
        assert heal_res.status_code == 200
        assert heal_res.json()["verification_state"] != "VERIFIED_HEALTHY"

        db.expire_all()
        still_active = db.query(IncidentDB).filter(IncidentDB.id == inc_id).first()
        assert still_active is not None
        assert still_active.status == "ACTIVE"
    finally:
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()
        db.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_telemetry_push_enforces_list_and_body_size_limits():
    # Exceeding max list length on issues (> 1000) returns 422 validation error
    too_many_issues = {
        "cluster_name": "dos-test",
        "issues": [{"pod_name": f"p-{i}", "namespace": "default", "status": "Error"} for i in range(1005)],
    }
    res_list = client.post(
        "/api/v1/telemetry/push",
        headers={"X-Zelqora-Agent-Token": "dummy-token"},
        json=too_many_issues,
    )
    assert res_list.status_code == 422

    # Exceeding 5 MiB Content-Length returns 413 Payload Too Large
    res_size = client.post(
        "/api/v1/telemetry/push",
        headers={
            "X-Zelqora-Agent-Token": "dummy-token",
            "Content-Length": str(6 * 1024 * 1024),
        },
        json={"cluster_name": "dos-test"},
    )
    assert res_size.status_code == 413
