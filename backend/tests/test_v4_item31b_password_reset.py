"""Forgotten passwords, changing a known one, and ending an account's sessions, against a local SMTP server (roadmap
item 31, part B)."""

import io
import sqlite3
import time
import uuid
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import manage_users
from app.api.telemetry_routes import _may_keep_streaming
from app.api.terminal_routes import _is_active_admin
from app.core.security import create_access_token, create_refresh_token, decode_access_token, get_password_hash
from app.core.totp import current_step, totp_at_step
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, UserDB, save_org_setting
from app.main import app
from app.services import mfa_service, password_reset
from app.services.oidc_service import OIDC_SETTING_KEY
from tests.db_cleanup import ensure_orgs
from tests.fake_smtp import FakeSmtp, link_in

BASE = "https://zelqora.test"
OLD, NEW = "Correct-Horse-31!", "Brand-New-Staple-31!"
OLD_HASH = get_password_hash(OLD)
FORGOT, RESET = "/api/v1/auth/password/forgot", "/api/v1/auth/password/reset"


@pytest.fixture
def client():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.update(prev)


@pytest.fixture
def smtp(monkeypatch):
    server = FakeSmtp()
    production = {"ENVIRONMENT": "production", "SAML_SP_BASE_URL": BASE, "ZELQORA_ENC_KEY": "test-only-enc-key-0123456789abcdef0123"}
    for key, value in {**server.env(), **production}.items():
        monkeypatch.setenv(key, value)
    yield server
    server.shutdown()
    server.server_close()


def _account(**kw):
    org_id = f"org-reset-{uuid.uuid4().hex[:8]}"
    user_id, email = f"usr-{uuid.uuid4().hex[:12]}", f"user-{uuid.uuid4().hex[:10]}@acme.test"
    with SessionLocal() as db:
        ensure_orgs(db, org_id)
        db.add(UserDB(id=user_id, email=email, hashed_password=OLD_HASH, org_id=org_id, role="admin", **kw))
        db.commit()
    return SimpleNamespace(id=user_id, email=email, org_id=org_id)


@pytest.fixture
def user():
    return _account()


def _row(user):
    with SessionLocal() as db:
        return db.get(UserDB, user.id)


def _change(user, **values):
    with SessionLocal() as db:
        db.query(UserDB).filter(UserDB.id == user.id).update(values)
        db.commit()


def _audit(user, action):
    with SessionLocal() as db:
        rows = db.query(AuditLogDB).filter(AuditLogDB.org_id == user.org_id, AuditLogDB.action == action).all()
        return [(r.actor_email, r.target, r.result, r.details) for r in rows]


def _login(client, user, password=OLD):
    return client.post("/api/v1/auth/login", json={"email": user.email, "password": password})


def _me(client, token):
    return client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code


def _forgot(client, email):
    return client.post(FORGOT, json={"email": email})


def _token(message):
    link = urlparse(link_in(message))
    assert f"{link.scheme}://{link.netloc}{link.path}" == BASE + "/auth/reset"
    assert not link.query  # a query would reach servers and their logs
    return parse_qs(link.fragment)["token"][0]


def _link(client, smtp, user):
    assert _forgot(client, user.email).status_code == 202
    return _token(smtp.to(user.email)[-1])


def _reset(client, token, password=NEW):
    return client.post(RESET, json={"token": token, "password": password})


# --- the story -------------------------------------------------------------------------------------------------


def test_a_forgotten_password_is_replaced_and_every_session_ends(client, smtp, user):
    session = _login(client, user).json()
    stream = client.post("/api/v1/auth/stream-token", headers={"Authorization": f"Bearer {session['access_token']}"}).json()
    assert _me(client, session["access_token"]) == 200

    token = _link(client, smtp, user)
    done = _reset(client, token)
    assert (done.status_code, done.json()) == (200, {"email": user.email})  # and no session

    assert _login(client, user, OLD).status_code == 401
    assert _me(client, session["access_token"]) == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": session["refresh_token"]}).status_code == 401
    assert client.get("/api/v1/stream/events", params={"token": stream["stream_token"], "max_events": 1}).status_code == 401
    assert client.get("/metrics", headers={"Authorization": f"Bearer {session['access_token']}"}).status_code == 401
    fresh = _login(client, user, NEW).json()
    assert _me(client, fresh["access_token"]) == 200
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": fresh["refresh_token"]}).status_code == 200

    assert smtp.to(user.email)[-1]["Subject"] == "Your ZELQORA password was changed"
    assert _audit(user, "AUTH_PASSWORD_RESET_REQUEST") == [(None, user.id, "SUCCESS", "email=link")]
    assert _audit(user, "AUTH_PASSWORD_RESET") == [(user.email, user.id, "SUCCESS", "sessions_ended=true")]


