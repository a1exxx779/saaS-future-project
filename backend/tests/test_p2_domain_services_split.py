"""Unit tests verifying P2-1 domain service extraction from ops_routes.py and integration_routes.py."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from app.api import integration_routes, ops_routes
from app.services import (
    gitops_service,
    remediation_service,
    scorecard_service,
    webhook_integration_service,
)


def test_ops_and_integration_routes_are_thin_controllers():
    """Verifies that ops_routes.py and integration_routes.py were decomposed into domain services."""
    api_dir = Path(__file__).resolve().parents[1] / "app" / "api"
    ops_lines = len((api_dir / "ops_routes.py").read_text(encoding="utf-8").splitlines())
    intg_lines = len((api_dir / "integration_routes.py").read_text(encoding="utf-8").splitlines())

    # Down from 1,328 and 1,151 lines respectively to <= 380 lines each
    assert ops_lines <= 380, f"Expected ops_routes.py <= 380 lines, got {ops_lines}"
    assert intg_lines <= 380, f"Expected integration_routes.py <= 380 lines, got {intg_lines}"

    # Verify backwards-compatible re-exports on the route modules
    assert ops_routes.compute_incident_mttr_and_uptime is scorecard_service.compute_incident_mttr_and_uptime
    assert ops_routes.compute_mttr_breakdown is scorecard_service.compute_mttr_breakdown
    assert integration_routes._verify_slack_signature is webhook_integration_service.verify_slack_signature
    assert integration_routes._verify_pagerduty_signature is webhook_integration_service.verify_pagerduty_signature
    assert integration_routes._verify_opsgenie_signature is webhook_integration_service.verify_opsgenie_signature


def test_scorecard_service_mttr_and_postmortem_generation():
    now = datetime.now(timezone.utc)
    inc = SimpleNamespace(
        id="inc-svc-1",
        cluster_id="cls-1",
        cluster_name="prod-eu",
        issue_type="OOMKilled",
        namespace="payments",
        pod_name="checkout-7f9b",
        severity="CRITICAL",
        message="Container exceeded memory limit (512Mi)",
        status="RESOLVED",
        created_at=(now - timedelta(seconds=120)).isoformat(),
        resolved_at=now.isoformat(),
    )
    breakdown = scorecard_service.compute_mttr_breakdown([inc])
    assert breakdown["resolved_count"] == 1
    assert breakdown["active_count"] == 0
    assert breakdown["avg_mttr_sec"] == 120.0
    assert breakdown["by_namespace"][0]["namespace"] == "payments"
    assert breakdown["by_pod"][0]["pod"] == "payments/checkout-7f9b"

    md = scorecard_service.build_incident_postmortem_markdown(inc, timeline=[], actions=[], assigned_to="sre@zelqora.io")
    assert "# Incident Postmortem: OOMKilled on `payments/checkout-7f9b`" in md
    assert "sre@zelqora.io" in md


def test_gitops_service_commit_and_heartbeat_helpers():
    commit_ref = gitops_service.get_active_git_commit("main")
    assert commit_ref.startswith("main @ ")

    mock_cluster = SimpleNamespace(
        id="cls-hb-1",
        name="aks-west",
        connection_mode="agent-push",
        is_mock=False,
        last_telemetry_pushed_at="2026-11-23T00:00:00Z",
        overall_status="Healthy",
    )
    hb = scorecard_service.build_cluster_heartbeat_status(mock_cluster)
    assert hb["heartbeat_received"] is True
    assert hb["onboarding_state"] == "CONNECTED"
    assert "aks-west" in hb["install_command"]

    # Also verify remediation_service and webhook_integration_service exports exist
    assert callable(remediation_service.trigger_self_healing_service)
    assert callable(webhook_integration_service.resolve_integration_principal)
