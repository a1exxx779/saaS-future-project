"""Regression tests for PR E (#68): safe image defaults, DB-level append-only audit_logs, signed chain-head
anchors, benchmark audit cleanup, and honest terminal wording."""

from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.security import DEFAULT_DEV_SECRET, create_access_token, get_password_hash, validate_jwt_secret_config
from app.db.audit_guard import (
    audit_append_only_guards_installed,
    audit_maintenance_window,
    purge_audit_logs_for_orgs,
)
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, UserDB
from app.main import app
from app.services.audit import backfill_audit_hash_chain, record_audit_event, verify_org_audit_chain
from app.services.audit_anchor import build_all_audit_anchors, build_audit_anchor, verify_audit_anchor
from tests.db_cleanup import ensure_orgs

ROOT = Path(__file__).resolve().parents[2]
STRONG = "s3cure-random-secret-value-0123456789abcdef"


def _new_org(prefix: str = "org-pre") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _seed_chain(db, org_id: str, n: int) -> list[AuditLogDB]:
    ensure_orgs(db, org_id)
    rows = []
    for i in range(n):
        row = record_audit_event(db, action=f"TEST_EVENT_{i}", org_id=org_id, actor_id="usr-x", target=f"t{i}")
        assert row is not None
        rows.append(row)
    return rows


# --- E-1: image and secret defaults ---------------------------------------------------------------------------


def test_backend_image_defaults_to_production():
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "ENVIRONMENT=production" in dockerfile


@pytest.mark.parametrize(
    "secret",
    [None, "", DEFAULT_DEV_SECRET, "replace-with-random-64-char-jwt-secret", "too-short-secret"],
)
def test_jwt_secret_rejected_outside_development(secret):
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_jwt_secret_config("production", secret)


def test_jwt_secret_accepted_when_strong_or_in_development():
    validate_jwt_secret_config("production", STRONG)
    validate_jwt_secret_config("development", None)
    validate_jwt_secret_config("local", DEFAULT_DEV_SECRET)


def test_enc_key_placeholder_rejected_in_production(monkeypatch):
    from app.core import crypto

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", STRONG)
    monkeypatch.setenv("ZELQORA_ENC_KEY", "replace-with-distinct-random-64-char-enc-secret")
    with pytest.raises(RuntimeError, match="placeholder"):
        crypto._validate_prod_enc_config()
    monkeypatch.setenv("ZELQORA_ENC_KEY", "short")
    with pytest.raises(RuntimeError, match="shorter than"):
        crypto._validate_prod_enc_config()
    monkeypatch.setenv("ZELQORA_ENC_KEY", "another-" + STRONG)
    crypto._validate_prod_enc_config()


def test_env_example_placeholders_would_not_boot_production():
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    jwt_line = next(line for line in env_example.splitlines() if line.startswith("JWT_SECRET_KEY="))
    with pytest.raises(RuntimeError):
        validate_jwt_secret_config("production", jwt_line.split("=", 1)[1])


# --- E-2: database-level append-only guard --------------------------------------------------------------------


def test_triggers_installed_on_test_database():
    db = SessionLocal()
    try:
        assert audit_append_only_guards_installed(db.connection())
    finally:
        db.close()


def test_raw_sql_update_delete_and_bulk_delete_are_rejected_by_database():
    org_id = _new_org()
    db = SessionLocal()
    try:
        e1, e2 = _seed_chain(db, org_id, 2)
        for stmt, params in [
            ("UPDATE audit_logs SET details = 'x' WHERE id = :id", {"id": e1.id}),
            ("UPDATE audit_logs SET entry_hash = 'forged' WHERE id = :id", {"id": e2.id}),
            ("DELETE FROM audit_logs WHERE id = :id", {"id": e2.id}),
        ]:
            with pytest.raises(Exception, match="append-only"):
                db.execute(text(stmt), params)
            db.rollback()

        # Bulk ORM delete skips the ORM before_delete hook; the trigger still stops it.
        with pytest.raises(Exception, match="append-only"):
            db.query(AuditLogDB).filter(AuditLogDB.org_id == org_id).delete(synchronize_session=False)
        db.rollback()

        assert verify_org_audit_chain(db, org_id)["verified_records"] == 2
    finally:
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.close()


def test_legacy_backfill_update_is_still_allowed():
    org_id = _new_org("org-legacy")
    db = SessionLocal()
    ensure_orgs(db, org_id)
    try:
        db.execute(
            text(
                "INSERT INTO audit_logs (id, org_id, action, result, prev_hash, created_at) "
                "VALUES (:id, :org, 'LEGACY', 'SUCCESS', 'GENESIS', '2026-01-01 00:00:00.000000')"
            ),
            {"id": f"aud-leg-{uuid.uuid4().hex[:6]}", "org": org_id},
        )
        db.commit()
        assert backfill_audit_hash_chain(db, org_id=org_id) == 1
        assert verify_org_audit_chain(db, org_id)["valid"] is True
        # Once hashed, the row is frozen like any other.
        with pytest.raises(Exception, match="append-only"):
            db.execute(text("UPDATE audit_logs SET entry_hash = NULL WHERE org_id = :o"), {"o": org_id})
        db.rollback()
    finally:
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.close()


