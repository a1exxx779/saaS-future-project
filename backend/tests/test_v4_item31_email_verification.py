"""Email confirmation at sign-up and emailed invites (roadmap item 31), against a real (local) SMTP server."""

import io
import sqlite3
import uuid
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import manage_users
from app.core.security import create_access_token
from app.core.time_utils import utc_now
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, OrganizationDB, OrgInviteDB, PendingSignupDB, UserDB
from app.main import app
from app.services import mfa_service, signup
from tests.db_cleanup import ensure_orgs
from tests.fake_smtp import FakeSmtp, link_in

BASE = "https://zelqora.test"
PASSWORD = "Correct-Horse-31!"
OTHER_PASSWORD = "Strangers-Choice-31!"
PRODUCTION = {"ENVIRONMENT": "production", "SAML_SP_BASE_URL": BASE}


@pytest.fixture
def client():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.update(prev)


@pytest.fixture
def smtp(monkeypatch):
    """A production server that can send email."""
    server = FakeSmtp()
    for key, value in {**server.env(), **PRODUCTION}.items():
        monkeypatch.setenv(key, value)
    yield server
    server.shutdown()
    server.server_close()


def _mail(name="user"):
    return f"{name}-{uuid.uuid4().hex[:10]}@acme.test"


def _register(client, email, password=PASSWORD, **kw):
    return client.post("/api/v1/auth/register", json={"email": email, "password": password, "full_name": "Ana Pop", **kw})


def _confirm(client, token, password=PASSWORD):
    return client.post("/api/v1/auth/register/confirm", json={"token": token, "password": password})


def _login(client, email, password=PASSWORD):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def _token(message, path="/auth/confirm"):
    link = urlparse(link_in(message))
    assert f"{link.scheme}://{link.netloc}{link.path}" == BASE + path
    assert not link.query  # a query would reach servers and their logs
    return parse_qs(link.fragment)["token"][0]


def _user(email):
    with SessionLocal() as db:
        return db.query(UserDB).filter(UserDB.email == email).first()


def _pending(email):
    with SessionLocal() as db:
        return db.query(PendingSignupDB).filter(PendingSignupDB.email == email).all()


def _change(model, row_id, **values):
    with SessionLocal() as db:
        db.query(model).filter(model.id == row_id).update(values)
        db.commit()


def _audit(org_id, action):
    with SessionLocal() as db:
        rows = db.query(AuditLogDB).filter(AuditLogDB.org_id == org_id, AuditLogDB.action == action).all()
        return [(r.actor_email, r.target, r.details) for r in rows]


@pytest.fixture
def org():
    org_id = f"org-mail-{uuid.uuid4().hex[:8]}"
    email = _mail("admin")
    with SessionLocal() as db:
        ensure_orgs(db, org_id)
        db.add(UserDB(id=f"usr-{uuid.uuid4().hex[:12]}", email=email, hashed_password="x", org_id=org_id, role="admin"))
        db.commit()
        admin = db.query(UserDB).filter(UserDB.email == email).one()
        claims = {"sub": admin.id, "email": email, "org_id": org_id, "role": "admin"}
    return SimpleNamespace(id=org_id, admin=email, h={"Authorization": f"Bearer {create_access_token(claims)}"})


def _invite(client, org, email=None, **kw):
    res = client.post("/api/v1/org/invites", headers=org.h, json={"email": email, "role": "operator", **kw})
    assert res.status_code == 200, res.text
    return res.json()


def _invite_row(invite):
    with SessionLocal() as db:
        return db.get(OrgInviteDB, invite["invite_id"])


# --- sign-up ---------------------------------------------------------------------------------------------------


