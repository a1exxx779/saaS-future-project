"""Roadmap item 4: organizations are real rows, every tenant row points at one, nothing without an organization is
shown to the default one (part A), and nothing falls back to the default organization when one is missing (part B)."""

import asyncio
import re
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.api.auth import require_current_user
from app.core.rbac import scoped_query
from app.db.audit_guard import audit_append_only_guards_installed
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentMemoryDB, OrganizationDB, UserDB
from app.main import app
from app.services.ai_learning import enrich_deterministic_diagnosis_with_memory, generate_error_signature
from app.services.analysis_worker import process_analysis_job
from app.services.audit import record_audit_event
from app.services.organizations import UNASSIGNED_ORG_ID, new_org_id, require_org_id
from tests.db_cleanup import ensure_orgs, purge_clusters

client = TestClient(app)
BACKEND = Path(__file__).resolve().parents[1]


def _register(full_name=None):
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        body = {"email": f"org-{uuid.uuid4().hex[:8]}@example.com", "password": "StrongPassword123!"}
        if full_name:
            body["full_name"] = full_name
        res = client.post("/api/v1/auth/register", json={**body, "org_id": "org-default"})
        assert res.status_code == 200, res.text
        return res.json()["user"]["org_id"]
    finally:
        app.dependency_overrides.update(prev)


def test_sign_up_creates_its_own_organization_with_a_full_uuid():
    first, second = _register("Ada Lovelace"), _register()
    for org_id in (first, second):
        assert re.fullmatch(r"org-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", org_id)
    assert first != second and "org-default" not in (first, second)  # the client's org_id is ignored
    with SessionLocal() as db:
        assert db.get(OrganizationDB, first).name == "Ada Lovelace's organization"
        assert db.get(OrganizationDB, second) is not None


def test_new_org_ids_are_unique_uuids():
    ids = {new_org_id() for _ in range(1000)}
    assert len(ids) == 1000 and all(uuid.UUID(i.removeprefix("org-")).version == 4 for i in ids)


@pytest.mark.parametrize("org_kw", [{}, {"org_id": None}, {"org_id": "org-does-not-exist"}])
def test_a_row_must_belong_to_an_existing_organization(org_kw):
    # Part B: leaving org_id out no longer files the row under org-default (the column has no default).
    db = SessionLocal()
    try:
        db.add(ClusterDB(id=f"c-org-{uuid.uuid4().hex[:6]}", name="x", **org_kw))
        with pytest.raises(IntegrityError):
            db.commit()
    finally:
        db.rollback()
        db.close()


def test_a_missing_organization_is_an_error_not_the_default_one():
    for bad in (None, "", "  "):
        with pytest.raises(ValueError):
            require_org_id(bad)
    assert require_org_id(" org-x ") == "org-x"
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            record_audit_event(db, action="TEST", org_id="")
        # A user object without an organization is refused instead of being scoped to org-default.
        with pytest.raises(HTTPException) as exc:
            scoped_query(db, ClusterDB, SimpleNamespace(org_id=None))
        assert exc.value.status_code == 403
    with pytest.raises(ValueError):
        asyncio.run(process_analysis_job({"cluster_id": "c-x", "issues": []}))


def test_learned_confidence_comes_from_the_clusters_own_organization():
    # The analysis worker and the AI scan used to look up learned fixes without an org, so every tenant got
    # org-default's memories. A memory in org-default must not raise another tenant's confidence.
    sig = generate_error_signature("CrashLoopBackOff", None, "partb-isolation panic")
    db = SessionLocal()
    ensure_orgs(db, "org-alpha")
    mem_id = f"mem-partb-{uuid.uuid4().hex[:6]}"
    cid = f"c-partb-{uuid.uuid4().hex[:6]}"
    db.add(IncidentMemoryDB(
        id=mem_id, org_id="org-default", error_signature=sig, root_cause="r", suggested_action="s", kubectl_fix_cmd="k",
        success_count=50, fail_count=0, confidence_score=99.0,
    ))
    db.commit()
    try:
        alpha = enrich_deterministic_diagnosis_with_memory(db, {}, "CrashLoopBackOff", None, "partb-isolation panic", org_id="org-alpha")
        default = enrich_deterministic_diagnosis_with_memory(db, {}, "CrashLoopBackOff", None, "partb-isolation panic", org_id="org-default")
        assert default["confidence_score"] == 0.99 and "Learned Memory" in default["ai_provider"]  # org-default's own memory
        assert alpha["confidence_score"] == 0.92 and "Learned Memory" not in alpha["ai_provider"]  # not visible to org-alpha

        db.add(ClusterDB(id=cid, org_id="org-alpha", name="PartB"))
        db.commit()
        seen = []

        def spy(*args, **kwargs):
            seen.append(kwargs.get("org_id"))
            return enrich_deterministic_diagnosis_with_memory(*args, **kwargs)

        job = {"cluster_id": cid, "org_id": "org-alpha", "issues": [{"pod_name": "api-0", "namespace": "default", "status": "CrashLoopBackOff"}]}
        with patch("app.services.analysis_worker.enrich_deterministic_diagnosis_with_memory", side_effect=spy):
            asyncio.run(process_analysis_job(job, db=db))
        assert seen == ["org-alpha"]
    finally:
        db.rollback()
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.id == mem_id).delete()
        db.commit()
        purge_clusters(db, cid)
        db.close()