def test_postgres_trigger_ddl_has_no_bind_marker_characters():
    from app.db.audit_guard import _PG_INSTALL

    # psycopg2 treats '%' as a bind marker when SQLAlchemy passes an (empty) parameter tuple.
    assert not any("%" in stmt for stmt in _PG_INSTALL)
    assert any("BEFORE TRUNCATE" in stmt for stmt in _PG_INSTALL)


def test_maintenance_window_restores_triggers_even_when_block_fails():
    db = SessionLocal()
    try:
        with pytest.raises(RuntimeError, match="boom"):
            with audit_maintenance_window(db, reason="test failure path"):
                raise RuntimeError("boom")
        assert audit_append_only_guards_installed(db.connection())
        with pytest.raises(ValueError):
            with audit_maintenance_window(db, reason=" "):
                pass
    finally:
        db.close()


def test_alembic_head_installs_append_only_triggers(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    db_url = f"sqlite:///{(tmp_path / 'mig011.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    try:
        with engine.connect() as conn:
            assert audit_append_only_guards_installed(conn)
        db = sessionmaker(bind=engine)()
        try:
            ensure_orgs(db, "org-mig11")  # as every entry has one: this engine doesn't enforce foreign keys
            row = record_audit_event(db, action="MIGRATED", org_id="org-mig11")
            assert row is not None
            with pytest.raises(Exception, match="append-only"):
                db.execute(text("DELETE FROM audit_logs"))
            db.rollback()
        finally:
            db.close()

        command.downgrade(cfg, "010_pre_p3_security_and_tenancy")
        with engine.connect() as conn:
            assert not audit_append_only_guards_installed(conn)
    finally:
        engine.dispose()


# --- E-3: signed chain-head anchors ---------------------------------------------------------------------------


def test_anchor_verifies_and_tolerates_later_appends():
    org_id = _new_org()
    db = SessionLocal()
    try:
        _seed_chain(db, org_id, 3)
        anchor = build_audit_anchor(db, org_id)
        assert anchor["chain_valid"] is True
        assert anchor["record_count"] == 3
        assert anchor["sig"].startswith("hmac-sha256:")

        ok = verify_audit_anchor(db, org_id, anchor)
        assert ok["valid"] is True, ok
        assert ok["records_since_anchor"] == 0

        _seed_chain(db, org_id, 2)
        later = verify_audit_anchor(db, org_id, anchor)
        assert later["valid"] is True, later
        assert later["records_since_anchor"] == 2
    finally:
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.close()


def test_anchor_detects_truncated_newest_entries():
    org_id = _new_org()
    db = SessionLocal()
    try:
        rows = _seed_chain(db, org_id, 4)
        anchor = build_audit_anchor(db, org_id)

        # Owner-level attacker removes the two newest entries. The shortened chain is still internally valid...
        with audit_maintenance_window(db, reason="test: simulate tail truncation"):
            db.execute(text("DELETE FROM audit_logs WHERE id IN (:a, :b)"), {"a": rows[2].id, "b": rows[3].id})
        db.expire_all()
        assert verify_org_audit_chain(db, org_id)["valid"] is True

        # ...but the externally held anchor catches it.
        res = verify_audit_anchor(db, org_id, anchor)
        assert res["valid"] is False
        assert res["reason"] == "ANCHOR_HEAD_MISSING"
    finally:
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.close()


def test_anchor_rejects_tampering_wrong_org_and_wrong_key(monkeypatch):
    org_id = _new_org()
    db = SessionLocal()
    try:
        _seed_chain(db, org_id, 2)
        anchor = build_audit_anchor(db, org_id)

        forged = dict(anchor, record_count=1)
        assert verify_audit_anchor(db, org_id, forged)["reason"] == "BAD_SIGNATURE"
        assert verify_audit_anchor(db, "org-someone-else", anchor)["reason"] == "ORG_MISMATCH"
        assert verify_audit_anchor(db, org_id, {"v": 99})["reason"] == "MALFORMED_ANCHOR"

        monkeypatch.setenv("AUDIT_ANCHOR_KEY", "rotated-" + STRONG)
        assert verify_audit_anchor(db, org_id, anchor)["reason"] == "UNKNOWN_SIGNING_KEY"
    finally:
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.close()


def test_anchor_endpoints_are_admin_scoped_and_round_trip():
    org_id = _new_org()
    db = SessionLocal()
    ensure_orgs(db, org_id)
    u_id = f"usr-{uuid.uuid4().hex[:8]}"
    db.add(
        UserDB(
            id=u_id,
            email=f"{u_id}@zelqora.test",
            hashed_password=get_password_hash("TestPass123!"),
            org_id=org_id,
            role="admin",
        )
    )
    db.commit()
    _seed_chain(db, org_id, 2)
    admin_tok = create_access_token({"sub": u_id, "email": f"{u_id}@zelqora.test", "org_id": org_id, "role": "admin"})

    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/audit-logs/anchor").status_code == 401
            res = client.get("/api/v1/audit-logs/anchor", headers={"Authorization": f"Bearer {admin_tok}"})
            assert res.status_code == 200
            anchor = res.json()
            assert anchor["org_id"] == org_id and anchor["record_count"] == 2

            ver = client.post(
                "/api/v1/audit-logs/verify-anchor",
                json=anchor,
                headers={"Authorization": f"Bearer {admin_tok}"},
            )
            assert ver.status_code == 200
            assert ver.json()["valid"] is True
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.query(UserDB).filter(UserDB.id == u_id).delete()
        db.commit()
        db.close()


def test_anchor_job_logs_and_delivers_to_webhook(monkeypatch):
    import app.services.audit_anchor as anchor_mod

    org_id = _new_org()
    db = SessionLocal()
    try:
        _seed_chain(db, org_id, 1)
        import logging

        captured: list[str] = []

        class _ListHandler(logging.Handler):
            def emit(self, record):
                captured.append(record.getMessage())

        anchor_logger = logging.getLogger("zelqora.audit.anchor")
        handler = _ListHandler(level=logging.INFO)
        prev_level = anchor_logger.level
        anchor_logger.addHandler(handler)
        anchor_logger.setLevel(logging.INFO)
        try:
            anchors = build_all_audit_anchors(db)
        finally:
            anchor_logger.removeHandler(handler)
            anchor_logger.setLevel(prev_level)
        assert any(a["org_id"] == org_id for a in anchors)
        assert any("AUDIT_ANCHOR" in m and org_id in m for m in captured)

        sent: dict = {}

        class _Resp:
            status_code = 204

        class _Client:
            async def post(self, url, json):
                sent["url"], sent["json"] = url, json
                return _Resp()

        @asynccontextmanager
        async def _fake_client(url, timeout=None):
            sent["validated_url"] = url
            yield _Client()

        import app.core.egress as egress

        monkeypatch.setattr(egress, "safe_async_http_client", _fake_client)
        monkeypatch.setenv("AUDIT_ANCHOR_WEBHOOK_URL", "https://anchors.example.com/zelqora")
        assert asyncio.run(anchor_mod.deliver_audit_anchors(anchors)) is True
        assert sent["json"]["type"] == "zelqora.audit_anchor"
        assert sent["url"] == "https://anchors.example.com/zelqora"

        monkeypatch.delenv("AUDIT_ANCHOR_WEBHOOK_URL")
        assert asyncio.run(anchor_mod.deliver_audit_anchors(anchors)) is False
    finally:
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.close()


def test_poller_schedules_anchor_job():
    from app.services.poller import ClusterPollerService

    svc = ClusterPollerService(poll_interval_seconds=15)
    assert svc.anchor_interval_minutes >= 1
    assert callable(svc.audit_anchor_job)


# --- E-4: benchmark keeps or deliberately purges its own audit rows -------------------------------------------


def test_benchmark_audit_purge_is_guarded(monkeypatch):
    import sys

    scripts_dir = ROOT / "backend" / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from benchmark_load import _purge_benchmark_audit_rows

    db = SessionLocal()
    try:
        monkeypatch.setenv("ENVIRONMENT", "production")
        with pytest.raises(RuntimeError, match="development/test"):
            _purge_benchmark_audit_rows(db, "org-bench-abc123")
        monkeypatch.setenv("ENVIRONMENT", "test")
        with pytest.raises(RuntimeError, match="non-benchmark org"):
            _purge_benchmark_audit_rows(db, "org-default")

        org_id = f"org-bench-{uuid.uuid4().hex[:6]}"
        _seed_chain(db, org_id, 1)
        _purge_benchmark_audit_rows(db, org_id)
        assert db.query(AuditLogDB).filter(AuditLogDB.org_id == org_id).count() == 0
        assert audit_append_only_guards_installed(db.connection())
    finally:
        db.close()

    script = (scripts_dir / "benchmark_load.py").read_text(encoding="utf-8")
    assert "DELETE FROM audit_logs" not in script


# --- E-5: terminal wording ------------------------------------------------------------------------------------


def test_terminal_no_longer_claims_a_pty():
    backend = (ROOT / "backend" / "app" / "api" / "terminal_routes.py").read_text(encoding="utf-8")
    frontend = (ROOT / "frontend" / "src" / "components" / "TerminalModal.tsx").read_text(encoding="utf-8")
    assert "Interactive PTY Cloud Shell" not in backend
    assert "Live PTY Connected" not in frontend