def test_a_link_works_once_and_ends_the_other_links(client, smtp, user):
    first, second = _link(client, smtp, user), _link(client, smtp, user)
    assert _reset(client, second).status_code == 200
    for token in (first, second):
        res = _reset(client, token, "Yet-Another-One-31!")
        assert res.status_code == 400 and "already used" in res.json()["detail"]
    assert _login(client, user, NEW).status_code == 200


def test_of_two_resets_at_once_only_one_sets_its_password(user):
    # Both read the account before either wrote it.
    read = SimpleNamespace(id=user.id, session_version=0)
    with SessionLocal() as db:
        assert password_reset.set_password(db, db.get(UserDB, user.id), NEW) is True
    first = _row(user).hashed_password
    with SessionLocal() as db:
        assert password_reset.set_password(db, read, "Too-Late-Password-31!") is False
    assert (_row(user).hashed_password, _row(user).session_version) == (first, 1)


def test_a_second_factor_is_still_needed(client, smtp, user):
    with SessionLocal() as db:
        row = db.get(UserDB, user.id)
        secret = mfa_service.begin_enrollment(db, row)["secret"]
        recovery_codes = mfa_service.complete_enrollment(db, row, totp_at_step(secret, current_step()))
    before = _login(client, user).json()["mfa_token"]
    assert _reset(client, _link(client, smtp, user)).json() == {"email": user.email}
    signed_in = _login(client, user, NEW).json()
    assert signed_in["mfa_required"] is True and signed_in["access_token"] is None
    # A sign-in that was half done with the old password can't be finished.
    old = client.post("/api/v1/auth/mfa/verify", json={"mfa_token": before, "code": recovery_codes[0]})
    assert old.status_code == 401 and "expired" in old.json()["detail"]


# --- the request -----------------------------------------------------------------------------------------------


def test_the_answer_is_the_same_without_an_account(client, smtp, user):
    known, unknown = _forgot(client, user.email.upper()), _forgot(client, "nobody@acme.test")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json()) == (202, known.json())
    assert len(smtp.to(user.email)) == 1 and smtp.to("nobody@acme.test") == []


def test_one_account_gets_a_few_emails_an_hour_and_the_same_answer(client, smtp, user):
    codes = {_forgot(client, user.email).status_code for _ in range(password_reset.MAX_RESET_EMAILS_PER_HOUR + 2)}
    assert codes == {202}
    assert len(smtp.to(user.email)) == password_reset.MAX_RESET_EMAILS_PER_HOUR


def test_an_email_that_cant_be_sent_is_in_the_audit_log_only(client, smtp, user):
    smtp.refuses = True
    assert _forgot(client, user.email).status_code == 202
    assert _audit(user, "AUTH_PASSWORD_RESET_REQUEST") == [(None, user.id, "FAILURE", "email=link")]


def test_a_server_that_cant_send_the_link_says_so(client, smtp, user, monkeypatch):
    assert _forgot(client, "not an address").status_code == 400
    with monkeypatch.context() as m:
        m.delenv("SAML_SP_BASE_URL")
        assert _forgot(client, user.email).status_code == 503
    monkeypatch.delenv("SMTP_HOST")
    for environment in ("production", "development"):
        monkeypatch.setenv("ENVIRONMENT", environment)
        answers = [_forgot(client, a) for a in (user.email, "nobody@acme.test")]
        assert {a.status_code for a in answers} == {503} and "operator" in answers[0].json()["detail"]
        assert _forgot(client, "not an address").status_code == 400  # the request's fault, not the server's
    assert smtp.inbox == []


def test_the_request_shares_the_sign_in_rate_limit(client, smtp, monkeypatch):
    from app import main

    monkeypatch.setitem(main.RATE_LIMITS, "auth", 2)
    monkeypatch.setattr(main, "RATE_LIMITS", dict(main.RATE_LIMITS))
    codes = [_forgot(client, "nobody@acme.test").status_code for _ in range(60)]
    assert codes[-1] == 429


# --- accounts that get no link ---------------------------------------------------------------------------------


def _sso(user, enabled):
    with SessionLocal() as db:
        save_org_setting(user.org_id, OIDC_SETTING_KEY, {"enabled": enabled, "issuer_url": "https://idp.test", "client_id": "c"}, db=db)


@pytest.mark.parametrize("bound", [{"oidc_sub": "s", "oidc_issuer": "https://idp.test"}, {"scim_external_id": "e1"}])
def test_single_sign_on_accounts_get_no_link_while_it_is_on(client, smtp, bound):
    user = _account(**bound)
    _sso(user, True)
    _forgot(client, user.email)
    [message] = smtp.to(user.email)
    assert "single sign-on" in message.get_content() and link_in(message) == BASE
    _sso(user, False)
    assert _reset(client, _link(client, smtp, user)).status_code == 200