def test_rows_without_an_organization_are_not_shown_to_the_default_one():
    # Before, a row with no org_id was listed for every member of org-default; the migration now gives such rows
    # to org-unassigned, which nobody belongs to.
    db = SessionLocal()
    ensure_orgs(db, UNASSIGNED_ORG_ID)
    cid = f"c-unassigned-{uuid.uuid4().hex[:6]}"
    db.add(ClusterDB(id=cid, name="Legacy orphan", org_id=UNASSIGNED_ORG_ID, is_mock=True))
    db.commit()
    viewer = UserDB(id="usr-default-viewer", email="v@zelqora.io", hashed_password="x", role="viewer", org_id="org-default")
    prev = dict(app.dependency_overrides)
    app.dependency_overrides[require_current_user] = lambda: viewer
    try:
        listed = client.get("/api/v1/clusters").json()
        assert cid not in {c.get("cluster_id") or c.get("id") for c in listed}
        assert client.get(f"/api/v1/clusters/{cid}").status_code == 404
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        purge_clusters(db, cid)
        db.close()


def _alembic(db_url, monkeypatch):
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", db_url)
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    return cfg


def test_migration_014_gives_every_row_an_organization_and_enforces_it(tmp_path, monkeypatch):
    from alembic import command

    db_url = f"sqlite:///{(tmp_path / 'orgs.db').as_posix()}"
    cfg = _alembic(db_url, monkeypatch)
    command.upgrade(cfg, "013_alert_config_unique_once")
    eng = create_engine(db_url)
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, email, hashed_password, full_name, org_id, role, is_active) "
            "VALUES ('u1', 'a@x.io', 'h', 'A', 'org-abc', 'admin', 1)"
        ))
        for cid, org, owner in (("c-owned", None, "u1"), ("c-orphan", None, None), ("c-legacy", "org-legacy", None)):
            conn.execute(
                text("INSERT INTO clusters (id, name, org_id, owner_id) VALUES (:id, :id, :org, :owner)"),
                {"id": cid, "org": org, "owner": owner},
            )
        for iid, cid in (("i-owned", "c-owned"), ("i-orphan", "c-orphan"), ("i-legacy", "c-legacy")):
            conn.execute(
                text("INSERT INTO incidents (id, cluster_id, org_id, cluster_name, issue_type) VALUES (:i, :c, NULL, :c, 'Error')"),
                {"i": iid, "c": cid},
            )
        conn.execute(text(
            "INSERT INTO incident_memories (id, org_id, cluster_id, error_signature, root_cause, suggested_action, "
            "kubectl_fix_cmd) VALUES ('m1', NULL, NULL, 'SIG', 'r', 's', 'k')"
        ))

    command.upgrade(cfg, "head")
    with eng.connect() as conn:
        orgs = {r[0] for r in conn.execute(text("SELECT id FROM organizations"))}
        assert orgs == {"org-default", "org-abc", "org-legacy", UNASSIGNED_ORG_ID, "org-unknown"}  # org-unknown: 015
        clusters = dict(conn.execute(text("SELECT id, org_id FROM clusters")).fetchall())
        assert clusters == {"c-owned": "org-abc", "c-orphan": UNASSIGNED_ORG_ID, "c-legacy": "org-legacy"}
        incidents = dict(conn.execute(text("SELECT id, org_id FROM incidents")).fetchall())
        assert incidents == {"i-owned": "org-abc", "i-orphan": UNASSIGNED_ORG_ID, "i-legacy": "org-legacy"}
        assert conn.execute(text("SELECT org_id FROM incident_memories")).scalar() == UNASSIGNED_ORG_ID
        assert audit_append_only_guards_installed(conn)  # SQLite rebuilt audit_logs; the triggers came back

    with eng.connect() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
        for org in (None, "org-nope"):
            with pytest.raises(IntegrityError):
                conn.execute(text("INSERT INTO clusters (id, name, org_id) VALUES ('c-bad', 'x', :org)"), {"org": org})
            conn.rollback()

    command.check(cfg)  # the migrated schema matches the models
    command.downgrade(cfg, "013_alert_config_unique_once")
    with eng.connect() as conn:
        assert "organizations" not in {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        assert conn.execute(text("SELECT org_id FROM clusters WHERE id = 'c-owned'")).scalar() == "org-abc"  # kept
    command.upgrade(cfg, "head")
    command.check(cfg)
    eng.dispose()


def test_telemetry_from_a_token_whose_cluster_is_gone_is_refused_not_recreated_in_org_default():
    # Only reachable with data from before foreign keys were enforced; the cluster used to be recreated in org-default.
    import hashlib

    from app.db.database import engine
    from app.db.models import ClusterTokenDB

    if engine.dialect.name != "sqlite":
        pytest.skip("an orphaned token can only be made here by turning SQLite's foreign key checks off")
    cid = f"c-orphan-{uuid.uuid4().hex[:6]}"
    raw_token = f"zq_orphan_{uuid.uuid4().hex}"
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        try:
            conn.execute(
                ClusterTokenDB.__table__.insert().values(
                    id=f"tok-{uuid.uuid4().hex[:8]}", cluster_id=cid, token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                    token_prefix=raw_token[:8], is_revoked=False,
                )
            )
            conn.commit()
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    try:
        body = {"cluster_id": cid, "cluster_name": "ghost", "agent_version": "1.3.1", "overall_status": "Healthy", "total_nodes": 1,
                "ready_nodes": 1, "total_pods": 1, "problematic_pods_count": 0, "issues": []}
        res = client.post("/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": raw_token}, json=body)
        assert res.status_code == 403 and "no longer exists" in res.text
        with SessionLocal() as db:
            assert db.get(ClusterDB, cid) is None
    finally:
        with SessionLocal() as db:
            db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id == cid).delete()
            db.commit()


