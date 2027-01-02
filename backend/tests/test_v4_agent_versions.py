"""Roadmap item 24, part B: the cluster API says when a cluster's agent is older than this server expects."""

import pytest

from app.agent.push_agent import AGENT_VERSION
from app.main import app
from app.services.agent_versions import (
    MIN_SIGNED_FIXES_VERSION,
    MIN_VERIFIED_FIXES_VERSION,
    _parse,
    agent_update_info,
)
from tests.test_v4_fix_planner import _ack_setup, _cleanup, _with_user, client


def test_latest_is_the_agent_this_server_ships():
    assert agent_update_info(AGENT_VERSION, "agent-push", False)["state"] == "current"
    assert agent_update_info(f"v{AGENT_VERSION}", "agent-push", False)["state"] == "current"
    assert _parse(MIN_VERIFIED_FIXES_VERSION) <= _parse(MIN_SIGNED_FIXES_VERSION) <= _parse(AGENT_VERSION)


@pytest.mark.parametrize(
    "version, state, severity, missing",
    [
        # Below 1.6.0 an agent can't check the server's Ed25519 signature, so it runs no fixes at all.
        ("1.1.0", "outdated", "critical", 33),
        ("1.2.0", "outdated", "critical", 32),
        ("1.2.9", "outdated", "critical", 32),
        ("1.3.0", "outdated", "critical", 31),
        ("1.3.1", "outdated", "critical", 30),
        ("1.4.0", "outdated", "critical", 29),
        ("1.5.0", "outdated", "critical", 28),
        ("1.6.0", "outdated", "warning", 27),
        ("1.7.0", "outdated", "warning", 26),
        ("1.8.0", "outdated", "warning", 25),
        ("1.9.0", "outdated", "warning", 24),
        ("1.9.1", "outdated", "warning", 23),
        ("1.10.0", "outdated", "warning", 22),  # compared as numbers, not text
        ("1.11.0", "outdated", "warning", 21),
        ("1.12.0", "outdated", "warning", 20),
        ("1.13.0", "outdated", "warning", 19),
        ("1.14.0", "outdated", "warning", 18),
        ("1.15.0", "outdated", "warning", 17),
        ("1.16.0", "outdated", "warning", 16),
        ("1.17.0", "outdated", "warning", 15),
        ("1.18.0", "outdated", "warning", 14),
        ("1.18.1", "outdated", "warning", 13),
        ("1.19.0", "outdated", "warning", 12),
        ("1.20.0", "outdated", "warning", 11),
        ("1.20.1", "outdated", "warning", 10),
        ("1.20.2", "outdated", "warning", 9),
        ("1.21.0", "outdated", "warning", 8),
        ("1.22.0", "outdated", "warning", 7),
        ("1.23.0", "outdated", "warning", 6),
        ("1.24.0", "outdated", "warning", 5),
        ("1.25.0", "outdated", "warning", 4),
        ("1.26.0", "outdated", "warning", 3),
        ("1.27.0", "outdated", "warning", 2),
        ("1.28.0", "outdated", "warning", 1),
        ("1.29.0", "current", None, 0),
        ("2.0.0", "current", None, 0),
        (None, "unknown", None, 0),
        ("dev-build", "unknown", None, 0),
    ],
)
def test_version_states(version, state, severity, missing):
    info = agent_update_info(version, "agent-push", False)
    assert (info["state"], info["severity"], len(info["missing"])) == (state, severity, missing)
    assert info["latest"] == AGENT_VERSION


def test_clusters_without_an_agent_get_no_notice():
    assert agent_update_info("1.1.0", "agent-push", True) is None  # demo cluster
    assert agent_update_info("1.1.0", "direct", False) is None  # the server reads it with a kubeconfig
    assert agent_update_info(None, None, False) is None


def test_the_reported_version_is_not_echoed_unbounded():
    assert len(agent_update_info("x" * 500, "agent-push", False)["current"]) == 32


def _push_version(raw, cid, version):
    body = {"cluster_id": cid, "cluster_name": "FP", "overall_status": "Healthy", "total_nodes": 1, "ready_nodes": 1,
            "total_pods": 3, "problematic_pods_count": 0, "issues": []}
    if version:
        body["agent_version"] = version
    return client.post("/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": raw}, json=body)


def test_cluster_api_reports_the_agent_update_state():
    from app.db.database import SessionLocal

    db = SessionLocal()
    cid, raw = _ack_setup(db, "restart")
    prev = dict(app.dependency_overrides)
    _with_user("org-default")
    try:
        # An agent that doesn't send a version predates versioning: treated as 1.1.0.
        assert _push_version(raw, cid, None).status_code == 200
        update = client.get(f"/api/v1/clusters/{cid}").json()["agent_update"]
        assert update["state"] == "outdated" and update["severity"] == "critical" and update["current"] == "1.1.0"

        assert _push_version(raw, cid, AGENT_VERSION).status_code == 200
        body = client.get(f"/api/v1/clusters/{cid}").json()
        assert body["agent_version"] == AGENT_VERSION and body["agent_update"]["state"] == "current"
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        _cleanup(db, cid)
        db.close()
