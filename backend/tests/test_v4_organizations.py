"""Roadmap item 4, part A: organizations are real rows, every tenant row points at one, and nothing without an
organization is shown to the default one."""

import re
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.api.auth import require_current_user
from app.db.audit_guard import audit_append_only_guards_installed
from app.db.database import SessionLocal
from app.db.models import ClusterDB, OrganizationDB, UserDB
from app.main import app
from app.services.organizations import UNASSIGNED_ORG_ID, new_org_id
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


def test_a_row_must_belong_to_an_existing_organization():
    db = SessionLocal()
    try:
        db.add(ClusterDB(id=f"c-org-{uuid.uuid4().hex[:6]}", name="x", org_id="org-does-not-exist"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        # Raw SQL, because the ORM still fills in the old org-default column default (removed in part B).
        with pytest.raises(IntegrityError):
            db.execute(text("INSERT INTO clusters (id, name, org_id) VALUES (:id, 'x', NULL)"), {"id": f"c-org-{uuid.uuid4().hex[:6]}"})
            db.commit()
    finally:
        db.rollback()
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
        assert orgs == {"org-default", "org-abc", "org-legacy", UNASSIGNED_ORG_ID}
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
