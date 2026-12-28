"""The server's operator invites somebody to start an organization of their own (v5 item 24)."""

import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, inspect

import tests.test_v4_item22d_scim as provisioning
import tests.test_v4_item31_email_verification as mail
from app.core.security import create_access_token
from app.core.time_utils import utc_now
from app.db.database import SessionLocal
from app.db.models import ClusterDB, NewOrgInviteDB, OrganizationDB, OrgInviteDB, UserDB
from app.services import org_deletion, signup
from app.services.org_admin_service import follow_changed_email, revoke_open_invites_of
from app.services.server_operator import operator_emails
from app.services.sso_accounts import sign_in_sso_identity
from tests.fake_smtp import link_in
from tests.test_v4_item31_email_verification import client, org, smtp  # noqa: F401

URL = "/api/v1/operator/organization-invites"


@pytest.fixture
def operator(org, monkeypatch):  # noqa: F811
    """An invite-only server, as on Render, run by the admin of `org`."""
    monkeypatch.setenv("SIGNUP_INVITE_ONLY", "true")
    monkeypatch.setenv("OPERATOR_EMAILS", f"somebody@else.test, {org.admin.upper()}")
    return org


def _invite(client, operator, email, name="Acme Ltd", **kw):  # noqa: F811
    res = client.post(URL, headers=operator.h, json={"email": email, "org_name": name, **kw})
    assert res.status_code == 200, res.text
    return res.json()


def _row(invite):
    with SessionLocal() as db:
        return db.get(NewOrgInviteDB, invite["id"])


def _person(org_id, role="admin", email=None):
    with SessionLocal() as db:
        user = UserDB(id=f"usr-{uuid.uuid4().hex[:12]}", email=email or mail._mail(role), hashed_password="x", org_id=org_id, role=role)
        db.add(user)
        db.commit()
        claims = {"sub": user.id, "email": user.email, "org_id": org_id, "role": role}
    return SimpleNamespace(id=org_id, admin=claims["email"], h={"Authorization": f"Bearer {create_access_token(claims)}"})


# --- the invite ------------------------------------------------------------------------------------------------


def test_the_invited_person_gets_an_empty_organization_of_their_own(client, smtp, operator):  # noqa: F811
    with SessionLocal() as db:
        db.add(ClusterDB(id=f"c-{uuid.uuid4().hex[:8]}", org_id=operator.id, name="operators-cluster"))
        db.commit()
    email = mail._mail("customer")
    invite = _invite(client, operator, email.upper(), "  Acme \n  Ltd ")
    assert (invite["email"], invite["org_name"], invite["emailed"], invite["email_problem"]) == (email, "Acme Ltd", True, None)

    [message] = smtp.to(email)
    text = " ".join(message.get_content().split())
    assert operator.admin in text and "an organization of your own" in text and "join their organization" not in text
    assert parse_qs(urlparse(link_in(message)).fragment)["new_org"] == ["1"]
    token = mail._token(message, "/auth/invite")
    assert token != invite["invite_token"]  # the operator never sees the one that proves the address

    done = mail._register(client, email, invite_token=token)
    assert done.status_code == 200, done.text
    user = done.json()["user"]
    assert user["org_id"] != operator.id and user["role"] == "admin" and user["can_invite_organizations"] is False
    with SessionLocal() as db:
        made = db.get(OrganizationDB, user["org_id"])
        assert (made.name, made.plan) == ("Acme Ltd", "free")
    row = _row(invite)
    assert row.used_at is not None and row.org_id == user["org_id"]

    theirs = {"Authorization": f"Bearer {done.json()['access_token']}"}
    assert client.get("/api/v1/clusters", headers=theirs).json() == []
    assert [m["email"] for m in client.get("/api/v1/org/members", headers=theirs).json()["members"]] == [email]
    assert email not in client.get("/api/v1/org/members", headers=operator.h).text
    assert client.get(URL, headers=theirs).status_code == 403


