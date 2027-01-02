"""High-coverage unit tests for backend services: notifier, security audit, poller, and push agent."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from app.agent.push_agent import collect_cluster_telemetry, parse_k8s_cpu_cores, parse_k8s_memory_mb
from app.api.ops_routes import compute_incident_mttr_and_uptime
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB
from app.services.alerting import _in_cooldown
from app.services.notifier import send_slack_alert
from app.services.poller import ClusterPollerService
from app.services.security_audit import run_cluster_security_audit


def test_push_agent_telemetry_collector_mock():
    mock_nodes = {
        "items": [
            {
                "metadata": {"name": "node-1", "labels": {"node-role.kubernetes.io/worker": ""}, "creationTimestamp": "2026-08-15T00:00:00Z"},
                "status": {
                    "conditions": [{"type": "Ready", "status": "True"}],
                    "nodeInfo": {"kubeletVersion": "v1.29.0", "containerRuntimeVersion": "containerd"},
                    "capacity": {"cpu": "4", "memory": "16Gi"},
                },
            }
        ]
    }
    mock_pods = {
        "items": [
            {
                "metadata": {"name": "failing-pod", "namespace": "default"},
                "status": {
                    "phase": "Running",
                    "containerStatuses": [
                        {
                            "name": "failing-container",
                            "restartCount": 3,
                            "state": {"waiting": {"reason": "CrashLoopBackOff", "message": "Crash back-off"}},
                        }
                    ],
                },
            }
        ]
    }

    with patch("app.agent.push_agent.run_kubectl_json") as mock_kubectl:
        mock_kubectl.side_effect = [mock_nodes, mock_pods, {"items": []}, {"items": []}, {"items": []}, *[{"items": []}] * 5]
        telemetry = collect_cluster_telemetry("Test-Mock-Cluster")
        assert telemetry["cluster_name"] == "Test-Mock-Cluster"
        assert telemetry["total_nodes"] == 1
        assert telemetry["ready_nodes"] == 1
        assert telemetry["total_pods"] == 1
        assert telemetry["problematic_pods_count"] == 1
        assert len(telemetry["issues"]) == 1
        assert telemetry["issues"][0]["status"] == "CrashLoopBackOff"


def test_security_audit_scoring_with_issues():
    class DummyIssue:
        pod_name = "crash-pod-01"
        namespace = "prod"
        status = "CrashLoopBackOff"
        message = "Fatal container exit code 137"

    class DummyCluster:
        name = "Production Cluster"
        issues = [DummyIssue()]
        total_pods = 5

    res = run_cluster_security_audit([DummyCluster()])
    assert res["total_findings"] == 1
    assert res["high_risks"] == 1
    assert res["security_grade"] in ["A+", "A", "B", "C"]


def _cooldown_alert(cluster_id, issue, pod, org_id="org-default"):
    from app.services.alerting import Alert

    return Alert(org_id=org_id, cluster_id=cluster_id, cluster_name=cluster_id, event="incident", severity="CRITICAL",
                 issue_type=issue, summary="s", pod_name=pod)


def test_alert_cooldown():
    in_cooldown_first = _in_cooldown(_cooldown_alert("cluster-cool", "CrashLoopBackOff", "pod-1"))
    assert in_cooldown_first is False
    in_cooldown_second = _in_cooldown(_cooldown_alert("cluster-cool", "CrashLoopBackOff", "pod-1"))
    assert in_cooldown_second is True


def test_send_slack_alert_mock():
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = MagicMock(status_code=200)
        success = asyncio.run(
            send_slack_alert(
                webhook_url="https://hooks.slack.com/services/test-coverage",
                cluster_name="prod-aks-west-cov",
                issue_type="CrashLoopBackOff",
                severity="CRITICAL",
                summary="Pod crash test",
                details=["Details test"],
                persona="devops_witty",
                pod_name="test-pod-cov",
                namespace="finance",
            )
        )
        assert success is True


def test_poller_service_eval():
    db = SessionLocal()
    c = ClusterDB(
        org_id="org-default",
        id="poller-test-cluster-cov",
        name="Poller Test Cov",
        provider="Azure AKS",
        is_mock=True,
        overall_status="Healthy",
        total_nodes=2,
        ready_nodes=2,
        total_pods=4,
        problematic_pods_count=0,
    )
    db.add(c)
    db.commit()

    poller = ClusterPollerService(poll_interval_seconds=60)
    try:
        asyncio.run(poller._evaluate_cluster_health(db, c))
        assert c.overall_status in ["Healthy", "Warning", "Critical", "Offline"]
    finally:
        db.delete(c)
        db.commit()
        db.close()


def test_k8s_resource_quantity_parsers_and_real_pod_metrics():
    assert parse_k8s_cpu_cores("250m") == 0.25
    assert parse_k8s_cpu_cores("1.5") == 1.5
    assert parse_k8s_cpu_cores("100000000n") == 0.1
    assert parse_k8s_memory_mb("512Mi") == 512.0
    assert parse_k8s_memory_mb("2Gi") == 2048.0
    assert parse_k8s_memory_mb("1024Ki") == 1.0

    mock_nodes = {"items": []}
    mock_pods = {
        "items": [
            {
                "metadata": {"name": "api-pod-1", "namespace": "production"},
                "spec": {
                    "containers": [
                        {
                            "name": "api",
                            "resources": {
                                "requests": {"cpu": "500m", "memory": "256Mi"},
                                "limits": {"cpu": "1", "memory": "512Mi"},
                            },
                        }
                    ]
                },
                "status": {"phase": "Running", "containerStatuses": []},
            }
        ]
    }
    with (
        patch("app.agent.push_agent.run_kubectl_json") as mock_kubectl,
        patch("app.agent.push_agent.fetch_pod_metrics") as mock_top,
    ):
        mock_kubectl.side_effect = [mock_nodes, mock_pods, {"items": []}, {"items": []}, {"items": []}, *[{"items": []}] * 5]
        mock_top.return_value = {("production", "api-pod-1"): {"app": (0.3, 160.5), "proxy": (0.02, 30.0)}}
        telemetry = collect_cluster_telemetry("Prod-Real-Metrics")
        ns_entry = telemetry["namespaces"][0]
        assert ns_entry["namespace"] == "production"
        assert ns_entry["cpu_request_cores"] == 0.5
        assert ns_entry["memory_request_mb"] == 256.0
        assert ns_entry["cpu_usage_cores"] == 0.32
        assert ns_entry["memory_usage_mb"] == 190.5


def test_real_incident_mttr_and_uptime_math():
    inc1 = IncidentDB(
        org_id="org-default",
        id="inc-mttr-1",
        cluster_id="c-1",
        cluster_name="Cluster 1",
        issue_type="CrashLoopBackOff",
        status="RESOLVED",
        created_at="2026-08-20 12:00:00 UTC",
        resolved_at="2026-08-20 12:02:00 UTC",
    )
    inc2 = IncidentDB(
        org_id="org-default",
        id="inc-mttr-2",
        cluster_id="c-1",
        cluster_name="Cluster 1",
        issue_type="OOMKilled",
        status="RESOLVED",
        created_at="2026-08-20 14:00:00 UTC",
        resolved_at="2026-08-20 14:04:00 UTC",
    )
    stats = compute_incident_mttr_and_uptime([inc1, inc2])
    assert stats["resolved_count"] == 2
    assert stats["active_count"] == 0
    assert stats["avg_mttr_sec"] == 180.0
    assert stats["mttr_minutes"] == 3.0
    assert stats["mttr_str"] == "3.0m"


