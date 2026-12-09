"""Tests for P2-3: Tamper-evident hash-chained audit log, Alembic 009 migration, tenant backup export/import, and load benchmark."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.security import create_access_token, get_password_hash
from app.db.audit_guard import audit_maintenance_window, purge_audit_logs_for_orgs
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, IncidentDB, RemediationPolicyDB, UserDB
from app.main import app
from app.services.audit import GENESIS_HASH, record_audit_event, verify_org_audit_chain
from tests.db_cleanup import ensure_orgs


def _seed_admin(org_id: str) -> tuple[UserDB, str]:
    db = SessionLocal()
    ensure_orgs(db, org_id)
    u_id = f"usr-{uuid.uuid4().hex[:8]}"
    email = f"{u_id}@zelqora.test"
    try:
        user = UserDB(
            id=u_id,
            email=email,
            hashed_password=get_password_hash("TestPass123!"),
            full_name="P2-3 Admin",
            org_id=org_id,
            role="admin",
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        db.expunge(user)
    finally:
        db.close()
    tok = create_access_token({"sub": u_id, "email": email, "org_id": org_id, "role": "admin"})
    return user, tok


def test_audit_log_hash_chain_verification_and_immutability():
    org_id = f"org-chain-{uuid.uuid4().hex[:8]}"
    user, token = _seed_admin(org_id)

    db = SessionLocal()
    try:
        # Empty org chain starts at GENESIS
        empty_check = verify_org_audit_chain(db, org_id)
        assert empty_check["valid"] is True
        assert empty_check["total_records"] == 0
        assert empty_check["chain_head_hash"] == GENESIS_HASH

        # Append 3 sequential events
        e1 = record_audit_event(db, action="AUTH_LOGIN", org_id=org_id, actor_id=user.id, actor_email=user.email, target="session")
        e2 = record_audit_event(db, action="CLUSTER_REGISTER", org_id=org_id, actor_id=user.id, actor_email=user.email, target="cls-1")
        e3 = record_audit_event(db, action="POLICY_UPDATE", org_id=org_id, actor_id=user.id, actor_email=user.email, target="cls-1", details="mode=approve")

        assert e1 is not None and e2 is not None and e3 is not None
        assert e1.prev_hash == GENESIS_HASH
        assert e2.prev_hash == e1.entry_hash
        assert e3.prev_hash == e2.entry_hash

        # Verify chain via service and REST endpoint
        prev = dict(app.dependency_overrides)
        app.dependency_overrides.clear()
        try:
            with TestClient(app) as client:
                ver_res = client.get("/api/v1/audit-logs/verify", headers={"Authorization": f"Bearer {token}"})
                assert ver_res.status_code == 200
                ver_body = ver_res.json()
                assert ver_body["valid"] is True
                assert ver_body["total_records"] == 3
                assert ver_body["verified_records"] == 3
                assert ver_body["chain_head_hash"] == e3.entry_hash

                list_res = client.get("/api/v1/audit-logs", headers={"Authorization": f"Bearer {token}"})
                assert list_res.status_code == 200
                logs = list_res.json()["logs"]
                assert len(logs) == 3
                assert all(item.get("entry_hash") and item.get("prev_hash") for item in logs)
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(prev)

        # 1. ORM update on an AuditLogDB record is blocked by append-only event listener
        row_e2 = db.query(AuditLogDB).filter(AuditLogDB.id == e2.id).first()
        assert row_e2 is not None
        row_e2.details = "tampered via ORM"
        with pytest.raises(ValueError, match="append-only and immutable"):
            db.commit()
        db.rollback()

        # 2. ORM delete on an AuditLogDB record is blocked by append-only event listener
        row_e2 = db.query(AuditLogDB).filter(AuditLogDB.id == e2.id).first()
        db.delete(row_e2)
        with pytest.raises(ValueError, match="append-only and immutable"):
            db.commit()
        db.rollback()

        # 3. Direct raw-SQL tampering (simulating DB-level attacker modifying details) is caught by verify_org_audit_chain
        # 3a. The database itself now rejects raw-SQL UPDATE and DELETE (triggers from migration 011)
        with pytest.raises(Exception, match="append-only"):
            db.execute(text("UPDATE audit_logs SET details = 'evil_tamper' WHERE id = :id"), {"id": e2.id})
        db.rollback()
        with pytest.raises(Exception, match="append-only"):
            db.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": e2.id})
        db.rollback()

        # 3b. An attacker with table-owner rights can still lift the triggers; the hash chain must still catch it
        with audit_maintenance_window(db, reason="test: simulate owner-level tampering"):
            db.execute(text("UPDATE audit_logs SET details = 'evil_tamper' WHERE id = :id"), {"id": e2.id})
        db.expire_all()

        tamper_check = verify_org_audit_chain(db, org_id)
        assert tamper_check["valid"] is False
        assert tamper_check["reason"] == "ENTRY_HASH_MISMATCH"
        assert tamper_check["broken_at_id"] == e2.id

        # Restore original details, then simulate raw-SQL deletion of middle record e2 -> caught as CHAIN_LINK_BROKEN
        with audit_maintenance_window(db, reason="test: simulate owner-level deletion"):
            db.execute(text("UPDATE audit_logs SET details = NULL WHERE id = :id"), {"id": e2.id})
            db.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": e2.id})
        db.expire_all()

        gap_check = verify_org_audit_chain(db, org_id)
        assert gap_check["valid"] is False
        assert gap_check["reason"] == "CHAIN_LINK_BROKEN"
        assert gap_check["broken_at_id"] == e3.id
    finally:
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.query(UserDB).filter(UserDB.org_id == org_id).delete()
        db.commit()
        db.close()


def test_alembic_009_audit_hash_chain_migration_backfills_legacy_rows(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    db_file = tmp_path / "mig009.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "008_datetime_utc_columns")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit_logs (id, org_id, actor_id, actor_email, action, target, result, ip_address, details, created_at) "
                "VALUES ('aud-leg-1', 'org-mig', 'u1', 'u1@test.io', 'AUTH_LOGIN', 'session', 'SUCCESS', '127.0.0.1', 'd1', '2026-11-20T10:00:00Z'), "
                "       ('aud-leg-2', 'org-mig', 'u1', 'u1@test.io', 'CLUSTER_REGISTER', 'c1', 'SUCCESS', '127.0.0.1', 'd2', '2026-11-20T10:01:00Z')"
            )
        )

    command.upgrade(cfg, "head")

    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        ver = verify_org_audit_chain(db, "org-mig")
        assert ver["valid"] is True
        assert ver["total_records"] == 2
        assert ver["verified_records"] == 2
        assert ver["chain_head_hash"] not in (None, GENESIS_HASH)
    finally:
        db.close()
        engine.dispose()


def test_tenant_backup_export_and_import_roundtrip_and_cross_tenant_guard():
    org_a = f"org-exp-{uuid.uuid4().hex[:8]}"
    org_b = f"org-imp-{uuid.uuid4().hex[:8]}"
    _, tok_a = _seed_admin(org_a)
    _, tok_b = _seed_admin(org_b)

    c_id = f"cls-bkp-{uuid.uuid4().hex[:8]}"
    inc_id = f"inc-bkp-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        db.add(ClusterDB(id=c_id, name="backup-prod-eks", org_id=org_a, provider="AWS EKS", total_nodes=4, total_pods=32))
        db.add(RemediationPolicyDB(cluster_id=c_id, org_id=org_a, mode="approve", max_actions_per_hour=4))
        db.add(
            IncidentDB(
                id=inc_id,
                org_id=org_a,
                cluster_id=c_id,
                cluster_name="backup-prod-eks",
                issue_type="OOMKilled",
                namespace="payments",
                pod_name="pay-api-1",
                severity="CRITICAL",
                status="ACTIVE",
            )
        )
        db.commit()

        with TestClient(app) as client:
            # 1. Export bundle from Org A
            exp_res = client.get("/api/v1/system/export", headers={"Authorization": f"Bearer {tok_a}"})
            assert exp_res.status_code == 200
            bundle = exp_res.json()
            assert bundle["org_id"] == org_a
            assert bundle["counts"]["clusters"] == 1
            assert bundle["counts"]["policies"] == 1
            assert bundle["counts"]["incidents"] == 1

            # 2. Org B attempting to import Org A's live cluster ID while Org A still owns it -> 409 Conflict
            conflict_res = client.post(
                "/api/v1/system/import",
                headers={"Authorization": f"Bearer {tok_b}"},
                json=bundle,
            )
            assert conflict_res.status_code == 409

            # 3. Delete Org A's cluster/policy/incident (simulating accidental data loss), then restore via /api/v1/system/import
            db.query(IncidentDB).filter(IncidentDB.id == inc_id).delete()
            db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == c_id).delete()
            db.query(ClusterDB).filter(ClusterDB.id == c_id).delete()
            db.commit()

            imp_res = client.post(
                "/api/v1/system/import",
                headers={"Authorization": f"Bearer {tok_a}"},
                json=bundle,
            )
            assert imp_res.status_code == 200, imp_res.text
            imp_body = imp_res.json()
            assert imp_body["status"] == "RESTORED"
            assert imp_body["restored_counts"]["clusters"] == 1
            assert imp_body["restored_counts"]["policies"] == 1
            assert imp_body["restored_counts"]["incidents"] == 1

            # Verify restored data and unbroken audit chain
            restored_c = db.query(ClusterDB).filter(ClusterDB.id == c_id, ClusterDB.org_id == org_a).first()
            assert restored_c is not None and restored_c.name == "backup-prod-eks"
            chain_res = client.get("/api/v1/audit-logs/verify", headers={"Authorization": f"Bearer {tok_a}"})
            assert chain_res.status_code == 200 and chain_res.json()["valid"] is True
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        db.query(IncidentDB).filter(IncidentDB.id == inc_id).delete()
        db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == c_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == c_id).delete()
        purge_audit_logs_for_orgs(db, [org_a, org_b], reason="test cleanup")
        db.query(UserDB).filter(UserDB.org_id.in_([org_a, org_b])).delete()
        db.commit()
        db.close()


def test_load_benchmark_runner_executes_and_reports_percentiles():
    import sys

    backend_dir = str(Path(__file__).resolve().parents[1])
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    from scripts.benchmark_load import run_load_benchmark

    summary = run_load_benchmark(num_agents=4, pushes_per_agent=1)
    assert summary["agents"] == 4
    assert summary["errors"] == 0
    assert summary["telemetry_push_ms"]["count"] == 4
    assert summary["telemetry_push_ms"]["p95"] >= summary["telemetry_push_ms"]["p50"]
    assert summary["dashboard_and_audit_verify_ms"]["count"] >= 2
