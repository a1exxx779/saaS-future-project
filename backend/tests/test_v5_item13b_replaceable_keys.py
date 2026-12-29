"""Replacing ZELQORA_ENC_KEY without losing the stored secrets (v5 roadmap item 13, part B)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.crypto import current_key, decrypt_secret, encrypt_secret, previous_keys, renew_secret
from app.core.totp import current_step, totp_at_step
from app.db import models
from app.db.database import Base, get_db
from app.db.models import (
    AlertDestinationDB,
    AuditExportDB,
    ClusterDB,
    GitRepositoryDB,
    IntegrationConfigDB,
    OrganizationDB,
    OrgSettingDB,
    SystemSettingDB,
    UserDB,
)
from app.main import app
from app.services import audit_anchor, encryption_key, poller
from app.services.audit import record_audit_event
from app.services.encryption_key import PLACES, key_status, renew_stored_secrets

OLD, NEW, OTHER = "old-key-" + "a" * 32, "new-key-" + "b" * 32, "other-key-" + "c" * 32
PASSWORD = "Correct-Horse-13!"
LONG_AGO = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
SETTING = {"api_key": "sk-ai", "nested": [{"token": "ghp_git"}], "name": 'the "main" one', "plain": "enc: not a secret"}


@pytest.fixture
def keys(monkeypatch):
    """Sets the server's keys, as its environment does."""

    def use(key, previous=None):
        monkeypatch.setenv("ZELQORA_ENC_KEY", key)
        if previous is None:
            monkeypatch.delenv("ZELQORA_ENC_KEY_PREVIOUS", raising=False)
        else:
            monkeypatch.setenv("ZELQORA_ENC_KEY_PREVIOUS", previous)

    monkeypatch.delenv("AUDIT_ANCHOR_KEY", raising=False)
    use(OLD)
    return use