def test_it_works_once_and_only_for_its_address(client, smtp, operator):  # noqa: F811
    email = mail._mail("customer")
    _invite(client, operator, email)
    token = mail._token(smtp.to(email)[0], "/auth/invite")
    assert mail._register(client, mail._mail(), invite_token=token).status_code == 403
    assert mail._register(client, email, invite_token=token).status_code == 200
    assert mail._register(client, email, invite_token=token).status_code == 400


def test_the_shown_token_needs_a_confirmed_address(client, smtp, operator):  # noqa: F811
    email = mail._mail("customer")
    invite = _invite(client, operator, email)
    res = mail._register(client, email, invite_token=invite["invite_token"])
    assert res.json()["email_confirmation_required"] is True and mail._user(email) is None
    assert _row(invite).used_at is None
    done = mail._confirm(client, mail._token(smtp.to(email)[-1]))
    assert done.status_code == 200, done.text
    assert done.json()["user"]["org_id"] == _row(invite).org_id != operator.id


@pytest.mark.parametrize("change", ["withdrawn", "expired"])
def test_an_invite_must_still_be_open(client, smtp, operator, change):  # noqa: F811
    email = mail._mail("customer")
    invite = _invite(client, operator, email)
    emailed = mail._token(smtp.to(email)[0], "/auth/invite")
    mail._register(client, email, invite_token=invite["invite_token"])
    confirm = mail._token(smtp.to(email)[-1])
    if change == "withdrawn":
        assert client.delete(f"{URL}/{invite['id']}", headers=operator.h).status_code == 200
        assert client.delete(f"{URL}/{invite['id']}", headers=operator.h).status_code == 404
    else:
        mail._change(NewOrgInviteDB, invite["id"], expires_at=utc_now() - timedelta(seconds=1))
    assert mail._register(client, email, invite_token=emailed).status_code == 400
    assert mail._confirm(client, confirm).status_code == 400
    assert mail._user(email) is None


def test_nothing_is_kept_when_the_account_cannot_be_made(client, smtp, operator, monkeypatch):  # noqa: F811
    """The address got an account at the same moment: no organization without anybody in it, and the invite isn't used up."""
    email = mail._mail("customer")
    invite = _invite(client, operator, email)
    _person(operator.id, email=email)
    with SessionLocal() as db:
        before = db.query(OrganizationDB).count()
        with pytest.raises(HTTPException):
            signup.create_account(db, email=email, hashed_password="x", full_name="Ana", invite=db.get(NewOrgInviteDB, invite["id"]))
        assert db.query(OrganizationDB).count() == before
    assert (_row(invite).used_at, _row(invite).org_id) == (None, None)


def test_a_used_invite_cannot_be_withdrawn(client, smtp, operator):  # noqa: F811
    email = mail._mail("customer")
    invite = _invite(client, operator, email)
    mail._register(client, email, invite_token=mail._token(smtp.to(email)[0], "/auth/invite"))
    res = client.delete(f"{URL}/{invite['id']}", headers=operator.h)
    assert res.status_code == 400 and "already used" in res.json()["detail"]
    assert _row(invite) is not None


@pytest.mark.parametrize("body, status", [
    ({"email": "not an address", "org_name": "Acme"}, 400),
    ({"email": "a@acme.test", "org_name": "   "}, 400),
    ({"email": "a@acme.test", "org_name": "x" * 101}, 400),
    ({"email": "a@acme.test", "org_name": "Ac\u200bme"}, 400),  # an invisible character
    ({"email": "a@acme.test", "org_name": "Ac\x00me"}, 400),
    ({"email": "a@acme.test"}, 422),
    ({"org_name": "Acme"}, 422),
    ({"email": "a@acme.test", "org_name": "Acme", "expires_hours": 0}, 422),
    ({"email": "a@acme.test", "org_name": "Acme", "expires_hours": 721}, 422),
])
def test_what_is_refused(client, smtp, operator, body, status):  # noqa: F811
    assert client.post(URL, headers=operator.h, json=body).status_code == status
    assert smtp.to("a@acme.test") == []


def test_an_address_with_an_account_is_refused_with_what_to_do(client, smtp, operator):  # noqa: F811
    colleague = _person(operator.id, "viewer")
    res = client.post(URL, headers=operator.h, json={"email": colleague.admin, "org_name": "Acme"})
    assert res.status_code == 409 and "already has an account" in res.json()["detail"]


