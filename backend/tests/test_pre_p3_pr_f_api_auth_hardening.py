"""Regression tests for PR F (#68): API docs gating, CSP, password policy, TOTP MFA, Slack replay protection,
streaming body cap, and removal of the process-wide DNS patch."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.body_limit import BodySizeLimitMiddleware
from app.core.password_policy import password_policy_violation
from app.core.replay_guard import claim_once
from app.core.totp import current_step, provisioning_uri, totp_at_step, verify_totp
from app.db.database import SessionLocal
from app.db.models import UserDB
from app.main import app
from app.services import mfa_service
from app.services.webhook_integration_service import verify_provider_signature

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "Correct-Horse-Battery-9"


@pytest.fixture
def real_auth():
    """Use real JWT auth instead of conftest's default user override."""
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    app.dependency_overrides.update(prev)


def _register(client: TestClient, email: str | None = None) -> dict:
    email = email or f"mfa-{uuid.uuid4().hex[:8]}@zelqora.test"
    res = client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD, "full_name": "MFA User"})
    assert res.status_code == 200, res.text
    body = res.json()
    body["email"] = email
    return body


def _bearer(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}"}


def _code(secret: str, offset: int = 0) -> str:
    return totp_at_step(secret, current_step() + offset)


def _enroll(client: TestClient, access_token: str) -> tuple[str, list[str]]:
    setup = client.post("/api/v1/auth/mfa/setup", headers=_bearer(access_token))
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    assert setup.json()["otpauth_uri"].startswith("otpauth://totp/ZELQORA:")
    enable = client.post("/api/v1/auth/mfa/enable", json={"code": _code(secret)}, headers=_bearer(access_token))
    assert enable.status_code == 200, enable.text
    codes = enable.json()["recovery_codes"]
    assert len(codes) == 10
    return secret, codes


# --- F-1: API docs ----------------------------------------------------------------------------------------------


def test_api_docs_are_dev_only_unless_explicitly_enabled(monkeypatch):
    from app import main as main_mod

    monkeypatch.delenv("API_DOCS_ENABLED", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    assert main_mod._api_docs_enabled() is False
    monkeypatch.setenv("API_DOCS_ENABLED", "true")
    assert main_mod._api_docs_enabled() is True
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("API_DOCS_ENABLED", "false")
    assert main_mod._api_docs_enabled() is False
    monkeypatch.delenv("API_DOCS_ENABLED")
    assert main_mod._api_docs_enabled() is True


# --- F-2: CSP ---------------------------------------------------------------------------------------------------


def test_nginx_csp_has_no_inline_scripts_or_wildcard_connect_sources():
    nginx = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    csp_line = next(line for line in nginx.splitlines() if "Content-Security-Policy" in line)
    directives = {
        part.strip().split(" ", 1)[0]: part.strip()
        for part in csp_line.split('"')[1].split(";")
        if part.strip()
    }
    assert "'unsafe-inline'" not in directives["script-src"]
    assert directives["connect-src"] == "connect-src 'self'"  # nothing opens a WebSocket
    # The website serves its own fonts, so no other host may send styles or fonts.
    assert directives["style-src"] == "style-src 'self' 'unsafe-inline'"
    assert directives["font-src"] == "font-src 'self' data:"
    for required in ("object-src", "base-uri", "frame-ancestors", "form-action"):
        assert required in directives


# --- F-3: password policy ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "password,needle",
    [
        ("short1!", "at least 12"),
        ("password1234", "too common"),
        ("aaaaaaaaaaaaaa", "repetitive"),
        ("abcdabcdabcdabcd", "repeated pattern"),
        ("x" * 40 + "é" * 20, "at most 72 bytes"),
    ],
)
def test_password_policy_rejects_weak_passwords(password, needle):
    assert needle in (password_policy_violation(password) or "")


def test_password_policy_accepts_strong_and_blocks_email_name():
    assert password_policy_violation(PASSWORD) is None
    assert "email" in (password_policy_violation("jordanmiles-2026!", email="jordanmiles@acme.io") or "")


