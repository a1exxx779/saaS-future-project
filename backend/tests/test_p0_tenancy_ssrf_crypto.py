"""Regression tests for P0 security fixes: tenancy isolation, invite-only orgs, SSRF guard, crypto fail-closed, and rate-limit proxy trust."""

import asyncio
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.egress import validate_outbound_url
from app.db.database import SessionLocal
from app.db.models import OrgInviteDB
from app.main import RateLimitMiddleware, app

client = TestClient(app)


def _register_org_admin(prefix: str) -> tuple[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    return data["access_token"], data["user"]["org_id"]


def test_invite_only_org_membership_and_edge_cases():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        admin_token, org_id = _register_org_admin("invite-admin")

        # Client-supplied org_id is ignored without an invite_token
        rogue = client.post(
            "/api/v1/auth/register",
            json={
                "email": f"rogue-{uuid.uuid4().hex[:8]}@example.com",
                "password": "StrongPassword123!",
                "org_id": org_id,
            },
        )
        assert rogue.status_code == 200
        assert rogue.json()["user"]["org_id"] != org_id

        # Create an operator invite
        target_email = f"operator-{uuid.uuid4().hex[:8]}@example.com"
        inv_resp = client.post(
            "/api/v1/org/invites",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"email": target_email, "role": "operator"},
        )
        assert inv_resp.status_code == 200
        invite_token = inv_resp.json()["invite_token"]

        # Wrong email cannot consume the invite
        wrong_email = client.post(
            "/api/v1/auth/register",
            json={
                "email": f"other-{uuid.uuid4().hex[:8]}@example.com",
                "password": "StrongPassword123!",
                "invite_token": invite_token,
            },
        )
        assert wrong_email.status_code == 403

        # Matching email consumes invite and gets invited org + role
        ok_join = client.post(
            "/api/v1/auth/register",
            json={
                "email": target_email,
                "password": "StrongPassword123!",
                "invite_token": invite_token,
            },
        )
        assert ok_join.status_code == 200
        assert ok_join.json()["user"]["org_id"] == org_id
        assert ok_join.json()["user"]["role"] == "operator"

        # Non-admin cannot create or list invites
        op_token = ok_join.json()["access_token"]
        forbidden_inv = client.post(
            "/api/v1/org/invites",
            headers={"Authorization": f"Bearer {op_token}"},
            json={"email": "x@example.com", "role": "viewer"},
        )
        assert forbidden_inv.status_code == 403

        # Reusing already-used invite fails
        reuse = client.post(
            "/api/v1/auth/register",
            json={
                "email": target_email,
                "password": "StrongPassword123!",
                "invite_token": invite_token,
            },
        )
        assert reuse.status_code == 400

        # Expired invite fails
        exp_email = f"expired-{uuid.uuid4().hex[:8]}@example.com"
        exp_inv = client.post(
            "/api/v1/org/invites",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"email": exp_email, "role": "viewer"},
        )
        assert exp_inv.status_code == 200
        exp_token = exp_inv.json()["invite_token"]
        with SessionLocal() as db:
            row = db.query(OrgInviteDB).filter(OrgInviteDB.email == exp_email).first()
            row.expires_at = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
            db.commit()

        expired_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": exp_email,
                "password": "StrongPassword123!",
                "invite_token": exp_token,
            },
        )
        assert expired_reg.status_code == 400
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_login_lockout_after_five_failures():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        email = f"lockout-{uuid.uuid4().hex[:8]}@example.com"
        reg = client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "CorrectPassword123!"},
        )
        assert reg.status_code == 200

        for _ in range(5):
            bad = client.post(
                "/api/v1/auth/login",
                json={"email": email, "password": "WrongPassword!"},
            )
            assert bad.status_code == 401

        locked = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "CorrectPassword123!"},
        )
        assert locked.status_code == 429
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_tenant_isolation_for_ai_and_gitops_configs(monkeypatch):
    monkeypatch.setattr("app.services.connected_repositories.discover_remote_branches", lambda *a, **k: ["main", "prod-a"])
    monkeypatch.setattr("app.core.egress._resolve_and_validate_addrinfo", lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", port))])
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        token_a, org_a = _register_org_admin("tenant-a")
        token_b, org_b = _register_org_admin("tenant-b")
        assert org_a != org_b

        # Org A configures custom AI settings
        post_ai_a = client.post(
            "/api/v1/settings/ai-config",
            headers={"Authorization": f"Bearer {token_a}"},
            json={
                "enabled": True,
                "provider": "openai",
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-org-a-secret-key-1234",
                "model_name": "gpt-4o-mini",
                "auto_heal": True,
            },
        )
        assert post_ai_a.status_code == 200

        # Org B must NOT see Org A's AI configuration or key
        get_ai_b = client.get(
            "/api/v1/settings/ai-config",
            headers={"Authorization": f"Bearer {token_b}"},
        )
        assert get_ai_b.status_code == 200
        data_b = get_ai_b.json()
        assert data_b["enabled"] is False
        assert data_b["api_key_configured"] is False

        # Org A connects a Git repository
        as_a, as_b = {"Authorization": f"Bearer {token_a}"}, {"Authorization": f"Bearer {token_b}"}
        post_git_a = client.post(
            "/api/v1/gitops/repositories",
            headers=as_a,
            json={"repo_url": "https://github.com/acme-a/infra-manifests", "auth_token": "ghp_of_a", "manifest_path": "k8s/a"},
        )
        assert post_git_a.status_code == 200, post_git_a.text
        repo_a = f"/api/v1/gitops/repositories/{post_git_a.json()['repository']['id']}"

        # Org B sees none, and can't use Org A's by its ID either
        get_git_b = client.get("/api/v1/gitops/repositories", headers=as_b)
        assert get_git_b.status_code == 200 and get_git_b.json()["repositories"] == []
        assert client.patch(repo_a, headers=as_b, json={"target_branch": "prod-a"}).status_code == 404
        assert client.delete(repo_a, headers=as_b).status_code == 404
        drift_b = client.get(f"/api/v1/gitops/drift?repository_id={post_git_a.json()['repository']['id']}", headers=as_b)
        assert drift_b.status_code == 404 and "acme-a" not in drift_b.text

        # The same address connected by Org B doesn't get Org A's access token
        post_git_b = client.post("/api/v1/gitops/repositories", headers=as_b, json={"repo_url": "https://github.com/acme-a/infra-manifests"})
        assert post_git_b.status_code == 200 and post_git_b.json()["repository"]["auth_token_configured"] is False
        [still] = client.get("/api/v1/gitops/repositories", headers=as_a).json()["repositories"]
        assert (still["target_branch"], still["manifest_path"], still["auth_token_configured"]) == ("main", "k8s/a", True)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_ssrf_egress_guard_blocks_internal_and_metadata_urls():
    blocked_urls = [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/api/v1/health",
        "http://10.0.0.5:8080",
        "http://[::1]:8000",
        "http://metadata.google.internal/computeMetadata/v1/",
        "file:///etc/passwd",
    ]
    for url in blocked_urls:
        with pytest.raises(ValueError):
            validate_outbound_url(url, allow_local_ollama=False)

    # Localhost Ollama is permitted only when explicitly flagged
    assert validate_outbound_url("http://localhost:11434/v1", allow_local_ollama=True).startswith("http://localhost")
    with pytest.raises(ValueError):
        validate_outbound_url("http://localhost:11434/v1", allow_local_ollama=False)

    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        token, _ = _register_org_admin("ssrf-admin")

        # AI config endpoint rejects metadata SSRF
        bad_ai = client.post(
            "/api/v1/settings/ai-config",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "enabled": True,
                "provider": "openai",
                "base_url": "http://169.254.169.254/latest/meta-data",
                "api_key": "sk-test",
                "model_name": "gpt-4o-mini",
            },
        )
        assert bad_ai.status_code == 400

        # Alert destinations reject internal SSRF targets
        bad_alert = client.post(
            "/api/v1/alerts/destinations",
            headers={"Authorization": f"Bearer {token}"},
            json={"name": "internal", "channel": "webhook", "target": "http://127.0.0.1:8000/internal"},
        )
        assert bad_alert.status_code == 400

        # The old free-URL alert test endpoint is gone (it returned fake success for some URLs)
        old_alert = client.post(
            "/api/v1/alerts/test",
            headers={"Authorization": f"Bearer {token}"},
            json={"webhook_url": "https://hooks.slack.com/services/test"},
        )
        assert old_alert.status_code in (404, 405)

        # GitOps connect rejects internal SSRF
        bad_git = client.post(
            "/api/v1/gitops/repositories",
            headers={"Authorization": f"Bearer {token}"},
            json={"repo_url": "http://169.254.169.254/latest/meta-data/"},
        )
        assert bad_git.status_code == 400

        # Notifier returns False for private webhook URL
        from app.services.notifier import dispatch_webhook_notification

        ok = asyncio.run(
            dispatch_webhook_notification(
                webhook_url="http://10.0.0.1/webhook",
                cluster_name="prod",
                issue_type="CrashLoopBackOff",
                severity="HIGH",
                summary="test",
            )
        )
        assert ok is False
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_crypto_fails_closed_in_production(monkeypatch):
    from app.core import crypto

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("ZELQORA_ENC_KEY", raising=False)
    monkeypatch.setenv("JWT_SECRET_KEY", "prod-jwt-secret-key-12345-0123456789abcdef")

    with pytest.raises(RuntimeError):
        crypto._validate_prod_enc_config()

    with pytest.raises(RuntimeError):
        crypto.encrypt_secret("top-secret-api-key")

    monkeypatch.setenv("ZELQORA_ENC_KEY", "prod-jwt-secret-key-12345-0123456789abcdef")
    with pytest.raises(RuntimeError):
        crypto._validate_prod_enc_config()

    monkeypatch.setenv("ZELQORA_ENC_KEY", "distinct-prod-enc-key-67890-0123456789abcdef")
    crypto._validate_prod_enc_config()
    encrypted = crypto.encrypt_secret("top-secret-api-key")
    assert encrypted.startswith("enc:v1:")
    assert crypto.decrypt_secret(encrypted) == "top-secret-api-key"