@pytest.fixture
def database(tmp_path):
    """A database of its own: a pass encrypts everything in the one it gets."""
    engine = create_engine(f"sqlite:///{(tmp_path / 'keys.db').as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def db(database):
    with database() as session:
        yield session


def _fill(db):
    """A row with an encrypted secret in every place, and rows without one."""
    setting = {**SETTING, "api_key": encrypt_secret("sk-ai"), "nested": [{"token": encrypt_secret("ghp_git")}]}
    db.add(OrganizationDB(id="o", name="Acme"))
    db.flush()
    db.add_all([
        UserDB(id="u", email="a@acme.test", hashed_password="x", org_id="o", mfa_secret_enc=encrypt_secret("TOTP"), mfa_pending_secret_enc=encrypt_secret("NEXT")),
        UserDB(id="u2", email="b@acme.test", hashed_password="x", org_id="o"),
        ClusterDB(id="c", org_id="o", name="direct", kubeconfig_content=encrypt_secret("apiVersion: v1")),
        ClusterDB(id="c2", org_id="o", name="agent", kubeconfig_content="agent-push"),
        AlertDestinationDB(id="d", org_id="o", name="ops", channel="webhook", target_enc=encrypt_secret("https://hooks.test"), signing_secret_enc=encrypt_secret("sign"), target_hint="hooks"),
        IntegrationConfigDB(id="n", org_id="o", provider="slack", name="in", token_hash="h", signing_secret_enc=encrypt_secret("slack")),
        GitRepositoryDB(id="g", org_id="o", url="https://github.com/acme/fleet", token_enc=encrypt_secret("ghp_repo")),
        GitRepositoryDB(id="g2", org_id="o", url="https://github.com/acme/public"),
        AuditExportDB(id="x", org_id="o", name="siem", kind="webhook", url_enc=encrypt_secret("https://siem.test"), secret_enc=encrypt_secret("hmac")),
        OrgSettingDB(org_id="o", key="ai", value_json=json.dumps(setting), updated_at=LONG_AGO),
        SystemSettingDB(key="ai", value_json=json.dumps(setting), updated_at=LONG_AGO),
    ])
    db.commit()


STORED = 13  # nine columns, and two secrets in each of the two settings


def _read_all(db):
    """Every secret, as the app reads it."""
    db.expire_all()
    user, cluster, alert = db.get(UserDB, "u"), db.get(ClusterDB, "c"), db.get(AlertDestinationDB, "d")
    hook, export = db.get(IntegrationConfigDB, "n"), db.get(AuditExportDB, "x")
    columns = [
        user.mfa_secret_enc, user.mfa_pending_secret_enc, cluster.kubeconfig_content, alert.target_enc, alert.signing_secret_enc,
        hook.signing_secret_enc, export.url_enc, export.secret_enc, db.get(GitRepositoryDB, "g").token_enc,
    ]
    settings = [json.loads(r.value_json) for r in (db.query(OrgSettingDB).one(), db.query(SystemSettingDB).one())]
    for s in settings:
        s["api_key"], s["nested"][0]["token"] = decrypt_secret(s["api_key"]), decrypt_secret(s["nested"][0]["token"])
    return [decrypt_secret(c) for c in columns], settings


ALL = (["TOTP", "NEXT", "apiVersion: v1", "https://hooks.test", "sign", "slack", "https://siem.test", "hmac", "ghp_repo"], [SETTING, SETTING])


def _raw(db):
    """Every stored value of the places a pass may change."""
    return {(m.__tablename__, name): [str(tuple(r)) for r in db.execute(m.__table__.select())] for m, name, _ in PLACES}


# --- the story ----------------------------------------------------------------------------------------------------


def test_the_key_is_replaced_and_every_secret_is_kept(db, keys):
    _fill(db)
    assert key_status(db) == {"replacing": False, "stored": STORED, "waiting": 0, "unreadable": []}

    keys(NEW, previous=OLD)
    assert _read_all(db) == ALL  # at once, before anything was encrypted again
    assert key_status(db) == {"replacing": True, "stored": STORED, "waiting": STORED, "unreadable": []}
    assert renew_stored_secrets(db) == {"renewed": STORED, "replacing": True, "stored": STORED, "waiting": 0, "unreadable": []}
    assert _read_all(db) == ALL

    keys(NEW)  # the previous key is removed
    assert _read_all(db) == ALL
    assert key_status(db) == {"replacing": False, "stored": STORED, "waiting": 0, "unreadable": []}
    keys(OLD)
    assert key_status(db)["unreadable"] and _read_all(db)[0] == [None] * 9  # the old key opens nothing any more


def test_a_second_pass_changes_nothing_and_neither_does_one_without_a_previous_key(db, keys):
    _fill(db)
    before = _raw(db)
    assert renew_stored_secrets(db)["renewed"] == 0 and _raw(db) == before
    keys(NEW, previous=OLD)
    renew_stored_secrets(db)
    after = _raw(db)
    assert after != before
    assert renew_stored_secrets(db)["renewed"] == 0 and _raw(db) == after


def test_the_rest_of_a_row_stays_as_it_was(db, keys):
    _fill(db)
    keys(NEW, previous=OLD)
    renew_stored_secrets(db)
    db.expire_all()
    assert {r.updated_at.replace(tzinfo=timezone.utc) for r in (db.query(OrgSettingDB).one(), db.query(SystemSettingDB).one())} == {LONG_AGO}
    assert db.get(ClusterDB, "c2").kubeconfig_content == "agent-push" and db.get(UserDB, "u2").mfa_secret_enc is None


def test_every_column_with_an_encrypted_secret_is_covered():
    named = {(t.name, c.name) for t in Base.metadata.sorted_tables for c in t.c if c.name.endswith("_enc")}
    covered = {(m.__tablename__, name) for m, name, _ in PLACES}
    assert named <= covered
    assert covered - named == {("clusters", "kubeconfig_content"), ("org_settings", "value_json"), ("system_settings", "value_json")}


# --- what could go wrong ------------------------------------------------------------------------------------------


def test_a_changed_key_without_the_previous_one_loses_nothing(db, keys):
    _fill(db)
    before = _raw(db)
    keys(NEW)
    status = key_status(db)
    assert (status["replacing"], status["waiting"], sum(u["count"] for u in status["unreadable"])) == (False, 0, STORED)
    assert {"what": "two-step sign-in", "count": 2} in status["unreadable"]
    assert renew_stored_secrets(db)["renewed"] == 0 and _raw(db) == before  # left as they are
    keys(NEW, previous=OLD)
    assert renew_stored_secrets(db)["renewed"] == STORED and _read_all(db) == ALL


def test_a_secret_neither_key_reads_does_not_stop_the_others(db, keys):
    _fill(db)
    keys(OTHER)
    stray = encrypt_secret("stray")
    db.get(AlertDestinationDB, "d").target_enc = stray
    db.commit()
    keys(NEW, previous=OLD)
    result = renew_stored_secrets(db)
    assert (result["renewed"], result["waiting"], result["unreadable"]) == (STORED - 1, 0, [{"what": "alert destinations", "count": 1}])
    db.expire_all()
    assert db.get(AlertDestinationDB, "d").target_enc == stray


def test_an_unreadable_secret_survives_beside_one_that_is_encrypted_again(db, keys):
    """Both are in one setting, so the pass writes the text that holds the unreadable one too."""
    readable = encrypt_secret("mine")
    keys(OTHER)
    stray = encrypt_secret("stray")
    db.add(SystemSettingDB(key="two", value_json=json.dumps({"api_key": readable, "token": stray})))
    db.commit()
    keys(NEW, previous=OLD)
    assert renew_stored_secrets(db)["renewed"] == 1
    db.expire_all()
    setting = json.loads(db.get(SystemSettingDB, "two").value_json)
    assert decrypt_secret(setting["api_key"]) == "mine" and setting["token"] == stray


def test_a_change_saved_during_the_pass_is_kept(database, db, keys, monkeypatch):
    _fill(db)
    keys(NEW, previous=OLD)
    real = encryption_key._renew

    def slow(text):
        with database() as other:  # somebody saves another address between the pass reading the old one and writing it
            row = other.get(AlertDestinationDB, "d")
            if row.target_enc == text:
                row.target_enc = encrypt_secret("https://changed.test")
                other.commit()
        return real(text)

    monkeypatch.setattr(encryption_key, "_renew", slow)
    assert renew_stored_secrets(db)["renewed"] == STORED - 1
    db.expire_all()
    assert decrypt_secret(db.get(AlertDestinationDB, "d").target_enc) == "https://changed.test"
    assert key_status(db)["waiting"] == 0


def test_what_an_older_process_saves_meanwhile_is_found_by_the_next_pass(db, keys):
    _fill(db)
    keys(NEW, previous=OLD)
    renew_stored_secrets(db)
    keys(OLD)  # the version before this one, still running during a deploy
    late = encrypt_secret("late")
    keys(NEW, previous=OLD)
    db.get(AuditExportDB, "x").url_enc = late
    db.commit()
    assert key_status(db)["waiting"] == 1
    assert renew_stored_secrets(db)["waiting"] == 0
    keys(NEW)
    db.expire_all()
    assert decrypt_secret(db.get(AuditExportDB, "x").url_enc) == "late"


def test_new_secrets_never_use_the_previous_key(keys):
    keys(NEW, previous=OLD)
    stored = encrypt_secret("fresh")
    keys(OLD)
    assert decrypt_secret(stored) is None


@pytest.mark.parametrize("previous, reads", [(OLD, True), (f"  {OLD}\n", True), (OTHER, False), ("", False), ("   ", False)])
def test_the_previous_key_as_it_may_be_pasted(keys, previous, reads):
    stored = encrypt_secret("s")
    keys(NEW, previous=previous)
    assert (decrypt_secret(stored) == "s") is reads
    assert bool(previous_keys()) is bool(previous.strip())


def test_the_same_key_twice_is_no_replacement(keys):
    keys(OLD, previous=OLD)
    assert previous_keys() == [] and current_key() == OLD


def test_a_secret_that_looks_encrypted_is_not_stored_readable(keys):
    """encrypt_secret returns such a text as it is; encrypting again must not, or the pass would write it in the clear."""
    from app.core.crypto import _encrypt

    stored = _encrypt("enc:v1:typed-by-somebody")
    keys(NEW, previous=OLD)
    state, renewed = renew_secret(stored)
    assert state == "renewed" and "typed" not in renewed and decrypt_secret(renewed) == "enc:v1:typed-by-somebody"


# --- signing in, and the audit log --------------------------------------------------------------------------------


@pytest.fixture
def api(database):
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()

    def own_db():
        with database() as session:
            yield session

    app.dependency_overrides[get_db] = own_db
    yield TestClient(app)
    app.dependency_overrides.clear()
    app.dependency_overrides.update(prev)


def _bearer(session):
    return {"Authorization": f"Bearer {session['access_token']}"}


def _register(api):
    email = f"keys-{uuid.uuid4().hex[:8]}@acme.test"
    res = api.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD, "org_name": "Acme"})
    assert res.status_code == 200, res.text
    return res.json()


