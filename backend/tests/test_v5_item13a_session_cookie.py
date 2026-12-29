"""The browser's refresh token in a cookie that scripts can't read (v5 roadmap item 13, part A)."""

from __future__ import annotations

import uuid
from http.cookies import SimpleCookie

import pytest
from fastapi.testclient import TestClient

from app.api import auth
from app.core.security import create_access_token, create_refresh_token, create_stream_token, decode_access_token
from app.core.session_cookie import REFRESH_COOKIE
from app.core.totp import current_step, totp_at_step
from app.db.database import SessionLocal
from app.db.models import OrganizationDB, UserDB
from app.main import app
from app.services import mfa_service
from app.services.sessions import session_claims

PASSWORD = "Correct-Horse-13!"
BROWSER = {"X-Zelqora-Session": "cookie"}
REFRESH, LOGOUT, LOGIN = "/api/v1/auth/refresh", "/api/v1/auth/logout", "/api/v1/auth/login"


@pytest.fixture
def make_client(monkeypatch):
    """Clients with their own cookies, as separate browsers have."""
    monkeypatch.setattr(auth, "_LOGIN_LOCKOUT_UNTIL", {})
    auth._LOGIN_FAILURES.clear()
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    yield lambda: TestClient(app, base_url="https://zelqora.test")
    app.dependency_overrides.update(prev)
    auth._LOGIN_FAILURES.clear()


@pytest.fixture
def browser(make_client):
    return make_client()


def _new(**extra):
    return {"email": f"cookie-{uuid.uuid4().hex[:10]}@acme.test", "password": PASSWORD, "full_name": "Ana", "org_name": "Acme", **extra}


def _signed_in(client, headers=BROWSER):
    """A new account, signed in the way the browser app does. Returns the answer of the sign-in."""
    who = _new()
    assert client.post("/api/v1/auth/register", json=who).status_code == 200
    res = client.post(LOGIN, json={"email": who["email"], "password": PASSWORD}, headers=headers)
    assert res.status_code == 200
    return res


def _set_cookie(res):
    cookies = SimpleCookie()
    for value in res.headers.get_list("set-cookie"):
        cookies.load(value)
    return cookies.get(REFRESH_COOKIE)


def _in_cookie_only(res, session=None):
    """The answer started a session whose refresh token is in the cookie, and nowhere in the body."""
    assert res.status_code == 200, res.text
    session = session or res.json()
    morsel = _set_cookie(res)
    assert session["access_token"] and session["refresh_token"] is None
    assert decode_access_token(morsel.value)["token_type"] == "refresh"
    assert morsel.value not in res.text
    return morsel.value


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _refused(client, token):
    """Whether the server refuses the token, asked as an API client that holds it."""
    return client.post(REFRESH, json={"refresh_token": token}).status_code == 401


def _user(res):
    return res.json()["user"]["id"]


# --- the cookie ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("environment, secure", [("production", True), ("staging", True), ("development", False)])
def test_signing_in_puts_the_refresh_token_in_a_cookie_scripts_cannot_read(browser, monkeypatch, environment, secure):
    who = _new()
    assert browser.post("/api/v1/auth/register", json=who).status_code == 200
    monkeypatch.setenv("ENVIRONMENT", environment)
    res = browser.post(LOGIN, json={"email": who["email"], "password": PASSWORD}, headers=BROWSER)
    _in_cookie_only(res)
    morsel = _set_cookie(res)
    assert morsel["httponly"] is True and bool(morsel["secure"]) is secure
    assert morsel["samesite"].lower() == "strict" and morsel["path"] == "/api/v1/auth"
    assert morsel["max-age"] == str(7 * 86400) and not morsel["domain"]


def test_api_clients_still_get_the_token_in_the_answer_and_no_cookie(browser):
    res = _signed_in(browser, headers={})
    assert decode_access_token(res.json()["refresh_token"])["token_type"] == "refresh" and _set_cookie(res) is None
    renewed = browser.post(REFRESH, json={"refresh_token": res.json()["refresh_token"]})
    assert renewed.status_code == 200 and renewed.json()["refresh_token"] and _set_cookie(renewed) is None


