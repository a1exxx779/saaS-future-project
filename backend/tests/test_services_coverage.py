"""High-coverage unit tests for backend services: notifier, security audit, poller, and push agent."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from app.agent.push_agent import collect_cluster_telemetry
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.services.notifier import is_alert_in_cooldown, send_slack_alert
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
        mock_kubectl.side_effect = [mock_nodes, mock_pods]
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


def test_alert_cooldown():
    in_cooldown_first = is_alert_in_cooldown("cluster-cool", "CrashLoopBackOff", "pod-1")
    assert in_cooldown_first is False
    in_cooldown_second = is_alert_in_cooldown("cluster-cool", "CrashLoopBackOff", "pod-1")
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

