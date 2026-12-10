"""Issue #75, item 17 part A: telemetry history at scale.

The history keeps at most one snapshot per cluster per TELEMETRY_SNAPSHOT_INTERVAL_SECONDS (the cluster row keeps every
push); the 24h chart covers 24 hours in 15-minute points; on PostgreSQL the history is partitioned by UTC day, the
worker makes the coming days' partitions and retention drops whole days. The PostgreSQL tests skip on SQLite.
"""

import asyncio
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import snapshot_partitions as sp
from app.db.database import SessionLocal, engine
from app.db.models import ClusterDB, TelemetrySnapshotDB
from app.main import app
from app.services import metrics_trend
from app.services.metrics_trend import generate_24h_metrics_trend, snapshot_interval_seconds
from app.services.poller import ClusterPollerService
from tests.db_cleanup import purge_clusters

client = TestClient(app)

POSTGRES = engine.dialect.name == "postgresql"
only_postgres = pytest.mark.skipif(not POSTGRES, reason="partitions exist on PostgreSQL only")


@pytest.fixture
def cluster():
    reg = client.post("/api/v1/clusters", json={"name": f"item17a-{uuid.uuid4().hex[:6]}", "is_mock": True})
    assert reg.status_code == 200, reg.text
    data = reg.json()
    with SessionLocal() as db:
        org = db.query(ClusterDB).filter(ClusterDB.id == data["cluster_id"]).first().org_id
    yield {"id": data["cluster_id"], "token": data["agent_token"], "org": org}
    with SessionLocal() as db:
        db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == data["cluster_id"]).delete()
        db.commit()
        purge_clusters(db, data["cluster_id"])


def _push(cluster, pods=5):
    payload = {
        "cluster_id": cluster["id"],
        "cluster_name": "item17a",
        "total_nodes": 1,
        "ready_nodes": 1,
        "total_pods": pods,
        "problematic_pods_count": 0,
        "issues": [],
    }
    res = client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": cluster["token"]})
    assert res.status_code == 200, res.text


def _snapshots(cluster_id):
    with SessionLocal() as db:
        return db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == cluster_id).order_by(TelemetrySnapshotDB.ts).all()


def _total_pods(cluster_id):
    with SessionLocal() as db:
        return db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first().total_pods


# --------------------------------------------------------------------------- one snapshot per interval


def test_pushes_within_the_interval_update_the_cluster_but_add_one_snapshot(cluster, monkeypatch):
    monkeypatch.delenv("TELEMETRY_SNAPSHOT_INTERVAL_SECONDS", raising=False)
    _push(cluster, pods=5)
    _push(cluster, pods=7)
    _push(cluster, pods=9)
    assert _total_pods(cluster["id"]) == 9  # the cluster row has the latest push
    snaps = _snapshots(cluster["id"])
    assert [s.pods_total for s in snaps] == [5]


def test_a_push_after_the_interval_adds_a_snapshot(cluster, monkeypatch):
    monkeypatch.delenv("TELEMETRY_SNAPSHOT_INTERVAL_SECONDS", raising=False)
    _push(cluster, pods=5)
    with SessionLocal() as db:
        snap = db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == cluster["id"]).one()
        # Moved back past the interval; on PostgreSQL the row moves to another partition, which an UPDATE does.
        snap.ts = datetime.now(timezone.utc) - timedelta(seconds=61)
        db.commit()
    _push(cluster, pods=7)
    assert [s.pods_total for s in _snapshots(cluster["id"])] == [5, 7]


def test_an_interval_of_zero_records_every_push(cluster, monkeypatch):
    monkeypatch.setenv("TELEMETRY_SNAPSHOT_INTERVAL_SECONDS", "0")
    _push(cluster, pods=5)
    _push(cluster, pods=7)
    assert [s.pods_total for s in _snapshots(cluster["id"])] == [5, 7]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("", 60), ("120", 120), ("0", 0), ("-5", 60), ("soon", 60)],
)
def test_the_snapshot_interval_setting(monkeypatch, raw, expected):
    monkeypatch.setenv("TELEMETRY_SNAPSHOT_INTERVAL_SECONDS", raw)
    assert snapshot_interval_seconds() == expected


# --------------------------------------------------------------------------- the 24h chart covers 24 hours


