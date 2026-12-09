"""Audit v4 item 3: reports show only measured figures.

Before: uptime was floored at 95%, incidents without timestamps were given guessed 90 s / 300 s durations, each
active incident subtracted a fixed 0.06%, overlapping incidents were double-counted, every resolved incident was
reported as "healed by AI", an empty fleet showed 100% everywhere, and the security score fell back to a made-up 92.
"""

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, RemediationActionDB, UserDB
from app.main import app
from app.services.scorecard_service import compute_incident_mttr_and_uptime, compute_mttr_breakdown

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
client = TestClient(app)


def _inc(status, created=None, resolved=None, ns="default", pod="p"):
    return SimpleNamespace(status=status, created_at=created, resolved_at=resolved, namespace=ns, pod_name=pod)


def test_no_floor_long_outage_is_reported_as_measured():
    stats = compute_incident_mttr_and_uptime([_inc("ACTIVE", NOW - timedelta(days=15))], window_days=30, now=NOW)
    assert stats["incident_free_pct"] == 50.0  # used to be floored at 95%


def test_overlapping_incidents_count_once():
    a = _inc("RESOLVED", NOW - timedelta(hours=10), NOW - timedelta(hours=9))
    b = _inc("RESOLVED", NOW - timedelta(hours=10), NOW - timedelta(hours=9), pod="q")
    stats = compute_incident_mttr_and_uptime([a, b], window_days=1, now=NOW)
    assert stats["incident_free_pct"] == round((1 - 1 / 24) * 100, 2)  # one hour of incident time, not two
    assert stats["avg_mttr_sec"] == 3600.0


def test_incidents_without_timestamps_are_unmeasured_not_guessed():
    stats = compute_incident_mttr_and_uptime([_inc("RESOLVED", None, None), _inc("ACTIVE", None)], window_days=30, now=NOW)
    assert stats["unmeasured_count"] == 2
    assert stats["incident_free_pct"] == 100.0  # no measured incident time (used to add guessed 90 s + 300 s)
    assert stats["avg_mttr_sec"] is None and stats["mttr_str"] == "N/A"  # used to report a guessed 90 s MTTR
    assert compute_mttr_breakdown([_inc("RESOLVED", None, None)])["by_pod"] == []


def test_window_starts_when_the_cluster_was_added():
    inc = _inc("RESOLVED", NOW - timedelta(hours=12), NOW - timedelta(hours=6))
    stats = compute_incident_mttr_and_uptime([inc], window_days=30, observed_since=NOW - timedelta(days=1), now=NOW)
    assert stats["incident_free_pct"] == 75.0  # 6 h of 24 h, not 6 h of 30 days


def _as_org(org_id):
    user = UserDB(id=f"u-{uuid.uuid4().hex[:8]}", email=f"a-{uuid.uuid4().hex[:8]}@example.com", hashed_password="x", role="admin", org_id=org_id)
    app.dependency_overrides[require_current_user] = lambda: user


def test_empty_fleet_reports_unknown_not_perfect():
    prev = dict(app.dependency_overrides)
    _as_org(f"org-empty-{uuid.uuid4().hex[:6]}")
    try:
        summary = client.get("/api/v1/reports/fleet-summary").json()["executive_summary"]
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
    assert summary["total_clusters_monitored"] == 0
    for key in ["incident_free_pct", "fleet_health_score_pct", "remediation_success_rate_pct", "security_compliance_score_pct"]:
        assert summary[key] is None, key
    assert summary["mean_time_to_remediation_mttr"] == "N/A"


def test_remediations_are_counted_from_actions_not_from_resolved_incidents():
    org_id = f"org-rem-{uuid.uuid4().hex[:6]}"
    cid, offline_id = f"c-rem-{uuid.uuid4().hex[:6]}", f"c-off-{uuid.uuid4().hex[:6]}"
    now = datetime.now(timezone.utc)
    prev = dict(app.dependency_overrides)
    _as_org(org_id)
    db = SessionLocal()
    try:
        db.add(ClusterDB(id=cid, org_id=org_id, name="Rem", overall_status="Healthy", total_nodes=2, ready_nodes=2, is_mock=True,
                         raw_telemetry_json="{}", created_at=now - timedelta(days=2)))
        db.add(ClusterDB(id=offline_id, org_id=org_id, name="Gone", overall_status="Offline", is_mock=True, raw_telemetry_json="{}"))
        for i in range(2):
            db.add(IncidentDB(id=f"inc-{uuid.uuid4().hex[:8]}", cluster_id=cid, org_id=org_id, cluster_name="Rem", issue_type="CrashLoopBackOff",
                              pod_name=f"p{i}", status="RESOLVED", created_at=now - timedelta(hours=2), resolved_at=now - timedelta(hours=1)))
        for status in ["COMPLETED", "FAILED"]:
            db.add(RemediationActionDB(id=f"act-{uuid.uuid4().hex[:8]}", cluster_id=cid, org_id=org_id, action_type="restart", pod_name="p0",
                                       namespace="default", status=status, queued_at=(now - timedelta(hours=1)).isoformat(), completed_at=now))
        db.commit()

        report = client.get("/api/v1/reports/fleet-summary").json()
        summary = report["executive_summary"]
        assert summary["incidents_resolved"] == 2
        assert summary["remediations_completed"] == 1  # not 2: one incident resolved without a completed remediation
        assert summary["remediation_success_rate_pct"] == 50.0
        rows = {r["cluster_id"]: r for r in report["clusters_breakdown"]}
        assert rows[offline_id]["incident_free_pct"] is None and rows[offline_id]["health_score"] is None
        assert summary["incident_free_pct"] == rows[cid]["incident_free_pct"]  # the offline cluster is not averaged in as 0

        card = client.get(f"/api/v1/scorecard/{cid}").json()
        assert card["incidents_resolved"] == 2 and card["incidents_active"] == 0
        assert card["mean_time_to_recover_minutes"] == 60.0
        assert 0 < card["incident_free_pct"] < 100

        md = client.get("/api/v1/reports/fleet-summary?format=markdown").text
        for claim in ["SLA Uptime", "Target: 99.90%", "Auto-Healed by AI", "Crashes Prevented", "Waste Prevented", "CIS Benchmark"]:
            assert claim not in md, claim
        assert "not an SLA" in md
    finally:
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).delete()
        db.query(ClusterDB).filter(ClusterDB.id.in_([cid, offline_id])).delete()
        db.commit()
        db.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_system_status_reports_real_version_and_readiness_without_auth():
    from app.main import APP_VERSION

    res = client.get("/api/v1/system/status")
    assert res.status_code == 200
    body = res.json()
    assert body["version"] == APP_VERSION
    assert body["ready"] is True and body["database"] == "healthy"
    assert set(body) == {"version", "ready", "database", "poller"}  # nothing beyond what /readyz and / already expose
