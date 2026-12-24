"""SIGNUP_INVITE_ONLY: nobody signs up, or starts an organization, without an invite."""

import pytest

from app import manage_users
from app.db.database import SessionLocal
from app.db.models import OrganizationDB
from app.services import signup
from tests import test_v4_item31_email_verification as mail
from tests.test_v4_item31_email_verification import client, org, smtp  # noqa: F401 (fixtures)

REFUSED = "Accounts here are by invitation only. Ask an admin of your organization to invite you."


@pytest.fixture
def invite_only(monkeypatch):
    monkeypatch.setenv("SIGNUP_INVITE_ONLY", "true")


def _organizations():
    with SessionLocal() as db:
        return db.query(OrganizationDB).count()


@pytest.mark.parametrize("value", ["true", "1", "yes", " TRUE ", "ture"])
def test_anything_but_a_clear_no_turns_it_on(monkeypatch, value):
    monkeypatch.setenv("SIGNUP_INVITE_ONLY", value)
    assert signup.invite_only()


@pytest.mark.parametrize("value", [None, "", "false", "0", "no", "OFF"])
def test_it_is_off_by_default(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("SIGNUP_INVITE_ONLY", raising=False)
    else:
        monkeypatch.setenv("SIGNUP_INVITE_ONLY", value)
    assert not signup.invite_only()


def test_the_sign_in_page_is_told(client, invite_only):  # noqa: F811
    assert client.get("/api/v1/auth/options").json()["invite_only"] is True


def test_a_stranger_gets_no_account_no_organization_and_no_email(client, smtp, invite_only):  # noqa: F811
    email, before = mail._mail("stranger"), _organizations()
    for extra in ({}, {"invite_token": ""}, {"invite_token": "   "}, {"org_id": "org-default"}):
        res = mail._register(client, email, **extra)
        assert (res.status_code, res.json()["detail"]) == (403, REFUSED)
    assert mail._register(client, email, invite_token="zq_inv_made-up").status_code == 400
    assert mail._user(email) is None
    assert mail._pending(email) == []
    assert smtp.to(email) == []
    assert _organizations() == before


def test_the_refusal_does_not_tell_whether_the_address_has_an_account(client, smtp, org, invite_only):  # noqa: F811
    known, unknown = mail._register(client, org.admin), mail._register(client, mail._mail())
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())


def test_it_holds_in_development_too(client, monkeypatch, invite_only):  # noqa: F811
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("SMTP_HOST", raising=False)
    email = mail._mail()
    assert mail._register(client, email).status_code == 403
    assert mail._user(email) is None


def test_an_emailed_invite_still_works(client, smtp, org, invite_only):  # noqa: F811
    email, before = mail._mail("colleague"), _organizations()
    mail._invite(client, org, email)
    res = mail._register(client, email, invite_token=mail._token(smtp.to(email)[-1], "/auth/invite"))
    assert res.status_code == 200, res.text
    assert (mail._user(email).org_id, mail._user(email).role) == (org.id, "operator")
    assert _organizations() == before


def test_a_token_passed_on_by_an_admin_still_works(client, smtp, org, invite_only):  # noqa: F811
    email = mail._mail("colleague")
    token = mail._invite(client, org)["invite_token"]
    assert mail._register(client, email, invite_token=token).json()["email_confirmation_required"] is True
    assert mail._confirm(client, mail._token(smtp.to(email)[-1])).status_code == 200
    assert mail._user(email).org_id == org.id


def test_a_sign_up_from_before_the_setting_cannot_be_confirmed(client, smtp, monkeypatch):  # noqa: F811
    monkeypatch.delenv("SIGNUP_INVITE_ONLY", raising=False)
    email = mail._mail("early")
    assert mail._register(client, email).status_code == 200
    before = _organizations()
    monkeypatch.setenv("SIGNUP_INVITE_ONLY", "true")
    res = mail._confirm(client, mail._token(smtp.to(email)[-1]))
    assert (res.status_code, res.json()["detail"]) == (403, REFUSED)
    assert mail._user(email) is None
    assert _organizations() == before


def test_the_operator_can_still_create_an_organization(invite_only):
    email = mail._mail("operator-made")
    with SessionLocal() as db:
        assert manage_users.create_user(db, email=email, password=mail.PASSWORD).role == "admin"