def test_both_kinds_of_invite_share_the_email_limits(client, smtp, operator, monkeypatch):  # noqa: F811
    monkeypatch.setattr(signup, "MAX_INVITE_EMAILS_PER_ADDRESS", 2)
    email = mail._mail("customer")
    mail._invite(client, operator, email)
    assert _invite(client, operator, email)["emailed"] is True
    refused = _invite(client, operator, email)
    assert refused["emailed"] is False and "several invites" in refused["email_problem"]


def test_it_is_in_the_operators_audit_log_and_takes_no_place_in_their_plan(client, smtp, operator):  # noqa: F811
    email = mail._mail("customer")
    invite = _invite(client, operator, email)
    client.delete(f"{URL}/{invite['id']}", headers=operator.h)
    [(who, target, details)] = mail._audit(operator.id, "NEW_ORG_INVITE_CREATE")
    assert (who, target) == (operator.admin, email) and "organization=Acme Ltd" in details and "emailed=true" in details
    assert [t for _, t, _ in mail._audit(operator.id, "NEW_ORG_INVITE_REVOKE")] == [email]
    _invite(client, operator, email)
    assert client.get("/api/v1/org/plan", headers=operator.h).json()["usage"]["open_invites"] == 0
    assert client.get("/api/v1/org/invites", headers=operator.h).json()["invites"] == []


def test_the_list_shows_no_token(client, smtp, operator):  # noqa: F811
    invite = _invite(client, operator, mail._mail("customer"))
    listed = client.get(URL, headers=operator.h)
    [mine] = [i for i in listed.json()["invites"] if i["id"] == invite["id"]]
    assert set(mine) == {"id", "email", "org_name", "created_by", "created_at", "expires_at", "used_at"}
    assert invite["invite_token"] not in listed.text and "hash" not in listed.text


def test_an_older_server_refuses_the_invite(client, smtp, operator):  # noqa: F811
    """After going back to a version from before this feature, only `org_invites` is looked up: the customer must not land
    in the operator's organization."""
    invite = _invite(client, operator, mail._mail("customer"))
    with SessionLocal() as db:
        assert db.query(OrgInviteDB).filter(OrgInviteDB.token_hash == signup._hash(invite["invite_token"])).first() is None
        assert db.get(OrgInviteDB, invite["id"]) is None


# --- who may ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("setting", [None, "", " , ", "other@acme.test", "@acme.test", "*", "*@acme.test"])
def test_an_admin_the_setting_does_not_name_may_not(client, org, monkeypatch, setting):  # noqa: F811
    if setting is None:
        monkeypatch.delenv("OPERATOR_EMAILS", raising=False)
    else:
        monkeypatch.setenv("OPERATOR_EMAILS", setting)
    assert client.get("/api/v1/auth/me", headers=org.h).json()["can_invite_organizations"] is False
    body = {"email": "a@acme.test", "org_name": "Acme"}
    for res in (client.get(URL, headers=org.h), client.post(URL, headers=org.h, json=body), client.delete(f"{URL}/x", headers=org.h)):
        assert res.status_code == 403


def test_the_operator_is_told_they_may(client, operator):  # noqa: F811
    assert client.get("/api/v1/auth/me", headers=operator.h).json()["can_invite_organizations"] is True


def test_another_admin_of_the_same_organization_may_not(client, operator):  # noqa: F811
    other = _person(operator.id, "admin")
    assert client.get(URL, headers=other.h).status_code == 403


@pytest.mark.parametrize("role", ["viewer", "operator"])
def test_a_named_address_without_the_admin_role_may_not(client, org, monkeypatch, role):  # noqa: F811
    person = _person(org.id, role)
    monkeypatch.setenv("OPERATOR_EMAILS", person.admin)
    assert client.get(URL, headers=person.h).status_code == 403