def test_register_endpoint_enforces_policy(real_auth):
    res = real_auth.post(
        "/api/v1/auth/register",
        json={"email": f"weak-{uuid.uuid4().hex[:6]}@zelqora.test", "password": "password1234"},
    )
    assert res.status_code == 422
    assert "too common" in res.text


# --- F-4: TOTP and MFA ------------------------------------------------------------------------------------------


def test_totp_matches_rfc6238_vector_and_rejects_reuse():
    # RFC 6238 appendix B, SHA1 seed "12345678901234567890", T=59s -> 94287082 (last 6 digits for 6-digit codes)
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp_at_step(secret, 59 // 30) == "287082"
    assert verify_totp(secret, "287082", now=59) == 1
    assert verify_totp(secret, "287082", now=59, last_used_step=1) is None
    assert verify_totp(secret, "12345", now=59) is None
    assert provisioning_uri(secret, "a@b.io").startswith("otpauth://totp/ZELQORA:a@b.io?secret=")


def test_full_mfa_login_flow_with_replay_and_recovery_codes(real_auth):
    client = real_auth
    reg = _register(client)
    secret, recovery = _enroll(client, reg["access_token"])

    login = client.post("/api/v1/auth/login", json={"email": reg["email"], "password": PASSWORD})
    assert login.status_code == 200
    body = login.json()
    assert body["mfa_required"] is True and body["access_token"] is None
    mfa_token = body["mfa_token"]

    # The challenge token is not a session.
    assert client.get("/api/v1/auth/me", headers=_bearer(mfa_token)).status_code == 401

    bad = client.post("/api/v1/auth/mfa/verify", json={"mfa_token": mfa_token, "code": "000000"})
    assert bad.status_code == 400

    # The enable code already used the current step, so the next step's code is the fresh one. It is computed once:
    # computed again after a 30 s step boundary, it would be a newer code, rightly accepted, and not a replay.
    code = _code(secret, +1)
    ok = client.post("/api/v1/auth/mfa/verify", json={"mfa_token": mfa_token, "code": code})
    assert ok.status_code == 200, ok.text
    assert ok.json()["user"]["mfa_enabled"] is True
    session = ok.json()["access_token"]
    assert client.get("/api/v1/auth/me", headers=_bearer(session)).status_code == 200

    # The challenge token is single-use.
    again = client.post("/api/v1/auth/mfa/verify", json={"mfa_token": mfa_token, "code": code})
    assert again.status_code in (400, 401)

    # Same TOTP code on a fresh challenge is a replay.
    login2 = client.post("/api/v1/auth/login", json={"email": reg["email"], "password": PASSWORD}).json()
    replay = client.post("/api/v1/auth/mfa/verify", json={"mfa_token": login2["mfa_token"], "code": code})
    assert replay.status_code == 400

    # A recovery code works exactly once.
    rec = client.post("/api/v1/auth/mfa/verify", json={"mfa_token": login2["mfa_token"], "code": recovery[0]})
    assert rec.status_code == 200, rec.text
    login3 = client.post("/api/v1/auth/login", json={"email": reg["email"], "password": PASSWORD}).json()
    rec_again = client.post("/api/v1/auth/mfa/verify", json={"mfa_token": login3["mfa_token"], "code": recovery[0]})
    assert rec_again.status_code == 400

    status = client.get("/api/v1/auth/mfa/status", headers=_bearer(session)).json()
    assert status["enabled"] is True and status["recovery_codes_remaining"] == 9


def test_mfa_lockout_after_repeated_wrong_codes(real_auth):
    client = real_auth
    reg = _register(client)
    _enroll(client, reg["access_token"])
    mfa_token = client.post("/api/v1/auth/login", json={"email": reg["email"], "password": PASSWORD}).json()["mfa_token"]
    codes = []
    for _ in range(mfa_service.MFA_MAX_FAILURES + 1):
        codes.append(client.post("/api/v1/auth/mfa/verify", json={"mfa_token": mfa_token, "code": "000000"}).status_code)
    assert codes[: mfa_service.MFA_MAX_FAILURES] == [400] * mfa_service.MFA_MAX_FAILURES
    assert codes[-1] == 429


def test_org_required_mfa_forces_enrollment_blocks_refresh_and_disable(real_auth):
    client = real_auth
    admin = _register(client)
    org_id = admin["user"]["org_id"]
    admin_tok = admin["access_token"]

    # Invite a member, who registers without MFA.
    inv = client.post("/api/v1/org/invites", json={"role": "operator"}, headers=_bearer(admin_tok))
    assert inv.status_code == 200, inv.text
    invite_token = inv.json().get("invite_token") or inv.json().get("token")
    member_email = f"member-{uuid.uuid4().hex[:6]}@zelqora.test"
    member = client.post(
        "/api/v1/auth/register",
        json={"email": member_email, "password": PASSWORD, "invite_token": invite_token},
    ).json()
    assert member["user"]["org_id"] == org_id
    member_refresh = member["refresh_token"]

    # Non-admins cannot change the policy.
    assert client.put("/api/v1/org/security", json={"require_mfa": True}, headers=_bearer(member["access_token"])).status_code == 403
    pol = client.put("/api/v1/org/security", json={"require_mfa": True}, headers=_bearer(admin_tok))
    assert pol.status_code == 200 and pol.json()["require_mfa"] is True

    # Existing sessions cannot be refreshed past the new requirement.
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": member_refresh}).status_code == 401

    # Sign-in now requires enrollment; the enroll token works only for /auth/mfa/*.
    login = client.post("/api/v1/auth/login", json={"email": member_email, "password": PASSWORD}).json()
    assert login["mfa_enrollment_required"] is True and login["access_token"] is None
    enroll_tok = login["mfa_token"]
    assert client.get("/api/v1/auth/me", headers=_bearer(enroll_tok)).status_code == 401
    setup = client.post("/api/v1/auth/mfa/setup", headers=_bearer(enroll_tok)).json()
    enabled = client.post("/api/v1/auth/mfa/enable", json={"code": _code(setup["secret"])}, headers=_bearer(enroll_tok))
    assert enabled.status_code == 200, enabled.text
    session = enabled.json()["session"]
    assert session["user"]["mfa_enabled"] is True
    member_tok = session["access_token"]

    # MFA cannot be turned off while the org requires it.
    off = client.post(
        "/api/v1/auth/mfa/disable",
        json={"password": PASSWORD, "code": _code(setup["secret"], +1)},
        headers=_bearer(member_tok),
    )
    assert off.status_code == 403

    # Admin sees the member's MFA and can reset it (not their own).
    members = client.get("/api/v1/org/members", headers=_bearer(admin_tok)).json()["members"]
    member_id = next(m["id"] for m in members if m["email"] == member_email)
    assert next(m for m in members if m["id"] == member_id)["mfa_enabled"] is True
    assert client.post(f"/api/v1/org/members/{admin['user']['id']}/mfa/reset", headers=_bearer(admin_tok)).status_code == 400
    reset = client.post(f"/api/v1/org/members/{member_id}/mfa/reset", headers=_bearer(admin_tok))
    assert reset.status_code == 200 and reset.json()["mfa_enabled"] is False

    db = SessionLocal()
    try:
        row = db.query(UserDB).filter(UserDB.id == member_id).first()
        assert row.mfa_enabled is False and row.mfa_secret_enc is None
    finally:
        db.close()


def test_disable_mfa_requires_password_and_code(real_auth):
    client = real_auth
    reg = _register(client)
    secret, _ = _enroll(client, reg["access_token"])
    tok = reg["access_token"]
    wrong_pw = client.post("/api/v1/auth/mfa/disable", json={"password": "nope-nope-nope", "code": _code(secret, +1)}, headers=_bearer(tok))
    assert wrong_pw.status_code == 400
    ok = client.post("/api/v1/auth/mfa/disable", json={"password": PASSWORD, "code": _code(secret, +1)}, headers=_bearer(tok))
    assert ok.status_code == 200 and ok.json()["enabled"] is False
    login = client.post("/api/v1/auth/login", json={"email": reg["email"], "password": PASSWORD}).json()
    assert login["access_token"] and not login["mfa_required"]


def test_mfa_secret_is_encrypted_at_rest(real_auth):
    reg = _register(real_auth)
    secret, codes = _enroll(real_auth, reg["access_token"])
    db = SessionLocal()
    try:
        row = db.query(UserDB).filter(UserDB.email == reg["email"]).first()
        assert row.mfa_secret_enc and secret not in row.mfa_secret_enc
        assert codes[0] not in (row.mfa_recovery_hashes or "")
    finally:
        db.close()


# --- F-5: Slack replay ------------------------------------------------------------------------------------------


def test_claim_once_and_slack_signature_replay_is_rejected(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    key = uuid.uuid4().hex
    assert claim_once("test", key, 60) is True
    assert claim_once("test", key, 60) is False

    secret = "slack-signing-secret"
    body = b'{"type":"event_callback","n":"' + uuid.uuid4().hex.encode() + b'"}'
    ts = str(int(time.time()))
    sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
    request = SimpleNamespace(headers={"x-slack-request-timestamp": ts, "x-slack-signature": sig})

    assert verify_provider_signature(request, body, "slack", secret) is True
    assert verify_provider_signature(request, body, "slack", secret) is False  # replay


# --- F-6: streaming body cap ------------------------------------------------------------------------------------


def _run_asgi(middleware: BodySizeLimitMiddleware, headers: list, chunks: list[bytes]) -> tuple[int | None, bool]:
    sent: list[dict] = []
    app_called = {"v": False}
    queue = [{"type": "http.request", "body": c, "more_body": i < len(chunks) - 1} for i, c in enumerate(chunks)]

    async def receive():
        return queue.pop(0) if queue else {"type": "http.disconnect"}

    async def send(msg):
        sent.append(msg)

    async def inner(scope, recv, snd):
        app_called["v"] = True
        msg = await recv()
        await snd({"type": "http.response.start", "status": 200, "headers": []})
        await snd({"type": "http.response.body", "body": msg["body"][:10]})

    middleware.app = inner
    asyncio.run(middleware({"type": "http", "method": "POST", "headers": headers}, receive, send))
    status = next((m["status"] for m in sent if m["type"] == "http.response.start"), None)
    return status, app_called["v"]


def test_body_limit_rejects_oversized_chunked_and_declared_bodies():
    mw = BodySizeLimitMiddleware(app=None, max_bytes=1024)  # type: ignore[arg-type]
    # Chunked upload with no Content-Length that grows past the limit.
    assert _run_asgi(mw, [], [b"x" * 600, b"x" * 600]) == (413, False)
    # Declared Content-Length over the limit is refused before reading.
    assert _run_asgi(mw, [(b"content-length", b"999999")], [b"x"]) == (413, False)
    # A lying small Content-Length still cannot push more than the limit through.
    assert _run_asgi(mw, [(b"content-length", b"10")], [b"x" * 700, b"x" * 700]) == (413, False)
    # Within the limit, the app gets the full body.
    assert _run_asgi(mw, [], [b"x" * 500, b"y" * 500]) == (200, True)


def test_body_limit_applies_to_the_running_app(real_auth, monkeypatch):
    big = b"{" + b" " * (7 * 1024 * 1024) + b"}"
    res = real_auth.post("/api/v1/auth/login", content=big, headers={"Content-Type": "application/json"})
    assert res.status_code == 413


# --- F-7: no global DNS patch -----------------------------------------------------------------------------------


def test_sync_gitops_fetches_use_pinned_client_not_dns_patch():
    from app.core import egress
    from app.services import connected_repositories, git_manifests, git_repository, gitops_controllers_service, gitops_service

    assert not hasattr(egress, "pinned_dns_context")
    src = {m: Path(m.__file__).read_text(encoding="utf-8") for m in (connected_repositories, gitops_controllers_service, gitops_service, git_manifests, git_repository)}
    assert not any("pinned_dns_context" in text for text in src.values())
    assert "safe_sync_http_client" in src[git_manifests] and "pinned_curl_resolve" in src[git_repository]
