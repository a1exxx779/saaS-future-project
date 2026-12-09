import pytest
from sqlalchemy.exc import IntegrityError

from app.db.database import (
    SessionLocal,
    get_engine_kwargs,
    init_db,
    normalize_database_url,
)
from app.db.models import ClusterDB, IncidentDB
from tests.db_cleanup import purge_clusters


@pytest.fixture(autouse=True)
def setup_db():
    init_db()


def test_database_url_normalization():
    # Test empty or None input
    assert normalize_database_url("") == "sqlite:///./k8s_pulse.db"
    assert normalize_database_url(None) == "sqlite:///./k8s_pulse.db"

    # Test legacy Heroku / Render / Supabase postgres:// URL normalization
    legacy_url = "postgres://sre_user:secret_pass@aws-rds.amazonaws.com:5432/zelqora_prod"
    expected_url = "postgresql://sre_user:secret_pass@aws-rds.amazonaws.com:5432/zelqora_prod"
    assert normalize_database_url(legacy_url) == expected_url

    # Test asyncpg dialect normalization
    async_url = "postgresql+asyncpg://user:pass@localhost:5432/db"
    assert normalize_database_url(async_url) == "postgresql://user:pass@localhost:5432/db"

    # Test standard SQLite URL unchanged
    sqlite_url = "sqlite:///./custom.db"
    assert normalize_database_url(sqlite_url) == sqlite_url


def test_get_engine_kwargs_postgres_vs_sqlite():
    # Test SQLite configuration
    sqlite_kwargs = get_engine_kwargs("sqlite:///./k8s_pulse.db")
    assert "connect_args" in sqlite_kwargs
    assert sqlite_kwargs["connect_args"]["check_same_thread"] is False
    assert sqlite_kwargs["pool_pre_ping"] is True

    # Test PostgreSQL enterprise pooling configuration
    pg_kwargs = get_engine_kwargs("postgresql://sre:pass@localhost:5432/zelqora")
    assert pg_kwargs["pool_size"] == 20
    assert pg_kwargs["max_overflow"] == 30
    assert pg_kwargs["pool_recycle"] == 1800
    assert pg_kwargs["pool_pre_ping"] is True


def test_cluster_db_persistence():
    db = SessionLocal()
    try:
        test_cluster = ClusterDB(
            org_id="org-default",
            id="test-cluster-99",
            name="Test Local Cluster",
            provider="Kind",
            is_mock=True,
            overall_status="Healthy",
        )
        db.add(test_cluster)
        db.commit()

        retrieved = db.query(ClusterDB).filter(ClusterDB.id == "test-cluster-99").first()
        assert retrieved is not None
        assert retrieved.name == "Test Local Cluster"
        assert retrieved.provider == "Kind"

        # Cleanup
        db.delete(retrieved)
        db.commit()
    finally:
        db.close()


def test_incident_record_creation():
    db = SessionLocal()
    db.add(ClusterDB(id="cluster-inc-test", name="Production AKS", org_id="org-default"))
    db.commit()
    try:
        inc = IncidentDB(
            org_id="org-default",
            id="inc-test-01",
            cluster_id="cluster-inc-test",
            cluster_name="Production AKS",
            issue_type="CrashLoopBackOff",
            namespace="finance",
            pod_name="failing-pod-x",
            severity="CRITICAL",
            message="Exit code 137 OOMKilled",
            status="ACTIVE",
        )
        db.add(inc)
        db.commit()

        retrieved = db.query(IncidentDB).filter(IncidentDB.id == "inc-test-01").first()
        assert retrieved is not None
        assert retrieved.status == "ACTIVE"
        assert retrieved.issue_type == "CrashLoopBackOff"
    finally:
        purge_clusters(db, "cluster-inc-test")
        db.close()


def test_foreign_keys_are_enforced_on_every_database():
    # SQLite ignores foreign keys unless each connection turns them on; PostgreSQL always checks them.
    db = SessionLocal()
    try:
        db.add(IncidentDB(org_id="org-default", id="inc-orphan", cluster_id="no-such-cluster", cluster_name="x", issue_type="Error"))
        with pytest.raises(IntegrityError):
            db.commit()
    finally:
        db.rollback()
        db.close()