def _add_snapshots(cluster, rows):
    with SessionLocal() as db:
        for ts, cpu, pods in rows:
            db.add(TelemetrySnapshotDB(cluster_id=cluster["id"], org_id=cluster["org"], ts=ts, nodes=1, pods_total=pods, issues_count=0, cpu_used=cpu, mem_used=None))
        db.commit()


def test_the_24h_chart_spans_the_whole_day(cluster):
    now = datetime.now(timezone.utc)
    # One snapshot a minute for 24 hours: 1440 rows. The chart used to keep the last 96 rows, the last 96 minutes.
    _add_snapshots(cluster, [(now - timedelta(minutes=m, seconds=5), 10.0, 3) for m in range(1440)])
    with SessionLocal() as db:
        trend = generate_24h_metrics_trend(cluster["id"], db=db)
    points = trend["points"]
    assert 90 <= len(points) <= 96
    first = datetime.fromisoformat(points[0]["ts"].replace("Z", "+00:00"))
    last = datetime.fromisoformat(points[-1]["ts"].replace("Z", "+00:00"))
    assert now - first > timedelta(hours=23)
    assert now - last < timedelta(minutes=2)


def test_a_point_averages_measured_usage_and_takes_the_latest_counts(cluster):
    now = datetime.now(timezone.utc)
    _add_snapshots(
        cluster,
        [
            (now - timedelta(minutes=3), 10.0, 4),
            (now - timedelta(minutes=2), None, 5),  # not measured: left out of the average
            (now - timedelta(minutes=1), 30.0, 6),
        ],
    )
    with SessionLocal() as db:
        points = generate_24h_metrics_trend(cluster["id"], db=db)["points"]
    assert len(points) in (1, 2)  # the three can straddle a 15-minute boundary
    if len(points) == 1:
        assert points[0]["cpu_usage_pct"] == 20.0
    assert points[-1]["active_pods"] == 6


def test_unmeasured_usage_stays_unknown(cluster):
    _add_snapshots(cluster, [(datetime.now(timezone.utc) - timedelta(minutes=1), None, 4)])
    with SessionLocal() as db:
        points = generate_24h_metrics_trend(cluster["id"], db=db)["points"]
    assert (points[0]["cpu_usage_pct"], points[0]["memory_usage_pct"]) == (None, None)


# --------------------------------------------------------------------------- partition names and SQL


def test_partition_names_and_bounds():
    assert sp.partition_name(date(2026, 12, 10)) == "telemetry_snapshots_p20261210"
    assert sp.partition_day("telemetry_snapshots_p20261210") == date(2026, 12, 10)
    assert sp.partition_day("telemetry_snapshots_p20261399") is None
    assert sp.partition_day("telemetry_snapshots") is None
    assert sp.is_partition_table_name("telemetry_snapshots_p20261210")
    assert sp.is_partition_table_name("telemetry_snapshots_default")
    assert not sp.is_partition_table_name("telemetry_snapshots")
    assert not sp.is_partition_table_name("telemetry_snapshots_p2026")
    assert not sp.is_partition_table_name(None)
    sql = sp.create_day_partition_sql(date(2026, 12, 31))
    assert "FROM ('2026-12-31T00:00:00+00:00') TO ('2027-01-01T00:00:00+00:00')" in sql


def test_every_migration_revision_fits_alembic_version():
    # alembic_version.version_num is VARCHAR(32) on PostgreSQL: a longer ID fails only there.
    versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    for path in versions.glob("*.py"):
        match = re.search(r"""^revision: str = ["']([^"']+)["']""", path.read_text(encoding="utf-8"), re.M)
        assert match, path.name
        assert len(match.group(1)) <= 32, path.name


@pytest.mark.skipif(POSTGRES, reason="SQLite behaviour")
def test_partition_maintenance_does_nothing_on_sqlite():
    with engine.begin() as conn:
        assert sp.ensure_partitions(conn) == []
        assert sp.drop_expired_partitions(conn, datetime.now(timezone.utc)) == 0


def test_the_worker_schedules_partition_maintenance():
    poller = ClusterPollerService(poll_interval_seconds=60)

    async def scheduled():
        poller.start()
        try:
            job = poller.scheduler.get_job("snapshot_partitions")
            return job.trigger.interval.total_seconds()
        finally:
            poller.stop()

    assert asyncio.run(scheduled()) == 3600
    created = asyncio.run(poller.snapshot_partitions_job())
    assert isinstance(created, list)
    if not POSTGRES:
        assert created == []


# --------------------------------------------------------------------------- PostgreSQL partitions