def test_nothing_is_created_until_the_address_is_confirmed(client, smtp):
    email = _mail()
    with SessionLocal() as db:
        orgs = db.query(OrganizationDB).count()
    res = _register(client, email.upper())
    assert res.status_code == 200
    assert res.json()["email_confirmation_required"] is True
    assert (res.json()["access_token"], res.json()["user"]) == (None, None)
    with SessionLocal() as db:
        assert db.query(OrganizationDB).count() == orgs
    assert _user(email) is None

    # Signing in too early says what is missing, to whoever knows the password only.
    early = _login(client, email)
    assert early.status_code == 403 and "Confirm your email address" in early.json()["detail"]
    assert _login(client, email, OTHER_PASSWORD).status_code == 401

    [message] = smtp.to(email)
    assert message["From"] == "ZELQORA <no-reply@zelqora.test>"
    token = _token(message)
    assert token not in str([vars(p) for p in _pending(email)])  # only its hash is stored
    done = _confirm(client, token)
    assert done.status_code == 200, done.text
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {done.json()['access_token']}"}).json()
    assert (me["email"], me["role"], me["full_name"]) == (email, "admin", "Ana Pop")
    assert _login(client, email).status_code == 200
    assert _audit(me["org_id"], "AUTH_REGISTER") == [(email, me["id"], "role=admin, email_confirmed=true")]

    again = _confirm(client, token)
    assert again.status_code == 400 and "already used" in again.json()["detail"]
    assert _pending(email) == []


def test_the_link_alone_doesnt_confirm_a_strangers_sign_up(client, smtp):
    """Somebody signs up with another person's address. Its owner opens the link but doesn't know the password."""
    email = _mail("owner")
    _register(client, email, OTHER_PASSWORD)
    strangers = _token(smtp.to(email)[0])
    assert _confirm(client, strangers, PASSWORD).status_code == 401
    assert _user(email) is None

    # The address isn't taken: the owner signs up, confirms, and the stranger's sign-up is over.
    assert _register(client, email).status_code == 200
    assert _confirm(client, _token(smtp.to(email)[1])).status_code == 200
    assert _confirm(client, strangers, OTHER_PASSWORD).status_code == 400
    assert _login(client, email, OTHER_PASSWORD).status_code == 401
    assert _login(client, email).status_code == 200


def test_guessing_the_password_on_a_link_is_locked_out(client, smtp):
    email = _mail()
    _register(client, email)
    token = _token(smtp.to(email)[0])
    codes = [_confirm(client, token, f"Wrong-Guess-Number-{i}").status_code for i in range(6)]
    assert codes[0] == 401 and codes[-1] == 429
    assert _confirm(client, token).status_code == 429


def test_a_link_expires_after_24_hours(client, smtp):
    email = _mail()
    _register(client, email)
    [row] = _pending(email)
    assert row.expires_at - row.created_at == timedelta(hours=24)
    _change(PendingSignupDB, row.id, expires_at=utc_now() - timedelta(seconds=1))
    res = _confirm(client, _token(smtp.to(email)[0]))
    assert res.status_code == 400 and "expired" in res.json()["detail"]
    assert _login(client, email).status_code == 401
    with SessionLocal() as db:
        assert signup.purge_expired_signups(db) >= 1
    assert _pending(email) == []


def test_the_answer_doesnt_tell_whether_an_address_has_an_account(client, smtp, org):
    taken, free = org.admin, _mail()
    first, second = _register(client, taken), _register(client, free)
    assert (first.status_code, first.json()) == (second.status_code, second.json())
    assert _login(client, taken).json() == _login(client, free).json()

    [notice] = smtp.to(taken)
    assert notice["Subject"] == "You already have a ZELQORA account"
    assert link_in(notice) == BASE  # no way to confirm
    assert _user(taken).hashed_password == "x"


def test_one_address_gets_a_few_emails_an_hour(client, smtp, org):
    for email in (_mail(), org.admin):
        codes = [_register(client, email).status_code for _ in range(signup.MAX_SIGNUP_EMAILS_PER_HOUR + 1)]
        assert codes == [200] * signup.MAX_SIGNUP_EMAILS_PER_HOUR + [429]
        assert len(smtp.to(email)) == signup.MAX_SIGNUP_EMAILS_PER_HOUR
        _change(PendingSignupDB, _pending(email)[0].id, created_at=utc_now() - timedelta(minutes=61))
        assert _register(client, email).status_code == 200