def test_two_step_sign_in_works_through_the_whole_replacement(api, db, keys):
    session = _register(api)
    secret = api.post("/api/v1/auth/mfa/setup", headers=_bearer(session)).json()["secret"]
    step = current_step() - 1
    assert api.post("/api/v1/auth/mfa/enable", json={"code": totp_at_step(secret, step)}, headers=_bearer(session)).status_code == 200

    def sign_in(at):
        login = api.post("/api/v1/auth/login", json={"email": session["user"]["email"], "password": PASSWORD}).json()
        return api.post("/api/v1/auth/mfa/verify", json={"mfa_token": login["mfa_token"], "code": totp_at_step(secret, at)}).status_code

    keys(NEW, previous=OLD)
    assert sign_in(step + 1) == 200
    renew_stored_secrets(db)
    keys(NEW)
    assert sign_in(step + 2) == 200


def test_an_audit_anchor_made_with_the_previous_key_can_be_checked_until_it_is_removed(db, keys, monkeypatch):
    db.add(OrganizationDB(id="o", name="Acme"))
    db.commit()
    record_audit_event(db, action="AUTH_LOGIN", org_id="o", target="session", result="SUCCESS")
    anchor = audit_anchor.build_audit_anchor(db, "o")
    keys(NEW, previous=OLD)
    assert audit_anchor.verify_audit_anchor(db, "o", anchor)["valid"]
    assert audit_anchor.verify_audit_anchor(db, "o", {**anchor, "record_count": 9})["reason"] == "BAD_SIGNATURE"
    assert audit_anchor.load_checkpoint(db, "o") is None  # the database's own is not taken on the old key's word
    assert audit_anchor.verify_audit_chain(db, "o")["mode"] == "full"
    assert audit_anchor.build_audit_anchor(db, "o")["key_id"] != anchor["key_id"]
    monkeypatch.setenv("AUDIT_ANCHOR_KEY", "a-key-of-its-own-" + "d" * 32)  # then no encryption key vouches for an anchor
    assert audit_anchor.verify_audit_anchor(db, "o", anchor)["reason"] == "UNKNOWN_SIGNING_KEY"
    monkeypatch.delenv("AUDIT_ANCHOR_KEY")
    keys(NEW)
    assert audit_anchor.verify_audit_anchor(db, "o", anchor)["reason"] == "UNKNOWN_SIGNING_KEY"


