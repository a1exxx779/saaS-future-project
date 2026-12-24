"""Small corrections (v5 roadmap item 7): attempt limits when turning MFA off, real clusters by default, the API docs flag."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app import main
from app.api import auth
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, UserDB
from app.main import app
from tests.test_pre_p3_pr_f_api_auth_hardening import (  # noqa: F401  (real_auth is a fixture)
    PASSWORD,
    _bearer,
    _code,
    _enroll,
    _register,
    real_auth,
)

client = TestClient(app)


# --- turning off two-step sign-in ---------------------------------------------------------------------------------


@pytest.fixture
def member(real_auth, monkeypatch):  # noqa: F811
    """A signed-in user with MFA on, and nobody's failed attempts counted yet."""
    monkeypatch.setattr(auth, "_LOGIN_LOCKOUT_UNTIL", {})
    auth._LOGIN_FAILURES.clear()
    reg = _register(real_auth)
    reg["secret"], _ = _enroll(real_auth, reg["access_token"])
    yield real_auth, reg
    auth._LOGIN_FAILURES.clear()


def _disable(api, reg, password=PASSWORD, code=None):
    return api.post(
        "/api/v1/auth/mfa/disable", json={"password": password, "code": code or _code(reg["secret"], +1)}, headers=_bearer(reg["access_token"])
    )


def _audit(reg):
    with SessionLocal() as db:
        rows = db.query(AuditLogDB).filter(AuditLogDB.action == "AUTH_MFA_DISABLE", AuditLogDB.actor_email == reg["email"]).all()
        return [(r.result, r.details) for r in sorted(rows, key=lambda r: r.created_at)]


def _mfa_on(reg):
    with SessionLocal() as db:
        return db.query(UserDB).filter(UserDB.email == reg["email"]).one().mfa_enabled


def test_wrong_passwords_lock_turning_mfa_off_and_signing_in(member):
    api, reg = member
    assert [_disable(api, reg, password="nope-nope-nope").status_code for _ in range(6)] == [400] * 5 + [429]
    assert _disable(api, reg).status_code == 429  # the right password doesn't help now
    login = api.post("/api/v1/auth/login", json={"email": reg["email"], "password": PASSWORD})
    assert login.status_code == 429  # one count for both
    assert _mfa_on(reg) and _audit(reg) == [("FAILURE", "wrong password")] * 5


def test_failed_sign_ins_count_too_and_success_clears_them(member):
    api, reg = member
    for _ in range(2):
        assert api.post("/api/v1/auth/login", json={"email": reg["email"], "password": "nope-nope-nope"}).status_code == 401
    assert [_disable(api, reg, password="nope-nope-nope").status_code for _ in range(2)] == [400, 400]
    assert _disable(api, reg).status_code == 200
    assert not _mfa_on(reg) and _audit(reg)[-1] == ("SUCCESS", None)
    assert not any(reg["email"] in key for key in auth._LOGIN_FAILURES)


def test_wrong_codes_are_limited_and_audited(member):
    api, reg = member
    assert [_disable(api, reg, code="000000").status_code for _ in range(6)] == [400] * 5 + [429]
    assert _mfa_on(reg)
    assert _audit(reg) == [("FAILURE", "code refused, status=400")] * 5 + [("FAILURE", "code refused, status=429")]


# --- creating a cluster -------------------------------------------------------------------------------------------


def _create(**body):
    res = client.post("/api/v1/clusters", json={"name": f"i7-{uuid.uuid4().hex[:6]}", **body})
    assert res.status_code == 200, res.text
    with SessionLocal() as db:
        row = db.get(ClusterDB, res.json()["cluster_id"])
        seen = (row.is_mock, row.connection_mode)
        db.delete(row)
        db.commit()
    return seen, res.json()


@pytest.mark.parametrize("body", [{}, {"kubeconfig_content": "agent-push"}, {"connection_mode": "agent-push"}, {"kubeconfig_content": "  "}])
def test_a_cluster_is_real_unless_a_demo_is_asked_for(body):
    seen, answer = _create(**body)
    assert seen == (False, "agent-push")
    assert answer["agent_token"].startswith("zq_live_")
    assert answer["total_pods"] == 0 and not answer["issues"]  # nothing invented


@pytest.mark.parametrize("body", [{"is_mock": True}, {"connection_mode": "mock"}])
def test_a_demo_is_made_when_asked_for(body):
    (is_mock, mode), _answer = _create(**body)
    assert is_mock is True and mode == "mock"


def test_a_kubeconfig_without_a_mode_is_not_taken_for_a_demo(monkeypatch):
    monkeypatch.setenv("KUBECONFIG_CLUSTERS_ENABLED", "false")
    res = client.post("/api/v1/clusters", json={"name": "x", "kubeconfig_content": "apiVersion: v1"})
    assert res.status_code == 403 and "ZELQORA agent" in res.json()["detail"]


# --- the API's documentation --------------------------------------------------------------------------------------


@pytest.mark.parametrize("docs, website, expected", [(True, None, True), (False, None, False), (True, "dist", False)])
def test_the_status_says_whether_the_api_docs_can_be_opened(monkeypatch, docs, website, expected):
    monkeypatch.setattr(main, "API_DOCS_ENABLED", docs)
    monkeypatch.setattr(main, "WEBSITE_DIR", website)
    assert client.get("/api/v1/system/status").json()["api_docs"] is expected