def test_rate_limiter_ignores_untrusted_forwarded_for(monkeypatch):
    from app.services.audit import get_client_ip

    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1")

    untrusted_req = Request(
        {"type": "http", "headers": [(b"x-forwarded-for", b"203.0.113.99")], "client": ("198.51.100.42", 40000)}
    )
    assert RateLimitMiddleware._resolve_client_ip(untrusted_req) == "198.51.100.42"
    assert get_client_ip(untrusted_req) == "198.51.100.42"

    # Through a trusted proxy, the address it appended (the rightmost) is the client: entries further left were
    # written by the client. 10.0.0.1 is the client here unless it is a trusted proxy itself (item 26, part A).
    trusted_req = Request(
        {"type": "http", "headers": [(b"x-forwarded-for", b"203.0.113.99, 10.0.0.1")], "client": ("127.0.0.1", 40000)}
    )
    assert RateLimitMiddleware._resolve_client_ip(trusted_req) == "10.0.0.1"
    assert get_client_ip(trusted_req) == "10.0.0.1"
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1,10.0.0.0/8")
    assert RateLimitMiddleware._resolve_client_ip(trusted_req) == "203.0.113.99"
    assert get_client_ip(trusted_req) == "203.0.113.99"


def test_egress_guard_fails_closed_on_dns_error_in_production(monkeypatch):
    import socket

    def _fail_dns(*args, **kwargs):
        raise socket.gaierror("DNS lookup failed")

    monkeypatch.setattr(socket, "getaddrinfo", _fail_dns)

    monkeypatch.setenv("ENVIRONMENT", "development")
    assert validate_outbound_url("https://nonexistent.example-test.invalid/v1").startswith("https://")

    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(ValueError, match="unable to resolve"):
        validate_outbound_url("https://nonexistent.example-test.invalid/v1")