def test_an_email_that_cant_be_sent_is_reported(client, smtp):
    email = _mail()
    smtp.refuses = True
    res = _register(client, email)
    assert res.status_code == 502 and "couldn't be sent" in res.json()["detail"]
    assert "550" not in res.text and _pending(email) == []
    smtp.refuses = False
    assert _register(client, email).status_code == 200


@pytest.mark.parametrize("email", ["a b@acme.test", "x\r\nBcc: v@acme.test", "Ana <ana@acme.test>", "a@acme.test,b@acme.test"])
def test_only_one_plain_address_is_written_to(client, smtp, email):
    assert _register(client, email).status_code == 400
    assert smtp.inbox == []


def test_a_link_opened_twice_at_once_makes_one_account(client, smtp):
    email = _mail()
    _register(client, email)
    token = _token(smtp.to(email)[0])
    [row] = _pending(email)
    # What the second request read before the first one finished.
    read = SimpleNamespace(id=row.id, email=email, hashed_password=row.hashed_password, full_name=None, invite_id=None)
    assert _confirm(client, token).status_code == 200
    with SessionLocal() as db, pytest.raises(HTTPException) as exc:
        signup.confirm_signup(db, read)
    assert exc.value.status_code == 400 and "already used" in exc.value.detail
    with SessionLocal() as db:
        assert db.query(UserDB).filter(UserDB.email == email).count() == 1


# --- servers without email -------------------------------------------------------------------------------------


def test_a_live_server_without_email_signs_nobody_up(client, monkeypatch, org):
    invite = _invite(client, org)
    monkeypatch.setenv("ENVIRONMENT", "production")
    for extra in ({}, {"invite_token": invite["invite_token"]}):
        email = _mail()
        res = _register(client, email, **extra)
        assert res.status_code == 503 and "SMTP_HOST" in res.json()["detail"]
        assert _user(email) is None and _pending(email) == []
    assert _invite_row(invite).used_at is None


def test_a_live_server_without_its_public_address_says_so(client, smtp, monkeypatch):
    monkeypatch.delenv("SAML_SP_BASE_URL")
    email = _mail()
    res = _register(client, email)
    assert res.status_code == 503 and "SAML_SP_BASE_URL" in res.json()["detail"]
    assert _pending(email) == [] and smtp.inbox == []


