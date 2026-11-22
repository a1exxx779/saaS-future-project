"""Tests for P1-4: DateTime(timezone=True) columns, UTC normalization, and Alembic 008 migration."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.time_utils import format_utc_display, format_utc_iso, parse_utc_datetime, utc_now
from app.db.database import Base, SessionLocal, init_db
from app.db.models import ClusterDB, IncidentDB, TelemetrySnapshotDB, UserDB
from app.services.metrics_trend import generate_24h_metrics_trend, purge_expired_metrics


def test_time_utils_parsing_and_formatting():
    # Legacy 'UTC' string
    dt1 = parse_utc_datetime("2026-11-15 14:30:00 UTC")
    assert dt1 == datetime(2026, 11, 15, 14, 30, 0, tzinfo=timezone.utc)

    # ISO-8601 with offset converts to UTC
    dt2 = parse_utc_datetime("2026-11-15T16:30:00+02:00")
    assert dt2 == datetime(2026, 11, 15, 14, 30, 0, tzinfo=timezone.utc)
    assert format_utc_iso(dt2) == "2026-11-15T14:30:00Z"
    assert format_utc_display(dt2) == "2026-11-15 14:30:00 UTC"

    # Naive datetime assumes UTC
    naive = datetime(2026, 11, 15, 12, 0, 0)
    dt3 = parse_utc_datetime(naive)
    assert dt3.tzinfo == timezone.utc


def test_utc_datetime_column_roundtrip_and_metrics_trend():
    init_db()
    db = SessionLocal()
    cid = "c-p1-4-utc-test"
    try:
        db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == cid).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()

        now = utc_now()
        old = now - timedelta(days=10)
        cluster = ClusterDB(
            id=cid,
            org_id="org-default",
            name="UTC Test Cluster",
            last_telemetry_pushed_at=now,
        )
        db.add(cluster)
        db.add(
            TelemetrySnapshotDB(
                cluster_id=cid,
                org_id="org-default",
                ts=now - timedelta(hours=1),
                nodes=2,
                pods_total=10,
                cpu_used=42.0,
                mem_used=55.0,
            )
        )
        db.add(
            TelemetrySnapshotDB(
                cluster_id=cid,
                org_id="org-default",
                ts=old,
                nodes=2,
                pods_total=10,
                cpu_used=10.0,
                mem_used=20.0,
            )
        )
        db.add(
            IncidentDB(
                cluster_id=cid,
                org_id="org-default",
                cluster_name="UTC Test Cluster",
                issue_type="CrashLoopBackOff",
                status="RESOLVED",
                created_at=old,
                resolved_at=old + timedelta(minutes=5),
            )
        )
        db.commit()

        db.expire_all()
        loaded = db.query(ClusterDB).filter(ClusterDB.id == cid).first()
        assert loaded is not None
        assert isinstance(loaded.last_telemetry_pushed_at, datetime)
        assert loaded.last_telemetry_pushed_at.tzinfo == timezone.utc

        trend = generate_24h_metrics_trend(cid, db=db)
        assert trend["source"] == "telemetry_snapshots"
        assert len(trend["points"]) == 1
        assert trend["points"][0]["ts"].endswith("Z")

        purged = purge_expired_metrics(db, retention_days=7, org_id="org-default")
        assert purged >= 2
    finally:
        db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == cid).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()
        db.close()


def test_alembic_008_migration_on_sqlite(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    db_file = tmp_path / "mig008.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    # Upgrade to 007 first, insert legacy string timestamps, then upgrade to 008
    command.upgrade(cfg, "007_integration_configs")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, hashed_password, org_id, role, is_active, created_at) "
                "VALUES ('u-mig', 'mig@example.com', 'hash', 'org-default', 'admin', 1, '2026-11-15 10:00:00 UTC')"
            )
        )

    command.upgrade(cfg, "head")

    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        user = db.query(UserDB).filter(UserDB.id == "u-mig").first()
        assert user is not None
        assert isinstance(user.created_at, datetime)
        assert user.created_at == datetime(2026, 11, 15, 10, 0, 0, tzinfo=timezone.utc)
    finally:
        db.close()
        engine.dispose()
        Base.metadata.bind = None