def test_a_failed_sign_in_for_an_unknown_account_is_still_audited():
    # It has no tenant, so it is filed under org-unknown. With audit_logs.org_id a foreign key (part A), that must
    # be a real organization, or the insert fails and the event is silently dropped.
    from app.db.models import AuditLogDB

    email = f"nobody-{uuid.uuid4().hex[:8]}@example.com"
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        res = client.post("/api/v1/auth/login", json={"email": email, "password": "WrongPassword123!"})
    finally:
        app.dependency_overrides.update(prev)
    assert res.status_code == 401
    with SessionLocal() as db:
        rows = db.query(AuditLogDB).filter(AuditLogDB.actor_email == email).all()
        assert [(r.org_id, r.action, r.result) for r in rows] == [("org-unknown", "AUTH_LOGIN", "FAILURE")]


def test_migration_015_names_an_org_unknown_that_014_made_from_audit_rows(tmp_path, monkeypatch):
    from alembic import command

    db_url = f"sqlite:///{(tmp_path / 'unknown.db').as_posix()}"
    cfg = _alembic(db_url, monkeypatch)
    command.upgrade(cfg, "013_alert_config_unique_once")
    eng = create_engine(db_url)
    with eng.begin() as conn:  # a failed sign-in for an unknown account, recorded before 014
        conn.execute(text(
            "INSERT INTO audit_logs (id, org_id, action, result, prev_hash) VALUES ('aud-1', 'org-unknown', 'AUTH_LOGIN', 'FAILURE', 'GENESIS')"
        ))
    command.upgrade(cfg, "014_organizations")
    with eng.connect() as conn:
        assert conn.execute(text("SELECT name FROM organizations WHERE id = 'org-unknown'")).scalar() == "org-unknown"
    command.upgrade(cfg, "head")
    with eng.connect() as conn:
        assert conn.execute(text("SELECT name FROM organizations WHERE id = 'org-unknown'")).scalar() == "Sign-in attempts for unknown accounts"
    eng.dispose()

