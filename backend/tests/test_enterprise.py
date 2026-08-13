from app.services.metrics_trend import generate_24h_metrics_trend
from app.services.security_audit import run_cluster_security_audit
from app.services.self_healing import execute_self_healing


def test_security_audit_scoring():
    report = run_cluster_security_audit([])
    assert report["security_score"] > 0
    assert report["security_grade"] in ["A", "B+", "C"]
    assert report["total_findings"] == len(report["findings"])


def test_self_healing_execution():
    result = execute_self_healing(cluster_id="cluster-01", pod_name="failing-pod-x", namespace="default", action="restart")
    assert result["status"] == "SUCCESS"
    assert "ROLLING_RESTART" in result["action_executed"]


def test_metrics_trend_generation():
    trends = generate_24h_metrics_trend("cluster-01")
    assert trends["period"] == "24h"
    assert len(trends["points"]) == 24
    assert "cpu_cores" in trends["points"][0]