PAST = date(2001, 1, 1)  # before any row other tests write: dropping days before a 2001 cutoff touches only these


def _drop_partitions(names):
    with engine.begin() as conn:
        for name in names:
            conn.execute(text(f'DROP TABLE IF EXISTS "{name}"'))


def _partition_of(snapshot_id):
    with engine.connect() as conn:
        return conn.execute(text("SELECT tableoid::regclass::text FROM telemetry_snapshots WHERE id = :i"), {"i": snapshot_id}).scalar()


@only_postgres
def test_postgres_table_is_partitioned_with_a_default():
    with engine.connect() as conn:
        assert sp.is_partitioned(conn)
        assert sp.DEFAULT_PARTITION in sp.existing_partitions(conn)


@only_postgres
def test_postgres_days_get_their_partition_and_expired_days_are_dropped(cluster):
    names = [sp.partition_name(PAST + timedelta(days=n)) for n in range(3)]
    try:
        with engine.begin() as conn:
            created = sp.ensure_partitions(conn, today=PAST, days_ahead=2)
        assert set(names) <= set(created)
        with engine.begin() as conn:
            assert sp.ensure_partitions(conn, today=PAST, days_ahead=2) == []  # already there

        ids = []
        with SessionLocal() as db:
            for n in range(3):
                snap = TelemetrySnapshotDB(cluster_id=cluster["id"], org_id=cluster["org"], ts=datetime(2001, 1, 1 + n, 12, tzinfo=timezone.utc), nodes=1, pods_total=1, issues_count=0)
                db.add(snap)
                db.flush()
                ids.append(snap.id)
            db.commit()
        assert [_partition_of(i) for i in ids] == names

        with engine.begin() as conn:
            rows = sp.drop_expired_partitions(conn, datetime(2001, 1, 3, tzinfo=timezone.utc))
        assert rows == 2  # Jan 1 and Jan 2 ended before the cutoff; Jan 3 hasn't
        with engine.connect() as conn:
            left = set(sp.existing_partitions(conn))
        assert names[0] not in left and names[1] not in left and names[2] in left
        assert [_partition_of(i) for i in ids] == [None, None, names[2]]
    finally:
        _drop_partitions(names)


@only_postgres
def test_postgres_a_day_already_in_the_default_partition_stays_there(cluster):
    day = date(2032, 2, 1)
    with SessionLocal() as db:
        snap = TelemetrySnapshotDB(cluster_id=cluster["id"], org_id=cluster["org"], ts=datetime(2032, 2, 1, 6, tzinfo=timezone.utc), nodes=1, pods_total=1, issues_count=0)
        db.add(snap)
        db.commit()
        snap_id = snap.id
    try:
        with engine.begin() as conn:
            created = sp.ensure_partitions(conn, today=day, days_ahead=0)
        assert created == []  # PostgreSQL refuses while the default holds the day's rows; logged, not raised
        assert _partition_of(snap_id) == sp.DEFAULT_PARTITION
    finally:
        _drop_partitions([sp.partition_name(day)])


@only_postgres
def test_postgres_purge_drops_whole_days_and_deletes_the_rest(cluster, monkeypatch):
    names = [sp.partition_name(PAST + timedelta(days=n)) for n in range(2)]
    try:
        with engine.begin() as conn:
            sp.ensure_partitions(conn, today=PAST, days_ahead=1)
        with SessionLocal() as db:
            for n in range(2):
                db.add(TelemetrySnapshotDB(cluster_id=cluster["id"], org_id=cluster["org"], ts=datetime(2001, 1, 1 + n, 12, tzinfo=timezone.utc), nodes=1, pods_total=1, issues_count=0))
            db.commit()
        # Retention as seen on 2001-01-09 with 7 days kept: the cutoff is Jan 2 at 12:00 + a minute.
        monkeypatch.setattr(metrics_trend, "utc_now", lambda: datetime(2001, 1, 9, 12, 1, tzinfo=timezone.utc))
        with SessionLocal() as db:
            purged = metrics_trend.purge_expired_metrics(db, retention_days=7)
        assert purged >= 2
        with engine.connect() as conn:
            left = set(sp.existing_partitions(conn))
        assert names[0] not in left  # the whole day was dropped
        assert names[1] in left  # the cutoff falls in this day: its old row was deleted instead
        assert _snapshots(cluster["id"]) == []
    finally:
        _drop_partitions(names)
