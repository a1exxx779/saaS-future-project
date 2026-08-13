from fastapi.testclient import TestClient

from app.db.database import init_db
from app.main import app

init_db()
client = TestClient(app)


def test_discover_local_kubeconfig_clusters():
    response = client.get("/api/v1/clusters/discover")
    assert response.status_code == 200
    data = response.json()
    assert "count" in data
    assert "discovered_clusters" in data
    assert len(data["discovered_clusters"]) > 0
    assert data["discovered_clusters"][0]["status"] == "Ready to Connect"


def test_generate_executive_fleet_summary_report_json():
    response = client.get("/api/v1/reports/fleet-summary?format=json")
    assert response.status_code == 200
    data = response.json()
    assert "report_id" in data
    assert "executive_summary" in data
    assert data["executive_summary"]["sla_uptime_pct"] >= 99.0
    assert data["executive_summary"]["finops_cloud_waste_prevented_usd"] > 0


def test_generate_executive_fleet_summary_report_markdown():
    response = client.get("/api/v1/reports/fleet-summary?format=markdown")
    assert response.status_code == 200
    text = response.text
    assert "# 🌌 ZELQORA Executive Fleet Health & FinOps Report" in text
    assert "Fleet SLA Uptime" in text


def test_ingest_kubernetes_event_webhook():
    payload = {
        "cluster_id": "cluster-01",
        "cluster_name": "prod-us-west",
        "event_reason": "OOMKilled",
        "message": "Pod payment-processor exceeded 512Mi memory limit and was terminated.",
        "namespace": "finance",
        "pod_name": "payment-processor-7b89f5d69-x92kl",
        "severity": "CRITICAL",
    }
    response = client.post("/api/v1/k8s/events-webhook", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "INGESTED"
    assert data["event_reason"] == "OOMKilled"
    assert data["latency_ms"] < 10


def test_detect_gitops_drift():
    response = client.get("/api/v1/gitops/drift")
    assert response.status_code == 200
    data = response.json()
    assert "gitops_engine" in data
    assert "drifts" in data
    assert len(data["drifts"]) > 0
    assert "gitops_sync_command" in data["drifts"][0]
