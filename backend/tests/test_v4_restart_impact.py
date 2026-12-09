"""Audit v4 item 3: say what a restart does to users instead of promising "zero downtime" every time.

The outcome follows from the agent's deployment report: 2+ ready copies keep serving, a single copy can briefly drop
requests, the Recreate strategy stops every copy, and with no ready copy the app is already down.
"""

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, RemediationActionDB, UserDB
from app.main import app
from app.services.restart_impact import (
    ALREADY_DOWN,
    INTERRUPTION_EXPECTED,
    INTERRUPTION_POSSIBLE,
    NO_INTERRUPTION_EXPECTED,
    UNKNOWN,
    assess_restart_impact,
)

client = TestClient(app)
POD = "payment-api-7b89f5d69-x92kl"


def _dep(replicas, ready, strategy=None, name="payment-api", namespace="prod"):
    d = {"name": name, "namespace": namespace, "replicas": replicas, "ready_replicas": ready}
    if strategy:
        d["strategy"] = strategy
    return d


@pytest.mark.parametrize(
    "deployment, action, level",
    [
        (_dep(3, 3), "restart", NO_INTERRUPTION_EXPECTED),
        (_dep(3, 2), "scale_memory", NO_INTERRUPTION_EXPECTED),  # the crashing copy is the one not ready
        (_dep(1, 1), "restart", INTERRUPTION_POSSIBLE),
        (_dep(1, 1), "rollback", INTERRUPTION_POSSIBLE),
        (_dep(2, 1), "restart", INTERRUPTION_POSSIBLE),
        (_dep(3, 0), "restart", ALREADY_DOWN),
        (_dep(3, 3, "Recreate"), "restart", INTERRUPTION_EXPECTED),
        (_dep(1, 1), "delete", INTERRUPTION_EXPECTED),  # deleting the only copy has no surge
        (_dep(3, 3, "Recreate"), "delete", NO_INTERRUPTION_EXPECTED),  # deleting one pod ignores the rollout strategy
    ],
)
def test_impact_levels(deployment, action, level):
    impact = assess_restart_impact([deployment], "prod", POD, action)
    assert impact["level"] == level
    assert impact["deployment"] == "payment-api"
    assert "zero downtime" not in impact["summary"].lower()


def test_unknown_when_there_is_no_deployment_data():
    for deployments in ([], [_dep(3, 3, namespace="other")], None):
        impact = assess_restart_impact(deployments, "prod", POD, "restart")
        assert impact["level"] == UNKNOWN and impact["replicas"] is None


def test_actions_that_replace_no_pods_have_no_impact():
    assert assess_restart_impact([_dep(1, 1)], "prod", POD, "clear_finalizers") is None


def test_exact_deployment_name_wins_over_pod_name_inference():
    # "redis-cache" would be inferred as "redis" (5-letter suffix); the exact name must still match.
    impact = assess_restart_impact([_dep(1, 1, name="redis-cache")], "prod", "redis-cache", "restart")
    assert impact["deployment"] == "redis-cache" and impact["level"] == INTERRUPTION_POSSIBLE


def test_coredns_reload_looks_at_kube_system_coredns():
    impact = assess_restart_impact([_dep(2, 2, name="coredns", namespace="kube-system")], "prod", POD, "coredns_reload")
    assert impact["deployment"] == "coredns" and impact["level"] == NO_INTERRUPTION_EXPECTED


def test_cluster_api_and_self_heal_report_the_measured_impact():
    org_id = f"org-imp-{uuid.uuid4().hex[:6]}"
    cid = f"c-imp-{uuid.uuid4().hex[:6]}"
    user = UserDB(id=f"u-{uuid.uuid4().hex[:8]}", email=f"i-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x",
                  role="admin", org_id=org_id)
    telemetry = {
        "issues": [
            {"pod_name": POD, "namespace": "prod", "status": "CrashLoopBackOff", "restart_count": 4},
            {"pod_name": "worker-6c9d8f7b5-ab12c", "namespace": "prod", "status": "CrashLoopBackOff", "restart_count": 2},
        ],
        "deployments": [_dep(1, 1), _dep(4, 3, name="worker")],
    }
    prev = dict(app.dependency_overrides)
    app.dependency_overrides[require_current_user] = lambda: user
    db = SessionLocal()
    try:
        db.add(ClusterDB(id=cid, org_id=org_id, name="Impact", overall_status="Warning", is_mock=True,
                         raw_telemetry_json=json.dumps(telemetry)))
        db.commit()

        issues = {i["pod_name"]: i for i in client.get(f"/api/v1/clusters/{cid}").json()["issues"]}
        assert issues[POD]["restart_impact"]["level"] == INTERRUPTION_POSSIBLE
        assert issues["worker-6c9d8f7b5-ab12c"]["restart_impact"]["level"] == NO_INTERRUPTION_EXPECTED

        listed = next(c for c in client.get("/api/v1/clusters").json() if c["cluster_id"] == cid)
        assert listed["issues"][0]["restart_impact"]["level"] == INTERRUPTION_POSSIBLE

        res = client.post(f"/api/v1/clusters/{cid}/self-heal?pod_name={POD}&namespace=prod&action=restart").json()
        assert res["restart_impact"]["level"] == INTERRUPTION_POSSIBLE
        assert res["blast_radius"] == res["restart_impact"]["summary"]
        assert "zero" not in (res.get("message") or "").lower() and "zero" not in res["blast_radius"].lower()
    finally:
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()
        db.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_agent_reports_rollout_strategy_in_both_copies():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for rel in ("agent/main.py", "backend/app/agent/push_agent.py"):
        assert '"strategy": str((spec.get("strategy") or {}).get("type") or "RollingUpdate")' in (root / rel).read_text(encoding="utf-8"), rel