def test_several_addresses_and_an_unusable_one(monkeypatch, caplog):
    monkeypatch.setenv("OPERATOR_EMAILS", "A@acme.test; b@acme.test\nnot-an-address , ")
    assert operator_emails() == {"a@acme.test", "b@acme.test"}
    assert "OPERATOR_EMAILS has 1 that isn't an email address" in caplog.text and "not-an-address" not in caplog.text


def test_single_sign_on_never_signs_in_an_operator_address(client, operator):  # noqa: F811
    """An organization's identity provider says who its people are, so a customer's could claim to be the operator."""
    with SessionLocal() as db:
        customers = OrganizationDB(id=f"org-{uuid.uuid4().hex}", name="Customer")
        db.add(customers)
        db.commit()
        theirs = customers.id

    def sign_in(org_id, email, subject="s-1"):
        with SessionLocal() as db:
            return sign_in_sso_identity(db, org_id=org_id, issuer="idp", subject=subject, email=email, full_name="", cfg={"default_role": "admin"},
                                        protocol="OIDC", audit_action="AUTH_SSO", audit_target="session").email

    for org_id, email in ((theirs, "somebody@else.test"), (theirs, operator.admin), (operator.id, operator.admin)):
        with pytest.raises(HTTPException) as refused:
            sign_in(org_id, email)
        assert refused.value.status_code == 403
    assert mail._user("somebody@else.test") is None
    assert mail._user(operator.admin).oidc_sub is None
    # Nor by changing the address of an account it has already.
    mine = mail._mail("employee")
    assert sign_in(theirs, mine, "s-2") == mine
    with pytest.raises(HTTPException):
        sign_in(theirs, "somebody@else.test", "s-2")
    assert mail._user("somebody@else.test") is None


def test_scim_cannot_give_an_account_an_operator_address(client, operator, monkeypatch):  # noqa: F811
    theirs = provisioning._new_org(client, monkeypatch)
    made = client.post(provisioning.USERS, headers=theirs.h, json=provisioning._okta_user("somebody@else.test"))
    assert made.status_code == 409, made.text
    employee = provisioning._create(client, theirs)
    renamed = provisioning._patch(client, theirs, employee["id"], {"op": "replace", "path": "userName", "value": "somebody@else.test"})
    assert renamed.status_code == 409, renamed.text
    assert mail._user("somebody@else.test") is None


# --- when things go ----------------------------------------------------------------------------------------------


def test_an_operator_who_leaves_takes_their_open_invites_along(client, smtp, operator):  # noqa: F811
    used_email = mail._mail("customer")
    used, still_open = _invite(client, operator, used_email), _invite(client, operator, mail._mail("customer"))
    mail._register(client, used_email, invite_token=mail._token(smtp.to(used_email)[0], "/auth/invite"))
    with SessionLocal() as db:
        member = db.query(UserDB).filter(UserDB.email == operator.admin).one()
        follow_changed_email(db, operator.id, member.email, "renamed@acme.test")
        assert db.get(NewOrgInviteDB, still_open["id"]).created_by == "renamed@acme.test"
        db.rollback()
        assert revoke_open_invites_of(db, member) == ", open_invites_revoked=1"
        db.commit()
    assert _row(still_open) is None and _row(used) is not None


def test_the_operators_organization_cannot_be_deleted(operator, monkeypatch):  # noqa: F811
    with SessionLocal() as db:
        assert "people who run this ZELQORA server" in org_deletion.why_not_deletable(db, operator.id)
        _person(operator.id)
        monkeypatch.setenv("OPERATOR_EMAILS", "")
        assert "people who run" not in (org_deletion.why_not_deletable(db, operator.id) or "")


def test_migration_033_adds_and_removes_the_table(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    url = f"sqlite:///{(tmp_path / 'm033.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))

    def columns():
        engine = create_engine(url)
        try:
            found = inspect(engine)
            return {c["name"] for c in found.get_columns("new_org_invites")} if found.has_table("new_org_invites") else None
        finally:
            engine.dispose()

    command.upgrade(cfg, "033_new_org_invites")
    assert columns() == {c.name for c in NewOrgInviteDB.__table__.columns}
    command.downgrade(cfg, "032_rollback_to")
    assert columns() is None