def test_development_signs_up_at_once_without_email(client, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    email = _mail()
    assert _register(client, email).json()["access_token"]
    res = _register(client, email)
    assert res.status_code == 400 and "already exists" in res.json()["detail"]


def test_the_demo_admin_needs_no_mailbox_in_development_only(client, smtp, monkeypatch):
    with SessionLocal() as db:
        had = db.query(UserDB).filter(UserDB.email == signup.DEMO_ADMIN_EMAIL).first()
    if had is None:
        assert _register(client, signup.DEMO_ADMIN_EMAIL).json()["email_confirmation_required"] is True
        monkeypatch.setenv("ENVIRONMENT", "development")
        assert _register(client, signup.DEMO_ADMIN_EMAIL).json()["access_token"]
    monkeypatch.setenv("ENVIRONMENT", "development")
    assert _register(client, _mail()).json()["email_confirmation_required"] is True


# --- invites ---------------------------------------------------------------------------------------------------


def test_the_shown_invite_token_still_needs_a_confirmed_address(client, smtp, org):
    invite, email = _invite(client, org), _mail()
    assert (invite["emailed"], invite["email_problem"]) == (False, None)  # no address to send it to
    res = _register(client, email, invite_token=invite["invite_token"])
    assert res.json()["email_confirmation_required"] is True
    assert _invite_row(invite).used_at is None  # an unconfirmed sign-up doesn't use the invite up
    done = _confirm(client, _token(smtp.to(email)[0]))
    assert (done.json()["user"]["org_id"], done.json()["user"]["role"]) == (org.id, "operator")
    assert _invite_row(invite).used_at is not None


def test_an_emailed_invite_signs_up_in_one_step(client, smtp, org):
    email = _mail("invited")
    invite = _invite(client, org, email.upper())
    assert (invite["emailed"], invite["email_problem"]) == (True, None)
    [message] = smtp.to(email)
    assert org.admin in message.get_content() and "as operator" in message.get_content()
    link = parse_qs(urlparse(link_in(message)).fragment)
    token = _token(message, "/auth/invite")
    assert link["email"] == [email]
    assert token != invite["invite_token"]  # the admin never sees the one that proves the address
    assert token not in str(client.get("/api/v1/org/invites", headers=org.h).json())

    assert _register(client, _mail(), invite_token=token).status_code == 403
    done = _register(client, email, invite_token=token)
    assert (done.json()["user"]["org_id"], done.json()["user"]["role"]) == (org.id, "operator")
    assert len(smtp.to(email)) == 1
    assert _register(client, email, invite_token=token).status_code == 400  # used
    assert any("emailed=true" in (d or "") for _, _, d in _audit(org.id, "ORG_INVITE_CREATE"))


def test_the_shown_token_of_an_emailed_invite_doesnt_prove_the_address(client, smtp, org):
    """An admin who invites a colleague can't make the account in their name."""
    email = _mail("colleague")
    invite = _invite(client, org, email)
    res = _register(client, email, invite_token=invite["invite_token"])
    assert res.json()["email_confirmation_required"] is True and _user(email) is None


def test_an_emailed_invite_works_after_email_is_switched_off(client, smtp, org, monkeypatch):
    email = _mail()
    _invite(client, org, email)
    token = _token(smtp.to(email)[0], "/auth/invite")
    monkeypatch.delenv("SMTP_HOST")
    assert _register(client, email, invite_token=token).json()["user"]["org_id"] == org.id


@pytest.mark.parametrize("change", ["revoked", "expired", "used"])
def test_an_invite_must_still_be_open_when_the_address_is_confirmed(client, smtp, org, change):
    invite, email = _invite(client, org), _mail()
    _register(client, email, invite_token=invite["invite_token"])
    if change == "revoked":
        assert client.delete(f"/api/v1/org/invites/{invite['invite_id']}", headers=org.h).status_code == 200
    else:
        _change(OrgInviteDB, invite["invite_id"], **{"expired": {"expires_at": utc_now()}, "used": {"used_at": utc_now()}}[change])
    res = _confirm(client, _token(smtp.to(email)[0]))
    assert res.status_code == 400 and "invite" in res.json()["detail"]
    assert _user(email) is None


def test_a_full_plan_leaves_the_link_usable(client, smtp, org, monkeypatch):
    invite, email = _invite(client, org), _mail()
    _register(client, email, invite_token=invite["invite_token"])
    token = _token(smtp.to(email)[0])

    def full(*_a):
        raise HTTPException(status_code=402, detail="full")

    with monkeypatch.context() as m:
        m.setattr(signup, "require_room_for_user", full)
        assert _confirm(client, token).status_code == 402
    assert _user(email) is None and _invite_row(invite).used_at is None
    assert _confirm(client, token).status_code == 200


def test_an_organization_that_requires_mfa_still_does(client, smtp, org):
    with SessionLocal() as db:
        mfa_service.set_org_requires_mfa(db, org.id, True)
    invite, email = _invite(client, org), _mail()
    _register(client, email, invite_token=invite["invite_token"])
    done = _confirm(client, _token(smtp.to(email)[0])).json()
    assert done["mfa_enrollment_required"] is True and done["access_token"] is None


def test_an_invite_that_cant_be_emailed_is_still_made(client, smtp, org, monkeypatch):
    smtp.refuses = True
    invite = _invite(client, org, _mail())
    assert invite["emailed"] is False and "couldn't be sent" in invite["email_problem"] and invite["invite_token"]
    monkeypatch.delenv("SAML_SP_BASE_URL")
    assert "SAML_SP_BASE_URL" in _invite(client, org, _mail())["email_problem"]
    monkeypatch.delenv("SMTP_HOST")
    without = _invite(client, org, _mail())
    assert (without["emailed"], without["email_problem"]) == (False, None)


def test_invite_emails_are_limited_even_if_invites_are_revoked(client, smtp, org, monkeypatch):
    email = _mail()
    for _ in range(signup.MAX_INVITE_EMAILS_PER_ADDRESS):
        invite = _invite(client, org, email)
        assert invite["emailed"] is True
        client.delete(f"/api/v1/org/invites/{invite['invite_id']}", headers=org.h)
    refused = _invite(client, org, email)
    assert refused["emailed"] is False and "several invites" in refused["email_problem"]
    monkeypatch.setattr(signup, "MAX_INVITE_EMAILS_PER_DAY", signup.MAX_INVITE_EMAILS_PER_ADDRESS)
    assert "a day" in _invite(client, org, _mail())["email_problem"]
    assert len(smtp.inbox) == signup.MAX_INVITE_EMAILS_PER_ADDRESS


def test_an_invite_email_holds_no_text_the_inviter_wrote(client, smtp, org):
    with SessionLocal() as db:
        db.get(OrganizationDB, org.id).name = "Win a prize at http://evil.test"
        db.query(UserDB).filter(UserDB.email == org.admin).update({"full_name": "http://evil.test"})
        db.commit()
    email = _mail()
    _invite(client, org, email)
    assert "evil.test" not in smtp.to(email)[0].as_string()


def test_an_invite_needs_a_real_address(client, org):
    res = client.post("/api/v1/org/invites", headers=org.h, json={"email": "not an address", "role": "viewer"})
    assert res.status_code == 400


# --- the operator's command ------------------------------------------------------------------------------------


def _create_user(monkeypatch, *args, password=PASSWORD):
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    return manage_users.main(["create", *args, "--password-stdin"])


def test_the_operator_creates_accounts_without_email(client, monkeypatch, capsys, org):
    monkeypatch.setenv("ENVIRONMENT", "production")
    first, second = _mail("first"), _mail("second")
    assert _create_user(monkeypatch, first) == 0
    assert _user(first).role == "admin" and _user(first).org_id not in ("org-default", org.id)
    assert _login(client, first).status_code == 200
    assert _create_user(monkeypatch, second, "--org", org.id) == 0
    assert (_user(second).org_id, _user(second).role) == (org.id, "viewer")
    assert _audit(org.id, "AUTH_REGISTER") == [("ZELQORA operator", _user(second).id, "role=viewer, created_by_operator=true")]

    capsys.readouterr()
    assert _create_user(monkeypatch, first) == 1
    assert "already has an account" in capsys.readouterr().err
    assert _create_user(monkeypatch, _mail(), password="short-pw") == 1
    err = capsys.readouterr().err
    assert "12 characters" in err and "short-pw" not in err
    assert _create_user(monkeypatch, _mail(), "--org", "org-nope") == 1
    assert "no organization" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        manage_users.main(["create", _mail(), "--role", "admin"])


# --- migration -------------------------------------------------------------------------------------------------


def test_migration_027_keeps_accounts_and_invites(tmp_path, monkeypatch):
    from pathlib import Path

    from alembic.config import Config

    from alembic import command

    backend = Path(__file__).resolve().parents[1]
    path = tmp_path / "m027.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path.as_posix()}")
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(cfg, "026_scim_provisioning")
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO organizations (id, name, created_at) VALUES ('org-x', 'X', '2026-01-01')")
        conn.execute("INSERT INTO users (id, email, hashed_password, org_id, role, mfa_enabled) VALUES ('u', 'a@x.test', 'h', 'org-x', 'admin', 0)")
        conn.execute("INSERT INTO org_invites (id, org_id, role, token_hash, expires_at) VALUES ('i', 'org-x', 'viewer', 't', '2027-01-01')")

    def columns(table):
        with sqlite3.connect(path) as conn:
            return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}

    command.upgrade(cfg, "027_email_verification")
    assert "email_token_hash" in columns("org_invites") and "token_hash" in columns("pending_signups")
    command.downgrade(cfg, "026_scim_provisioning")
    assert "email_token_hash" not in columns("org_invites") and columns("pending_signups") == set()
    command.upgrade(cfg, "027_email_verification")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT id FROM users").fetchall() == [("u",)]
        assert conn.execute("SELECT id, token_hash, email_token_hash FROM org_invites").fetchall() == [("i", "t", None)]