def test_every_way_to_start_a_session_uses_the_cookie(browser, make_client, monkeypatch):
    who = _new()
    registered = browser.post("/api/v1/auth/register", json=who, headers=BROWSER)
    _in_cookie_only(registered)
    changed = browser.post(
        "/api/v1/auth/password/change",
        json={"current_password": PASSWORD, "password": "Another-Horse-13!"},
        headers={**BROWSER, **_bearer(registered.json()["access_token"])},
    )
    _in_cookie_only(changed)

    with SessionLocal() as db:
        user = db.get(UserDB, _user(registered))
        db.expunge(user)
    monkeypatch.setattr(auth, "exchange_saml_login_code", lambda db, code, verifier: user)
    _in_cookie_only(make_client().post("/api/v1/auth/saml/exchange", json={"code": "c" * 43, "verifier": "v" * 43}, headers=BROWSER))

    async def signed_in_by_provider(db, **_):
        claims = session_claims(user)
        return {"access_token": create_access_token(claims), "refresh_token": create_refresh_token(claims), "user": user}

    monkeypatch.setattr(auth, "complete_oidc_callback_service", signed_in_by_provider)
    _in_cookie_only(make_client().post("/api/v1/auth/oidc/callback", json={"code": "c", "state": "s" * 20}, headers=BROWSER))


def test_two_step_sign_in_uses_the_cookie(browser, make_client):
    who = _new()
    reg = browser.post("/api/v1/auth/register", json=who).json()
    with SessionLocal() as db:
        mfa_service.set_org_requires_mfa(db, reg["user"]["org_id"], True)
    step = browser.post(LOGIN, json={"email": who["email"], "password": PASSWORD}, headers=BROWSER)
    assert step.json()["mfa_enrollment_required"] and _set_cookie(step) is None  # no session yet
    token = _bearer(step.json()["mfa_token"])
    secret = browser.post("/api/v1/auth/mfa/setup", headers=token).json()["secret"]
    enabled = browser.post("/api/v1/auth/mfa/enable", json={"code": totp_at_step(secret, current_step())}, headers={**BROWSER, **token})
    _in_cookie_only(enabled, enabled.json()["session"])

    other = make_client()
    step = other.post(LOGIN, json={"email": who["email"], "password": PASSWORD}, headers=BROWSER)
    assert step.json()["mfa_required"] and _set_cookie(step) is None
    code = enabled.json()["recovery_codes"][0]
    _in_cookie_only(other.post("/api/v1/auth/mfa/verify", json={"mfa_token": step.json()["mfa_token"], "code": code}, headers=BROWSER))


# --- renewing -----------------------------------------------------------------------------------------------------


def test_the_cookie_renews_the_session_and_each_token_works_once(browser):
    first = _in_cookie_only(_signed_in(browser))
    renewed = browser.post(REFRESH, headers=BROWSER)
    second = _in_cookie_only(renewed)
    assert second != first
    assert browser.get("/api/v1/auth/me", headers=_bearer(renewed.json()["access_token"])).status_code == 200
    assert decode_access_token(second)["signed_in_at"] == decode_access_token(first)["signed_in_at"]
    assert _refused(browser, first)
    assert browser.post(REFRESH, headers=BROWSER).status_code == 200  # the browser sent the second one


def test_a_browser_signed_in_before_moves_its_token_into_the_cookie(browser):
    kept = _signed_in(browser, headers={}).json()["refresh_token"]
    moved = browser.post(REFRESH, json={"refresh_token": kept}, headers=BROWSER)
    _in_cookie_only(moved)
    assert _refused(browser, kept)
    assert browser.post(REFRESH, headers=BROWSER).status_code == 200


def test_a_refused_refresh_leaves_the_cookie_alone(browser):
    """Two tabs sent the same token: the refusal of the second must not delete the cookie the first one got."""
    spent = _in_cookie_only(_signed_in(browser))
    assert browser.post(REFRESH, headers=BROWSER).status_code == 200
    late = browser.post(REFRESH, json={"refresh_token": spent}, headers=BROWSER)
    assert late.status_code == 401 and "set-cookie" not in late.headers
    assert browser.post(REFRESH, headers=BROWSER).status_code == 200


