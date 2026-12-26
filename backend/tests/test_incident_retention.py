"""How long history is kept: CPU and memory 7 days; resolved incidents, their timelines and finished fixes 30 days,
which is what the reports cover."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.report_routes import REPORT_WINDOW_DAYS
from app.core.cache import response_cache
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB, TelemetrySnapshotDB
from app.main import app
from app.services import investigation_evidence
from app.services.metrics_trend import INCIDENT_RETENTION_DAYS, purge_expired_metrics
from tests.db_cleanup import ensure_orgs, purge_clusters
from tests.test_v4_clusters_pagination import _sign_in_as

client = TestClient(app)
NOW = datetime.now(timezone.utc)


def ago(days):
    return NOW - timedelta(days=days)


@pytest.fixture
def fleet():
    """A cluster in an organization of its own; makes rows for it by name, and says which are left."""
    org = f"org-keep-{uuid.uuid4().hex[:8]}"
    cluster = f"c-keep-{uuid.uuid4().hex[:8]}"
    overrides = dict(app.dependency_overrides)
    with SessionLocal() as db:
        ensure_orgs(db, org)
        db.add(ClusterDB(id=cluster, org_id=org, name="Keep", connection_mode="agent-push", overall_status="Healthy", is_mock=False, created_at=ago(90)))
        db.commit()

    class Fleet:
        org_id, cluster_id = org, cluster

        def add(self, *rows):
            with SessionLocal() as db:
                for model, name, values in rows:
                    db.add(model(id=f"{cluster}-{name}", cluster_id=cluster, org_id=org, **values))
                    db.flush()
                db.commit()

        def left(self, model):
            with SessionLocal() as db:
                return {row.id.removeprefix(f"{cluster}-") for row in db.query(model).filter(model.cluster_id == cluster)}

    yield Fleet()
    app.dependency_overrides.clear()
    app.dependency_overrides.update(overrides)
    response_cache.clear()
    with SessionLocal() as db:
        purge_clusters(db, cluster)


def incident(name, resolved, created=None):
    status = "ACTIVE" if resolved is None else "RESOLVED"
    return IncidentDB, name, {
        "cluster_name": "Keep", "issue_type": "OOMKilled", "status": status, "resolved_at": resolved and ago(resolved),
        "created_at": ago(created if created is not None else resolved + 0.1),
    }


def event(name, days, of=None):
    return IncidentEventDB, name, {"event_type": "DETECTED", "ts": ago(days), "incident_id": of}


def fix(name, queued, completed=None, status="COMPLETED"):
    return RemediationActionDB, name, {
        "action_type": "restart", "pod_name": "api", "status": status, "queued_at": ago(queued), "completed_at": completed and ago(completed),
    }


def snapshot(name, days):
    return TelemetrySnapshotDB, name, {"ts": ago(days), "nodes": 1, "pods_total": 1, "issues_count": 0}


@pytest.mark.parametrize("scoped", [True, False], ids=["an admin's clean-up", "the worker's clean-up"])
def test_each_kind_of_history_is_kept_for_its_own_time(fleet, scoped):
    fleet.add(
        snapshot("cpu-6", 6), snapshot("cpu-8", 8),
        incident("ended-29", 29), incident("ended-31", 31), incident("open", None, created=60),
        event("of-29", 29, f"{fleet.cluster_id}-ended-29"), event("old", 31),
        # Written after its incident ended: goes with it, or the incident couldn't be deleted.
        event("late-of-31", 2, f"{fleet.cluster_id}-ended-31"),
        fix("fixed-29", 29.1, 29), fix("fixed-31", 31.1, 31), fix("waited", 32, 28), fix("rejected", 31, status="REJECTED"),
        fix("waiting", 40, status="PENDING_APPROVAL"),
    )
    with SessionLocal() as db:
        purged = purge_expired_metrics(db, org_id=fleet.org_id if scoped else None)
    assert fleet.left(TelemetrySnapshotDB) == {"cpu-6"}
    assert fleet.left(IncidentDB) == {"ended-29", "open"}
    assert fleet.left(IncidentEventDB) == {"of-29"}
    assert fleet.left(RemediationActionDB) == {"fixed-29", "waited", "waiting"}
    assert purged == 6 if scoped else purged >= 6  # the worker's also covers what other tests left behind


def test_the_report_says_the_same_after_the_clean_up(fleet):
    fleet.add(incident("ended-10", 10), incident("ended-25", 25), fix("fixed-20", 20.1, 20), fix("waited", 31, 27))
    _sign_in_as(fleet.org_id, "admin")

    def report():
        response_cache.clear()
        answer = client.get("/api/v1/reports/fleet-summary").json()
        return answer["executive_summary"], answer["incidents_per_day"]

    before = report()
    assert (before[0]["incidents_resolved"], before[0]["remediations_completed"]) == (2, 2)
    cleaned = client.post("/api/v1/system/purge-metrics?days=7").json()
    assert (cleaned["purged_records"], cleaned["incident_retention_days"]) == (0, INCIDENT_RETENTION_DAYS)
    assert report() == before


@pytest.mark.parametrize(("days", "kept"), [(1, 30), (30, 30), (90, 90)])
def test_an_admin_can_keep_incidents_longer_but_not_shorter(fleet, days, kept):
    fleet.add(incident("inside", kept - 1), incident("outside", kept + 1), snapshot("cpu", days + 1))
    _sign_in_as(fleet.org_id, "admin")
    answer = client.post(f"/api/v1/system/purge-metrics?days={days}").json()
    assert (answer["retention_days"], answer["incident_retention_days"]) == (days, kept)
    assert fleet.left(IncidentDB) == {"inside"}
    assert fleet.left(TelemetrySnapshotDB) == set()


def test_only_an_admin_can_delete_old_data(fleet):
    fleet.add(incident("ended-31", 31))
    _sign_in_as(fleet.org_id, "operator")
    assert client.post("/api/v1/system/purge-metrics").status_code == 403
    assert fleet.left(IncidentDB) == {"ended-31"}


def test_incidents_are_kept_for_as_long_as_anything_looks_back():
    assert INCIDENT_RETENTION_DAYS >= REPORT_WINDOW_DAYS
    assert INCIDENT_RETENTION_DAYS >= investigation_evidence.HISTORY_DAYS