# --- the operator, and the worker ---------------------------------------------------------------------------------


def test_only_the_operator_sees_the_state_and_never_a_key_or_a_secret(api, db, keys, monkeypatch):
    operator, admin = _register(api), _register(api)
    monkeypatch.setenv("OPERATOR_EMAILS", operator["user"]["email"])
    _fill(db)
    keys(NEW, previous=OLD)
    url = "/api/v1/operator/encryption-key"
    assert api.get(url).status_code == 401 and api.get(url, headers=_bearer(admin)).status_code == 403
    res = api.get(url, headers=_bearer(operator))
    assert res.status_code == 200 and res.json() == {"replacing": True, "stored": STORED, "waiting": STORED, "unreadable": []}
    assert not any(text in res.text for text in (OLD, NEW, "enc:", "sk-ai"))


@pytest.mark.parametrize("previous, expected", [(OLD, True), (None, False), (NEW, False)])
def test_the_worker_encrypts_again_only_while_a_key_is_replaced_and_not_at_once(keys, monkeypatch, previous, expected):
    keys(NEW, previous=previous)
    jobs = {}
    scheduler = SimpleNamespace(add_job=lambda fn, _kind, **kw: jobs.update({kw["id"]: kw}), start=lambda: None)
    service = poller.ClusterPollerService()
    monkeypatch.setattr(service, "scheduler", scheduler)
    service.start()
    assert ("encryption_key" in jobs) is expected
    if expected:
        # An interval job without a first time runs one interval after the start: the version before has stopped by then.
        assert jobs["encryption_key"]["minutes"] == 5 and "next_run_time" not in jobs["encryption_key"]


def test_the_workers_job_encrypts_and_one_worker_at_a_time_does(database, db, keys, monkeypatch):
    _fill(db)
    keys(NEW, previous=OLD)
    monkeypatch.setattr(poller, "SessionLocal", database)
    service = poller.ClusterPollerService()
    monkeypatch.setattr(service, "key_lock", SimpleNamespace(try_acquire=lambda: False, release=lambda: None))
    assert asyncio.run(service.renew_secrets_job()) == {} and key_status(db)["waiting"] == STORED
    released = []
    monkeypatch.setattr(service, "key_lock", SimpleNamespace(try_acquire=lambda: True, release=lambda: released.append(1)))
    assert asyncio.run(service.renew_secrets_job())["renewed"] == STORED and released == [1]
    db.expire_all()
    assert _read_all(db) == ALL


def test_the_app_reads_ai_settings_with_either_key(db, keys):
    models.save_org_setting("o", "ai", {"api_key": "sk-1"}, db=db)
    keys(NEW, previous=OLD)
    assert models.load_org_setting("o", "ai", {}, db=db)["api_key"] == "sk-1"
    renew_stored_secrets(db)
    keys(NEW)
    db.expire_all()
    assert models.load_org_setting("o", "ai", {}, db=db)["api_key"] == "sk-1"
