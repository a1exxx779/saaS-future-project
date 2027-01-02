"""Deleting and exporting an organization (v5 roadmap item 8)."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, OperationalError

from app.api import auth
from app.core.security import create_access_token, create_refresh_token
from app.core.time_utils import utc_now
from app.db.audit_guard import KEPT_ORG_IDS, audit_append_only_guards_installed
from app.db.database import Base, SessionLocal, engine
from app.db.models import (
    AlertDestinationDB,
    ApiKeyDB,
    AuditChainCheckpointDB,
    AuditExportDB,
    AuditLogDB,
    ClusterDB,
    ClusterTokenDB,
    GitRepositoryDB,
    IncidentDB,
    IncidentEventDB,
    IncidentMemoryDB,
    IntegrationConfigDB,
    NewOrgInviteDB,
    OrganizationDB,
    OrgInviteDB,
    OrgSettingDB,
    PendingSignupDB,
    RemediationActionDB,
    RemediationPolicyDB,
    RunbookDB,
    ScimGroupDB,
    ScimGroupMemberDB,
    ScimTokenDB,
    TeamDB,
    TeamMemberDB,
    TelemetrySnapshotDB,
    UserDB,
)
from app.services import org_deletion, organizations
from app.services.audit import record_audit_event, verify_org_audit_chain
from app.services.sessions import session_claims
from tests.test_pre_p3_pr_f_api_auth_hardening import (  # noqa: F401  (real_auth is a fixture)
    PASSWORD,
    _bearer,
    _code,
    _enroll,
    _register,
    real_auth,
)

SECRET = "TOP-SECRET"


@pytest.fixture
def api(real_auth, monkeypatch):  # noqa: F811
    monkeypatch.setattr(auth, "_LOGIN_LOCKOUT_UNTIL", {})
    auth._LOGIN_FAILURES.clear()
    yield real_auth
    auth._LOGIN_FAILURES.clear()


def _fill(org_id: str, user_id: str) -> str:
    """A row of the organization in every table that can hold one, with secrets where there are any. Returns its mark, which is
    part of every id."""
    mark = uuid.uuid4().hex[:8]
    later = utc_now()
    c = f"c-{mark}"
    with SessionLocal() as db:
        db.add(ClusterDB(id=c, org_id=org_id, owner_id=user_id, name=f"prod-{mark}", kubeconfig_content=SECRET, raw_telemetry_json=SECRET))
        db.flush()
        db.add(IncidentDB(id=f"i-{mark}", org_id=org_id, cluster_id=c, cluster_name="prod", issue_type="OOMKilled", namespace="shop", pod_name="api-1"))
        db.flush()
        db.add_all(
            [
                IncidentEventDB(id=f"e-{mark}", org_id=org_id, incident_id=f"i-{mark}", cluster_id=c, event_type="DETECTED", details="seen"),
                RemediationActionDB(id=f"a-{mark}", org_id=org_id, cluster_id=c, action_type="ROLLING_RESTART", pod_name="api-1", approved_by="ann@x.io"),
                RemediationPolicyDB(id=f"p-{mark}", org_id=org_id, cluster_id=c, mode="approve"),
                IncidentMemoryDB(id=f"m-{mark}", org_id=org_id, cluster_id=c, error_signature="s", root_cause="r", suggested_action="restart", kubectl_fix_cmd="k"),
                TelemetrySnapshotDB(id=f"t-{mark}", org_id=org_id, cluster_id=c, ts=later),
                ClusterTokenDB(id=f"ct-{mark}", cluster_id=c, token_hash=f"{SECRET}-{mark}"),
                AlertDestinationDB(id=f"d-{mark}", org_id=org_id, name="ops", channel="slack", target_enc=SECRET, signing_secret_enc=SECRET, target_hint="hooks.slack"),
                RunbookDB(id=f"r-{mark}", org_id=org_id, name="Restart", steps_json='[{"type": "restart"}]'),
                OrgSettingDB(org_id=org_id, key="saml", value_json=json.dumps({"secret": SECRET})),
                OrgInviteDB(id=f"v-{mark}", org_id=org_id, email=f"new-{mark}@x.io", token_hash=f"{SECRET}-{mark}", expires_at=later),
                NewOrgInviteDB(id=f"no-{mark}", org_id=org_id, org_name="Acme", email=f"new-{mark}@x.io", token_hash=f"{SECRET}-{mark}", created_by="op@x.io", expires_at=later),
                PendingSignupDB(id=f"s-{mark}", email=f"new-{mark}@x.io", hashed_password=SECRET, invite_id=f"v-{mark}", token_hash=f"{SECRET}-{mark}", expires_at=later),
                GitRepositoryDB(id=f"g-{mark}", org_id=org_id, url="https://github.com/acme/fleet", token_enc=SECRET),
                ScimTokenDB(id=f"sc-{mark}", org_id=org_id, token_hash=f"{SECRET}-{mark}", token_hint="1234"),
                ApiKeyDB(id=f"k-{mark}", org_id=org_id, name="Board", key_hash=f"{SECRET}-{mark}", key_hint="1234", expires_at=later),
                ScimGroupDB(id=f"sg-{mark}", org_id=org_id, name="Platform", name_key="platform", role="operator"),
                TeamDB(id=f"te-{mark}", org_id=org_id, name="Payments", name_key="payments", role="viewer"),
                IntegrationConfigDB(id=f"n-{mark}", org_id=org_id, provider="slack", name="in", token_hash=f"{SECRET}-{mark}"),
                AuditExportDB(id=f"x-{mark}", org_id=org_id, name="siem", kind="webhook", url_enc=SECRET, secret_enc=SECRET),
                AuditChainCheckpointDB(org_id=org_id, anchor_json="{}"),
            ]
        )
        db.flush()
        db.add(ScimGroupMemberDB(group_id=f"sg-{mark}", user_id=user_id, org_id=org_id))
        db.add(TeamMemberDB(team_id=f"te-{mark}", user_id=user_id, org_id=org_id))
        db.commit()
    return mark


def _anywhere(*needles: str) -> dict[str, int]:
    """How many rows of each table contain one of the texts, in any column."""
    found = {}
    with SessionLocal() as db:
        for table in Base.metadata.sorted_tables:
            n = sum(any(needle in str(tuple(row)) for needle in needles) for row in db.execute(table.select()))
            if n:
                found[table.name] = n
    return found


def _name(org_id: str) -> str:
    with SessionLocal() as db:
        return db.get(OrganizationDB, org_id).name


def _delete(client, reg, **body):
    body = {"name": _name(reg["user"]["org_id"]), "password": PASSWORD, **body}
    return client.post("/api/v1/org/delete", json=body, headers=_bearer(reg["access_token"]))


def _exists(org_id: str) -> bool:
    with SessionLocal() as db:
        return db.get(OrganizationDB, org_id) is not None


# --- what goes, and what stays ------------------------------------------------------------------------------------


def test_everything_of_the_organization_goes_and_nothing_of_another(api):
    gone, kept = _register(api), _register(api)
    gone_org, kept_org = gone["user"]["org_id"], kept["user"]["org_id"]
    mark, kept_mark = _fill(gone_org, gone["user"]["id"]), _fill(kept_org, kept["user"]["id"])
    with SessionLocal() as db:  # another organization's cluster that a deleted user once registered
        db.get(ClusterDB, f"c-{kept_mark}").owner_id = gone["user"]["id"]
        db.commit()
    before = _anywhere(kept_mark, kept_org, kept["email"])
    # Each table that has an org_id has a row, so one added later fails here until this test covers it.
    assert {t.name for t in Base.metadata.sorted_tables if "org_id" in t.c} <= set(_anywhere(mark, gone_org))

    res = _delete(api, gone)
    assert res.status_code == 200 and res.json() == {"status": "DELETED"}

    assert _anywhere(mark, gone["email"], gone["user"]["id"]) == {}
    assert _anywhere(gone_org) == {"audit_logs": 1}  # the server's own note
    with SessionLocal() as db:
        note = db.query(AuditLogDB).filter(AuditLogDB.target == gone_org).one()
        assert (note.org_id, note.action, note.actor_id, note.actor_email, note.ip_address, note.details) == ("org-default", "ORG_DELETED", None, None, None, None)
        assert verify_org_audit_chain(db, "org-default")["valid"] and verify_org_audit_chain(db, kept_org)["valid"]
    assert _anywhere(kept_mark, kept_org, kept["email"]) == before


def test_sessions_and_agents_of_a_deleted_organization_are_refused(api):
    reg = _register(api)
    made = api.post("/api/v1/clusters", json={"name": "prod"}, headers=_bearer(reg["access_token"])).json()
    push = {"cluster_id": made["cluster_id"], "cluster_name": "prod"}
    agent = {"X-Zelqora-Agent-Token": made["agent_token"]}
    assert api.post("/api/v1/telemetry/push", json=push, headers=agent).status_code < 300
    assert _delete(api, reg).status_code == 200
    assert api.get("/api/v1/clusters", headers=_bearer(reg["access_token"])).status_code == 401
    assert api.post("/api/v1/auth/refresh", json={"refresh_token": reg["refresh_token"]}).status_code == 401
    assert api.post("/api/v1/auth/login", json={"email": reg["email"], "password": PASSWORD}).status_code == 401
    assert api.post("/api/v1/telemetry/push", json=push, headers=agent).status_code in (401, 403)
    again = _register(api, reg["email"])  # the address is free again, and starts from nothing
    assert again["user"]["org_id"] != reg["user"]["org_id"]


# --- who may, and how it is confirmed -----------------------------------------------------------------------------


def _as(reg, **changes):
    with SessionLocal() as db:
        user = db.get(UserDB, reg["user"]["id"])
        for key, value in changes.items():
            setattr(user, key, value)
        db.commit()
        db.refresh(user)
        return session_claims(user)


@pytest.mark.parametrize("role", ["viewer", "operator"])
def test_only_admins_can_see_the_terms_or_delete(api, role):
    reg = _register(api)
    _as(reg, role=role)
    assert _delete(api, reg).status_code == 403
    assert api.get("/api/v1/org/deletion", headers=_bearer(reg["access_token"])).status_code == 403
    assert api.get("/api/v1/org/export", headers=_bearer(reg["access_token"])).status_code == 403
    assert api.post("/api/v1/org/delete", json={"name": "x"}).status_code == 401
    assert _exists(reg["user"]["org_id"])


def test_the_name_and_the_password_must_be_right(api):
    reg = _register(api)
    org_id = reg["user"]["org_id"]
    assert _delete(api, reg, name="another").status_code == 400
    assert _delete(api, reg, name=org_id).status_code == 400
    assert _delete(api, reg, password=None).status_code == 400
    assert [_delete(api, reg, password="nope-nope-nope").status_code for _ in range(5)] == [400] * 4 + [429]  # 5 in all
    assert _delete(api, reg).status_code == 429  # the right password doesn't help while locked
    assert _exists(org_id)
    with SessionLocal() as db:
        tries = db.query(AuditLogDB).filter(AuditLogDB.org_id == org_id, AuditLogDB.action == "ORG_DELETE").all()
        assert [(t.result, t.details, t.actor_email) for t in tries] == [("FAILURE", "wrong password", reg["email"])] * 5


def test_the_name_may_be_typed_on_a_phone(api):
    reg = _register(api)
    with SessionLocal() as db:
        db.get(OrganizationDB, reg["user"]["org_id"]).name = "Zoe\u0308  Test's organization"
        db.commit()
    assert _delete(api, reg, name="Zoe Test's organization").status_code == 400
    assert _delete(api, reg, name="").status_code == 400
    assert _delete(api, reg, name=" Zo\u00eb Test\u2019s organization ").status_code == 200


def test_two_step_sign_in_needs_a_code_too(api):
    reg = _register(api)
    secret, _ = _enroll(api, reg["access_token"])
    terms = api.get("/api/v1/org/deletion", headers=_bearer(reg["access_token"])).json()
    assert terms["needs_password"] and terms["needs_code"]
    assert _delete(api, reg).status_code == 400
    assert _delete(api, reg, code="000000").status_code == 400
    assert _exists(reg["user"]["org_id"])
    assert _delete(api, reg, code=_code(secret, +1)).status_code == 200


def test_single_sign_on_needs_a_new_sign_in_instead_of_a_password(api):
    reg = _register(api)
    claims = _as(reg, oidc_sub="s", oidc_issuer="https://idp.example.com")
    now = int(time.time())

    def with_session(**extra):
        return {**reg, "access_token": create_access_token({**claims, **extra})}

    for old in ({}, {"signed_in_at": 0}, {"signed_in_at": now - 601}, {"signed_in_at": now + 3600}, {"signed_in_at": "now"}):
        session = with_session(**old)
        assert api.get("/api/v1/org/deletion", headers=_bearer(session["access_token"])).json()["needs_new_sign_in"] is True
        assert _delete(api, session).status_code == 403
    fresh = with_session(signed_in_at=now - 60)
    terms = api.get("/api/v1/org/deletion", headers=_bearer(fresh["access_token"])).json()
    assert (terms["needs_password"], terms["needs_new_sign_in"]) == (False, False)

    # Renewing an old session doesn't make it a new sign-in.
    old_refresh = create_refresh_token({**claims, "signed_in_at": now - 3600})
    renewed = api.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh}).json()
    assert _delete(api, {**reg, "access_token": renewed["access_token"]}).status_code == 403
    assert _delete(api, fresh, password=None).status_code == 200


def test_the_servers_own_organizations_cannot_be_deleted(api, monkeypatch):
    assert set(KEPT_ORG_IDS) == {organizations.DEFAULT_ORG_ID, organizations.UNASSIGNED_ORG_ID, organizations.UNKNOWN_ACCOUNT_ORG_ID}
    reg = _register(api)
    monkeypatch.setenv("OIDC_DEFAULT_ORG_ID", reg["user"]["org_id"])
    assert _delete(api, reg).status_code == 409
    monkeypatch.delenv("OIDC_DEFAULT_ORG_ID")
    assert api.get("/api/v1/org/deletion", headers=_bearer(reg["access_token"])).json()["problem"] is None
    _as(reg, org_id="org-default")
    assert "server's own" in api.get("/api/v1/org/deletion", headers=_bearer(reg["access_token"])).json()["problem"]
    res = api.post("/api/v1/org/delete", json={"name": _name("org-default"), "password": PASSWORD}, headers=_bearer(reg["access_token"]))
    assert res.status_code == 409 and _exists("org-default")


def test_an_invite_only_server_keeps_its_only_organization_with_accounts(api, monkeypatch):
    reg = _register(api)
    org_id = reg["user"]["org_id"]
    monkeypatch.setenv("SIGNUP_INVITE_ONLY", "true")
    with SessionLocal() as db:
        assert db.query(UserDB).filter(UserDB.org_id != org_id).count() == 0 or org_deletion.why_not_deletable(db, org_id) is None
        others = db.query(UserDB).filter(UserDB.org_id != org_id).all()
        for user in others:  # not committed: only this session sees a server with one organization
            user.org_id = org_id
        db.flush()
        assert "only organization" in org_deletion.why_not_deletable(db, org_id)
        away = UserDB(id=f"u-{uuid.uuid4().hex[:8]}", email=f"{uuid.uuid4().hex[:8]}@x.io", hashed_password="x", org_id="org-default", is_active=False)
        db.add(away)
        db.flush()
        assert "only organization" in org_deletion.why_not_deletable(db, org_id)  # a deactivated account can't get in
        away.is_active = True
        db.flush()
        assert org_deletion.why_not_deletable(db, org_id) is None
        db.delete(away)
        db.flush()
        monkeypatch.setenv("SIGNUP_INVITE_ONLY", "false")
        assert org_deletion.why_not_deletable(db, org_id) is None  # anybody can start over
        db.rollback()


# --- all or nothing -----------------------------------------------------------------------------------------------


def test_a_failure_deletes_nothing_and_a_busy_database_is_tried_again(api, monkeypatch):
    reg = _register(api)
    org_id = reg["user"]["org_id"]
    mark = _fill(org_id, reg["user"]["id"])
    before = _anywhere(mark, org_id)
    real, calls = org_deletion._delete_rows, []

    def busy(times):
        calls.clear()

        def run(db, org):
            real(db, org)
            calls.append(org)
            if len(calls) <= times:
                raise OperationalError("DELETE", {}, Exception("deadlock detected"))

        return run

    monkeypatch.setattr(org_deletion, "_delete_rows", busy(3))
    res = _delete(api, reg)
    assert res.status_code == 503 and "Nothing was deleted" in res.json()["detail"]
    assert len(calls) == 3 and _anywhere(mark, org_id) == before
    monkeypatch.setattr(org_deletion, "_delete_rows", busy(2))
    assert _delete(api, reg).status_code == 200
    assert _anywhere(mark) == {}


# --- the audit log's guard ----------------------------------------------------------------------------------------


def test_the_database_lets_a_log_go_only_with_its_organization(api):
    reg = _register(api)
    org_id = reg["user"]["org_id"]
    with SessionLocal() as db:
        assert audit_append_only_guards_installed(db.connection())
        record_audit_event(db, action="X", org_id="org-unknown")
        for sql, values in (
            ("DELETE FROM audit_logs WHERE org_id = :o", {"o": org_id}),
            ("DELETE FROM organizations WHERE id = :o", {"o": org_id}),  # it still has a user
            ("DELETE FROM organizations WHERE id = :o", {"o": "org-unknown"}),  # nothing but its log, and still kept
        ):
            with pytest.raises(DBAPIError):
                db.execute(text(sql), values)
            db.rollback()
        assert db.query(AuditLogDB).filter(AuditLogDB.org_id == org_id).count() >= 1
        assert db.query(AuditLogDB).filter(AuditLogDB.org_id == "org-unknown").count() >= 1


def test_the_migration_opens_the_guard_and_the_downgrade_closes_it(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    db = create_engine(url)

    def attempt(sql):
        with db.connect() as conn:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            try:
                conn.execute(text(sql))
                conn.commit()
                return True
            except DBAPIError as exc:
                assert "append-only" in str(exc) or "FOREIGN KEY" in str(exc)
                return False

    def logs():
        with db.connect() as conn:
            return sorted(r[0] for r in conn.execute(text("SELECT id FROM audit_logs WHERE id LIKE 'm-%'")))

    command.upgrade(cfg, "030_workload_owner")
    with db.begin() as conn:
        for o in ("one", "two"):
            conn.execute(text("INSERT INTO organizations (id, name, created_at) VALUES (:o, :o, '2026-01-01')"), {"o": o})
            conn.execute(text("INSERT INTO audit_logs (id, org_id, action, result, prev_hash, entry_hash) VALUES (:i, :o, 'A', 'S', 'GENESIS', 'h')"), {"i": f"m-{o}", "o": o})
    assert not attempt("DELETE FROM organizations WHERE id = 'one'")
    command.upgrade(cfg, "031_delete_organization")
    assert logs() == ["m-one", "m-two"]
    assert not attempt("DELETE FROM audit_logs WHERE id = 'm-one'")
    assert not attempt("UPDATE audit_logs SET action = 'B' WHERE id = 'm-one'")
    assert attempt("DELETE FROM organizations WHERE id = 'one'") and logs() == ["m-two"]
    command.downgrade(cfg, "030_workload_owner")
    assert logs() == ["m-two"]
    assert not attempt("DELETE FROM organizations WHERE id = 'two'") and not attempt("DELETE FROM audit_logs")
    with db.connect() as conn:
        assert audit_append_only_guards_installed(conn)
    names = {i["name"] for i in inspect(db).get_indexes("audit_logs")}
    assert "idx_audit_org_created" in names
    db.dispose()


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="SQLite's trigger can't tell a cascade from a delete")
def test_an_entry_is_not_deleted_directly_even_without_its_organization():
    with SessionLocal() as db:  # rolled back at the end, the constraint included
        db.execute(text("ALTER TABLE audit_logs DROP CONSTRAINT fk_audit_logs_org_id"))
        db.execute(text("INSERT INTO audit_logs (id, org_id, action, result, prev_hash) VALUES ('aud-orphan', 'org-nowhere', 'A', 'S', 'G')"))
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text("DELETE FROM audit_logs WHERE id = 'aud-orphan'"))
        db.rollback()


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="two writers at once need PostgreSQL")
def test_a_row_written_during_the_deletion_does_not_survive_it(api):
    import threading

    reg = _register(api)
    org_id = reg["user"]["org_id"]
    outcome = []

    def write():
        with SessionLocal() as other:
            try:
                other.add(RunbookDB(org_id=org_id, name="late", steps_json="[]"))
                other.commit()
                outcome.append("written")
            except DBAPIError:
                outcome.append("refused")

    with SessionLocal() as db:
        org_deletion._delete_rows(db, org_id)
        writer = threading.Thread(target=write)
        writer.start()
        writer.join(1)
        assert outcome == []  # it waits
        db.commit()
        writer.join(10)
    assert outcome == ["refused"] and _anywhere(org_id) == {}


# --- the export ---------------------------------------------------------------------------------------------------


def test_the_export_holds_every_section_and_no_secret(api):
    reg, other = _register(api), _register(api)
    org_id = reg["user"]["org_id"]
    mark, other_mark = _fill(org_id, reg["user"]["id"]), _fill(other["user"]["org_id"], other["user"]["id"])
    with SessionLocal() as db:
        for i in range(510):  # more than the 500 an export used to stop at
            db.add(AuditLogDB(id=f"l-{mark}-{i}", org_id=org_id, action="SEED", prev_hash=f"{mark}-{i}", entry_hash=f"{mark}-{i + 1}"))
        db.commit()

    res = api.get("/api/v1/org/export", headers=_bearer(reg["access_token"]))
    assert res.status_code == 200
    assert res.headers["content-disposition"] == f'attachment; filename="zelqora-{org_id}.json"'
    data = res.json()
    assert data["org_id"] == org_id and data["org_name"] == _name(org_id)
    lists = {k: v for k, v in data.items() if isinstance(v, list)}
    assert data["counts"] == {k: len(v) for k, v in lists.items()}
    assert all(lists.values()) and len(data["audit_logs"]) > 510
    assert data["members"][0]["email"] == reg["email"]
    assert data["incident_events"][0]["incident_id"] == f"i-{mark}"
    assert data["runbooks"][0]["step_texts"]
    assert data["remediation_actions"][0]["approved_by"] == "ann@x.io"
    assert data["alert_destinations"][0]["target_hint"] == "hooks.slack"
    for hidden in (SECRET, "hashed_password", "$2b$", other_mark, other["email"], other["user"]["org_id"]):
        assert hidden not in res.text


def test_an_export_can_be_imported_after_the_organization_was_deleted(api):
    reg = _register(api)
    mark = _fill(reg["user"]["org_id"], reg["user"]["id"])
    bundle = api.get("/api/v1/org/export", headers=_bearer(reg["access_token"])).json()
    assert _delete(api, reg).status_code == 200
    new = _register(api, reg["email"])
    res = api.post("/api/v1/org/import", json=bundle, headers=_bearer(new["access_token"]))
    assert res.status_code == 200, res.text
    assert res.json()["restored_counts"] == {"clusters": 1, "policies": 1, "incidents": 1, "remediation_actions": 1, "learned_memories": 1}
    with SessionLocal() as db:
        assert db.get(ClusterDB, f"c-{mark}").org_id == new["user"]["org_id"]


def test_a_failed_export_is_an_error_and_not_half_a_file(api, monkeypatch):
    from app.services import backup_restore_service

    reg = _register(api)

    def boom(_value):
        raise RuntimeError("no")

    monkeypatch.setattr(backup_restore_service, "_json", boom)
    with pytest.raises(RuntimeError):
        api.get("/api/v1/org/export", headers=_bearer(reg["access_token"]))