def test_other_tokens_in_the_cookie_are_refused(browser, make_client):
    user_id = _user(_signed_in(browser))
    with SessionLocal() as db:
        claims = session_claims(db.get(UserDB, user_id))
    for value in (create_access_token(claims), create_stream_token(claims), "x", ""):
        client = make_client()
        client.cookies.set(REFRESH_COOKIE, value)
        assert client.post(REFRESH, headers=BROWSER).status_code == 401
        assert client.post(LOGOUT, headers=BROWSER).status_code == 401
    assert browser.post(REFRESH, headers=BROWSER).status_code == 200


def test_a_suspended_user_cannot_renew_and_the_cookie_is_ended_for_good(browser):
    res = _signed_in(browser)
    token = _in_cookie_only(res)

    def suspend(yes):
        with SessionLocal() as db:
            db.get(UserDB, _user(res)).is_active = not yes
            db.commit()

    suspend(True)
    assert browser.post(REFRESH, headers=BROWSER).status_code == 403
    out = browser.post(LOGOUT, headers={**BROWSER, **_bearer(res.json()["access_token"])})  # what the app does next
    assert out.status_code == 200 and REFRESH_COOKIE not in browser.cookies
    suspend(False)
    assert _refused(browser, token)


# --- another website, or a script in the page ---------------------------------------------------------------------


@pytest.mark.parametrize("headers", [{}, {"X-Zelqora-Session": ""}, {"X-Zelqora-Session": "yes"}, {"Origin": "https://evil.test"}])
def test_the_cookie_does_nothing_without_the_apps_header(browser, headers):
    """A form or image of another website sends the cookie at most, never the header. Nor can a script in the page get the
    token into an answer by leaving the header out."""
    _signed_in(browser)
    for send in ({}, {"json": {}}, {"content": "x"}):
        for path in (REFRESH, LOGOUT):
            res = browser.post(path, headers=headers, **send)
            assert res.status_code in (401, 422) and "set-cookie" not in res.headers and "eyJ" not in res.text
    assert browser.post(REFRESH, headers=BROWSER).status_code == 200  # neither renewed nor signed out


def test_another_origin_may_not_send_the_header(browser):
    ask = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-zelqora-session"}
    res = browser.options(REFRESH, headers={"Origin": "https://evil.test", **ask})
    assert res.status_code == 400 and "access-control-allow-origin" not in res.headers


# --- signing out --------------------------------------------------------------------------------------------------


def test_signing_out_ends_the_session_and_removes_the_cookie(browser):
    res = _signed_in(browser)
    token = _in_cookie_only(res)
    access = _bearer(res.json()["access_token"])
    out = browser.post(LOGOUT, headers={**BROWSER, **access})
    gone = _set_cookie(out)
    assert out.status_code == 200 and gone.value == "" and gone["max-age"] == "0" and gone["path"] == "/api/v1/auth"
    assert REFRESH_COOKIE not in browser.cookies
    assert _refused(browser, token)
    assert browser.get("/api/v1/auth/me", headers=access).status_code == 401


def test_signing_out_works_after_the_access_token_expired(browser):
    token = _in_cookie_only(_signed_in(browser))
    assert browser.post(LOGOUT, headers=BROWSER).status_code == 200
    assert _refused(browser, token)
    assert browser.post(LOGOUT, headers=BROWSER).status_code == 401  # nothing left to end


def test_deleting_the_organization_removes_the_cookie(browser):
    res = _signed_in(browser)
    with SessionLocal() as db:
        name = db.get(OrganizationDB, res.json()["user"]["org_id"]).name
    access = _bearer(res.json()["access_token"])
    done = browser.post("/api/v1/org/delete", json={"name": name, "password": PASSWORD}, headers=access)
    assert done.status_code == 200 and _set_cookie(done).value == ""
    assert REFRESH_COOKIE not in browser.cookies