def test_a_suspended_account_gets_no_link(client, smtp, user):
    _change(user, is_active=False)
    _forgot(client, user.email)
    [message] = smtp.to(user.email)
    assert "suspended" in message.get_content() and "http" not in message.get_content()


@pytest.mark.parametrize("change", ["suspended", "single sign-on", "address", "deleted"])
def test_a_link_is_checked_again_when_it_is_used(client, smtp, user, change):
    token = _link(client, smtp, user)
    if change == "suspended":
        _change(user, is_active=False)
    elif change == "single sign-on":
        _change(user, oidc_sub="s")
        _sso(user, True)
    elif change == "address":
        _change(user, email=f"moved-{user.email}")
    else:
        with SessionLocal() as db:
            db.query(UserDB).filter(UserDB.id == user.id).delete()
            db.commit()
    assert _reset(client, token).status_code == 400
    if change != "deleted":
        assert _row(user).hashed_password == OLD_HASH


# --- the token -------------------------------------------------------------------------------------------------


def test_the_token_is_good_for_an_hour_and_for_nothing_else(client, smtp, user):
    token = _link(client, smtp, user)
    claims = decode_access_token(token)
    assert claims["token_type"] == "password_reset" and 3500 < claims["exp"] - time.time() <= 3600
    assert _me(client, token) == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": token}).status_code == 401
    assert client.get("/metrics", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.get("/api/v1/stream/events", params={"token": token, "max_events": 1}).status_code == 401
    assert client.post("/api/v1/auth/mfa/setup", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_no_other_token_resets_a_password(client, smtp, user):
    session = _login(client, user).json()
    claims = {"sub": user.id, "email": user.email, "sv": 0}
    expired = create_access_token({**claims, "token_type": "password_reset"}, timedelta(seconds=-1))
    for token in (session["access_token"], session["refresh_token"], expired, "x", create_refresh_token(claims)):
        assert _reset(client, token).status_code == 400
    assert _row(user).hashed_password == OLD_HASH


def test_the_new_password_follows_the_rules(client, smtp, user):
    token = _link(client, smtp, user)
    for bad in ("short", "password1234", f"{user.email.split('@')[0]}-31!"):
        res = _reset(client, token, bad)
        assert res.status_code == 422 and isinstance(res.json()["detail"], str)
    assert _reset(client, token).status_code == 200  # the link is still good


# --- a signed-in user changes it --------------------------------------------------------------------------------


def _change_password(client, token, current=OLD, password=NEW):
    body = {"current_password": current, "password": password}
    return client.post("/api/v1/auth/password/change", json=body, headers={"Authorization": f"Bearer {token}"})


def test_changing_the_password_keeps_this_device_and_ends_the_others(client, smtp, user):
    here, elsewhere = _login(client, user).json(), _login(client, user).json()
    link = _link(client, smtp, user)
    res = _change_password(client, here["access_token"])
    assert res.status_code == 200 and res.json()["user"]["email"] == user.email
    assert _me(client, res.json()["access_token"]) == 200
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": res.json()["refresh_token"]}).status_code == 200

    for session in (here, elsewhere):
        assert _me(client, session["access_token"]) == 401
        assert client.post("/api/v1/auth/refresh", json={"refresh_token": session["refresh_token"]}).status_code == 401
    assert _reset(client, link).status_code == 400  # a reset link sent before ends too
    assert _login(client, user, OLD).status_code == 401 and _login(client, user, NEW).status_code == 200
    message = smtp.to(user.email)[-1]
    assert message["Subject"] == "Your ZELQORA password was changed"
    assert "every other device" in message.get_content() and "somebody else knew your password" in message.get_content()
    assert _audit(user, "AUTH_PASSWORD_CHANGE") == [(user.email, user.id, "SUCCESS", "sessions_ended=true")]


def test_a_refused_change_changes_nothing(client, user):
    token = _login(client, user).json()["access_token"]
    assert client.post("/api/v1/auth/password/change", json={"current_password": OLD, "password": NEW}).status_code == 401
    wrong = _change_password(client, token, current="Not-My-Password-31!")
    assert (wrong.status_code, wrong.json()["detail"]) == (400, "That isn't your current password.")
    for bad in ("short", "password1234", f"{user.email.split('@')[0]}-31!", OLD):
        res = _change_password(client, token, password=bad)
        assert res.status_code == 422 and isinstance(res.json()["detail"], str)
    assert (_row(user).hashed_password, _row(user).session_version) == (OLD_HASH, 0)
    assert _me(client, token) == 200
    assert [a[2] for a in _audit(user, "AUTH_PASSWORD_CHANGE")] == ["FAILURE"]


def test_a_stolen_session_cant_guess_the_password(client, user):
    token = _login(client, user).json()["access_token"]
    codes = [_change_password(client, token, current=f"Guess-Number-{n}-31!").status_code for n in range(6)]
    assert codes == [400] * 5 + [429]
    assert _change_password(client, token).status_code == 429  # the right one too, until the wait is over
    assert _login(client, user).status_code == 429


def test_single_sign_on_only_users_are_told_they_have_no_password(client):
    user = _account(oidc_sub="s", oidc_issuer="https://idp.test")
    token = create_access_token({"sub": user.id, "email": user.email, "org_id": user.org_id, "role": "admin", "sv": 0})
    refused = _change_password(client, token, current="Whatever-This-Is-31!")
    assert refused.status_code == 400 and "you have no password here" in refused.json()["detail"]


def test_a_change_is_no_way_around_required_mfa(client, user):
    """A session from before the organization required MFA can't be renewed: changing the password mustn't do it either."""
    token = _login(client, user).json()["access_token"]
    with SessionLocal() as db:
        mfa_service.set_org_requires_mfa(db, user.org_id, True)
    refused = _change_password(client, token)
    assert refused.status_code == 403 and "requires MFA" in refused.json()["detail"]
    assert _row(user).hashed_password == OLD_HASH


def test_a_change_works_on_a_server_without_email(client, user):
    token = _login(client, user).json()["access_token"]
    assert _change_password(client, token).status_code == 200


# --- sessions --------------------------------------------------------------------------------------------------


def test_sessions_from_before_the_upgrade_keep_working(client, user):
    claims = {"sub": user.id, "email": user.email, "org_id": user.org_id, "role": "admin"}
    assert _me(client, create_access_token(claims)) == 200
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": create_refresh_token(claims)}).status_code == 200
    _change(user, session_version=1)
    assert _me(client, create_access_token(claims)) == 401


def test_open_streams_and_consoles_end_too(client, user):
    token = _login(client, user).json()["access_token"]
    assert _may_keep_streaming(user.id, user.org_id, 0) is True
    assert _is_active_admin(user.id, user.org_id, 0) is True
    url = "/api/v1/terminal/ws"
    with client.websocket_connect(url, headers={"Authorization": f"Bearer {token}"}) as ws:
        assert "Fleet Console" in ws.receive_json()["data"]
        _change(user, session_version=1)
        ws.send_json({"command": "help"})
        texts = []
        with pytest.raises(WebSocketDisconnect):
            while True:
                texts.append(ws.receive_json()["data"])
        assert "Your access has ended" in texts[-1]
    with client.websocket_connect(url, headers={"Authorization": f"Bearer {token}"}) as ws:
        assert "Access Denied" in ws.receive_json()["data"]
    assert _may_keep_streaming(user.id, user.org_id, 0) is False


# --- the operator's command and the migration ------------------------------------------------------------------


def test_the_operator_sets_a_password_without_email(client, monkeypatch, capsys, user):
    def run(email, password):
        monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
        return manage_users.main(["set-password", email, "--password-stdin"])

    token = _login(client, user).json()["access_token"]
    assert run(user.email, "password1234") == 1 and "too common" in capsys.readouterr().err
    assert run("nobody@acme.test", NEW) == 1 and "no account" in capsys.readouterr().err
    assert run(user.email.upper(), NEW) == 0 and "sessions ended" in capsys.readouterr().out
    assert _me(client, token) == 401 and _login(client, user, NEW).status_code == 200
    assert _audit(user, "AUTH_PASSWORD_RESET") == [("ZELQORA operator", user.id, "SUCCESS", "sessions_ended=true")]


def test_migration_028_starts_every_account_at_version_0(tmp_path, monkeypatch):
    from pathlib import Path

    from alembic.config import Config

    from alembic import command

    backend = Path(__file__).resolve().parents[1]
    path = tmp_path / "m028.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path.as_posix()}")
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(cfg, "027_email_verification")
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO organizations (id, name, created_at) VALUES ('org-x', 'X', '2026-01-01')")
        conn.execute("INSERT INTO users (id, email, hashed_password, org_id, role, mfa_enabled) VALUES ('u', 'a@x.test', 'h', 'org-x', 'admin', 0)")
    command.upgrade(cfg, "028_session_version")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT id, session_version FROM users").fetchall() == [("u", 0)]
    command.downgrade(cfg, "027_email_verification")
    command.upgrade(cfg, "028_session_version")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT id, session_version FROM users").fetchall() == [("u", 0)]
