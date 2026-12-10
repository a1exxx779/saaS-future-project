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
    assert result["status"] == "QUEUED"
    assert "ROLLING_RESTART" in result["action_executed"]
    assert "rolling restart" in result["blast_radius"]


def test_self_healing_error_classification():
    result = execute_self_healing(
        cluster_id="cluster-01",
        pod_name="payment-processor",
        namespace="finance",
        action="scale_memory",
        simulate_error="K8S_ERR_QUOTA_EXCEEDED",
    )
    assert result["status"] == "FAILED"
    assert result["error_code"] == "K8S_ERR_QUOTA_EXCEEDED"
    assert result["error_category"] == "Namespace Quota Limit Exceeded"
    assert "Existing pods were left running" in result["blast_radius"]
    assert "resourcequota" in result["suggested_fix"]
    assert "exceeded quota" in result["raw_stderr"]


def test_self_healing_rbac_error_classification():
    result = execute_self_healing(
        cluster_id="cluster-01",
        pod_name="payment-processor",
        namespace="finance",
        action="restart",
        simulate_error="K8S_ERR_FORBIDDEN",
    )
    assert result["status"] == "FAILED"
    assert result["error_code"] == "K8S_ERR_FORBIDDEN"
    assert "rolebinding" in result["suggested_fix"]
    assert result["error_category"] == "RBAC / Permission Denied"


def test_metrics_trend_without_history_invents_none():
    # Item 26 part E: without stored snapshots there is no history, not a generated curve.
    trends = generate_24h_metrics_trend("cluster-01")
    assert trends["period"] == "24h"
    assert trends["source"] == "none"
    assert trends["points"] == []

