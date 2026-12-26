"""UI item 11: the figures behind the Reports page's charts and comparisons, and nothing healthy where nothing is known."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB
from tests.test_v5_light_cluster_list import _get, _telemetry, client, org  # noqa: F401  (org is a fixture)

NOW = datetime.now(timezone.utc)
REPORT = "/reports/fleet-summary"


def _incident(cluster_id, org_id, created, resolved=None):
    with SessionLocal() as db:
        db.add(IncidentDB(
            id=f"inc-{uuid.uuid4().hex[:10]}", cluster_id=cluster_id, org_id=org_id, cluster_name="c", issue_type="OOMKilled", pod_name="p",
            status="RESOLVED" if resolved else "ACTIVE", created_at=created, resolved_at=resolved,
        ))
        db.commit()


def _set(cluster_id, **columns):
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.id == cluster_id).update(columns)
        db.commit()


@pytest.fixture
def cluster(org):  # noqa: F811
    yield org(name="prod")
    with SessionLocal() as db:
        db.query(IncidentDB).filter(IncidentDB.org_id == org.org_id).delete()
        db.commit()


def test_incidents_are_counted_on_the_day_they_were_detected_and_ended(org, cluster):  # noqa: F811
    _set(cluster, created_at=NOW - timedelta(days=90))
    _incident(cluster, org.org_id, NOW - timedelta(days=3), NOW - timedelta(days=1))
    _incident(cluster, org.org_id, NOW - timedelta(days=3))
    _incident(cluster, org.org_id, NOW - timedelta(days=60), NOW - timedelta(days=50))  # before the 30 days
    days = _get(REPORT)["incidents_per_day"]
    assert len(days) == 30 and days == sorted(days, key=lambda d: d["date"])
    assert days[-1]["date"] == NOW.date().isoformat() or days[-2]["date"] == NOW.date().isoformat()  # midnight may pass meanwhile
    by_date = {d["date"]: (d["detected"], d["resolved"]) for d in days}
    assert by_date[(NOW - timedelta(days=3)).date().isoformat()] == (2, 0)
    assert by_date[(NOW - timedelta(days=1)).date().isoformat()] == (0, 1)
    assert sum(d["detected"] for d in days) == 2 and sum(d["resolved"] for d in days) == 1


def test_a_day_before_the_first_cluster_has_no_count_rather_than_zero(cluster):
    _set(cluster, created_at=NOW - timedelta(days=5))
    days = _get(REPORT)["incidents_per_day"]
    first = (NOW - timedelta(days=5)).date().isoformat()
    assert all((d["detected"] is None) == (d["date"] < first) == (d["resolved"] is None) for d in days)
    assert any(d["detected"] == 0 for d in days)


@pytest.mark.parametrize("columns", [
    {"raw_telemetry_json": None, "last_telemetry_pushed_at": None, "overall_status": "Healthy", "problematic_pods_count": 0},  # never reported
    {"overall_status": "Unreachable"},
    {"overall_status": "Offline"},
])
def test_a_cluster_without_current_data_gets_no_score(cluster, columns):
    _set(cluster, **columns)
    report = _get(REPORT)
    [row] = report["clusters_breakdown"]
    assert row["health_score"] is None and row["incident_free_pct"] is None
    assert report["executive_summary"]["incident_free_pct"] is None


def test_no_idle_cost_is_told_apart_from_nothing_measured(org):  # noqa: F811
    ns = {"namespace": "shop", "cpu_request_cores": 4, "memory_request_mb": 512}
    org(_telemetry(namespaces=[{**ns, "cpu_usage_cores": None, "memory_usage_mb": None}]), name="blind")
    [row] = _get(REPORT)["clusters_breakdown"]
    assert (row["idle_cost_measured"], row["idle_cost_detected_usd"], row["idle_cost_unmeasured_namespaces"]) == (False, 0, 1)
    markdown = client.get(f"/api/v1{REPORT}?format=markdown").text
    assert "(estimate)**: **Not measured**" in markdown and "$0.00" not in markdown

    org(_telemetry(namespaces=[{**ns, "cpu_usage_cores": 3.5, "memory_usage_mb": 400}]), name="busy")
    rows = {r["cluster_name"]: r for r in _get(REPORT)["clusters_breakdown"]}
    assert (rows["busy"]["idle_cost_measured"], rows["busy"]["idle_cost_detected_usd"]) == (True, 0)
    costs = _get("/cost-radar")
    assert costs["measured_namespaces"] == 1 and len(costs["unmeasured_namespaces"]) == 1


def test_each_finding_says_how_much_is_requested_and_used(org):  # noqa: F811
    telemetry = _telemetry(namespaces=[{"namespace": "shop", "cpu_request_cores": 8, "cpu_usage_cores": 1, "memory_request_mb": 8192, "memory_usage_mb": 1024}])
    telemetry["pvcs"] = [{"name": "old-data", "namespace": "shop", "phase": "Bound", "capacity_gb": 50, "is_orphaned": True}]
    cid = org(telemetry, name="prod")
    leaks = {leak["kind"]: leak for leak in _get("/cost-radar")["leaks"]}
    assert {k: (v["requested"], v["used"]) for k, v in leaks.items()} == {"cpu": (8, 1), "memory": (8192, 1024), "storage": (50, None)}
    assert {leak["cluster_id"] for leak in leaks.values()} == {cid}
    assert "check that nobody needs it first" in leaks["storage"]["recommendation"]
