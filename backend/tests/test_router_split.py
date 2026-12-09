"""Tests verifying the modular sub-router split across auth, clusters, telemetry, operations, and reports."""

from fastapi.testclient import TestClient

from app.db.database import init_db
from app.main import app

init_db()
client = TestClient(app)


def test_auth_routes_modular():
    from app.api.auth import require_current_user
    app.dependency_overrides.pop(require_current_user, None)
    # Test register and login
    email = "modular_test@zelqora.io"
    client.post("/api/v1/auth/register", json={"email": email, "password": "SecurePassword123!"})
    login_res = client.post("/api/v1/auth/login", json={"email": email, "password": "SecurePassword123!"})
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]

    # Test me endpoint
    me_res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["email"] == email


def test_cluster_routes_modular():
    # Health check
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json()["status"] == "healthy"

    # List clusters
    clusters_res = client.get("/api/v1/clusters")
    assert clusters_res.status_code == 200
    assert isinstance(clusters_res.json(), list)


def test_ops_routes_modular():
    # Cost radar
    cost_res = client.get("/api/v1/cost-radar")
    assert cost_res.status_code == 200
    assert "total_monthly_waste_usd" in cost_res.json()

    # Security audit
    sec_res = client.get("/api/v1/security-audit")
    assert sec_res.status_code == 200
    assert "security_score" in sec_res.json()

    # Incidents list
    inc_res = client.get("/api/v1/incidents")
    assert inc_res.status_code == 200
    assert isinstance(inc_res.json(), list)


def test_report_routes_modular():
    # Fleet summary
    rpt_res = client.get("/api/v1/reports/fleet-summary")
    assert rpt_res.status_code == 200
    assert "executive_summary" in rpt_res.json()

    # Alert destinations are served by the alerts router; the old free-URL test endpoint is gone
    alert_res = client.get("/api/v1/alerts/destinations")
    assert alert_res.status_code == 200
    assert "destinations" in alert_res.json()
    old_alert = client.post("/api/v1/alerts/test", json={"webhook_url": "https://hooks.slack.com/services/test"})
    assert old_alert.status_code in (404, 405)

    # Purge metrics
    purge_res = client.post("/api/v1/system/purge-metrics?days=30")
    assert purge_res.status_code == 200
    assert purge_res.json()["status"] == "SUCCESS"
