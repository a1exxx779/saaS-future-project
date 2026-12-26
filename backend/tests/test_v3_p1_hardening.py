"""Regression tests for Audit v3 PR 1 hardening (V3-1, V3-3, V3-4, V3-9, V3-10)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from types import SimpleNamespace
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from app.api.ops_routes import _discover_remote_branches
from app.core.observability import sanitize_request_id
from app.core.security import create_access_token, get_password_hash
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, UserDB
from app.main import APP_VERSION, app
from tests.db_cleanup import ensure_orgs


def _seed_user(org_id: str, role: str = "admin") -> str:
    db = SessionLocal()
    u_id = f"usr-{uuid.uuid4().hex[:8]}"
    email = f"{u_id}@zelqora.test"
    try:
        db.add(
            UserDB(
                id=u_id,
                email=email,
                hashed_password=get_password_hash("TestPass123!"),
                full_name="V3 Test User",
                org_id=org_id,
                role=role,
            )
        )
        db.commit()
    finally:
        db.close()
    return create_access_token({"sub": u_id, "email": email, "org_id": org_id, "role": role})


def test_v3_1_metrics_requires_auth_in_prod_and_ignores_caller_org_id(monkeypatch):
    org_a = f"org-{uuid.uuid4().hex[:8]}"
    org_b = f"org-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as setup_db:
        ensure_orgs(setup_db, org_a, org_b)
    admin_a_tok = _seed_user(org_a, role="admin")
    viewer_a_tok = _seed_user(org_a, role="viewer")

    c_a = f"cls-{uuid.uuid4().hex[:8]}"
    c_b1 = f"cls-{uuid.uuid4().hex[:8]}"
    c_b2 = f"cls-{uuid.uuid4().hex[:8]}"
    inc_b = f"inc-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        db.add(ClusterDB(id=c_a, name="org-a-c1", org_id=org_a, overall_status="Healthy", problematic_pods_count=0))
        db.add(ClusterDB(id=c_b1, name="org-b-c1", org_id=org_b, overall_status="Healthy", problematic_pods_count=0))
        db.add(ClusterDB(id=c_b2, name="org-b-c2", org_id=org_b, overall_status="Degraded", problematic_pods_count=2))
        db.add(
            IncidentDB(
                id=inc_b,
                org_id=org_b,
                cluster_id=c_b2,
                cluster_name="org-b-c2",
                issue_type="CrashLoopBackOff",
                status="ACTIVE",
            )
        )
        db.commit()

        with TestClient(app) as client:
            # In production without METRICS_BEARER_TOKEN, unauthenticated scrape is rejected (401)
            monkeypatch.setenv("ENVIRONMENT", "production")
            monkeypatch.delenv("METRICS_BEARER_TOKEN", raising=False)
            assert client.get("/metrics").status_code == 401

            # Viewer role cannot scrape org metrics (403)
            assert (
                client.get("/metrics", headers={"Authorization": f"Bearer {viewer_a_tok}"}).status_code
                == 403
            )

            # Admin JWT can scrape own org metrics, and caller ?org_id= cannot override to org_b
            res_admin = client.get(
                f"/metrics?org_id={org_b}",
                headers={"Authorization": f"Bearer {admin_a_tok}"},
            )
            assert res_admin.status_code == 200
            assert "zelqora_active_clusters 1\n" in res_admin.text
            assert "zelqora_active_incidents 0\n" in res_admin.text
    finally:
        db.rollback()
        db.query(IncidentDB).filter(IncidentDB.id == inc_b).delete()
        db.query(ClusterDB).filter(ClusterDB.id.in_([c_a, c_b1, c_b2])).delete()
        db.commit()
        db.close()


def test_v3_3_webhook_rejects_global_env_secret_without_tenant_config(monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "global_env_secret_should_not_work")
    monkeypatch.setenv("PAGERDUTY_WEBHOOK_SECRET", "pd_global_env_secret_should_not_work")

    raw_form = urlencode(
        {
            "payload": json.dumps(
                {
                    "type": "block_actions",
                    "user": {"username": "attacker"},
                    "actions": [{"value": "approve:rem-123"}],
                }
            )
        }
    ).encode("utf-8")
    ts = str(int(time.time()))
    base = f"v0:{ts}:".encode("utf-8") + raw_form
    sig = "v0=" + hmac.new(b"global_env_secret_should_not_work", base, hashlib.sha256).hexdigest()

    with TestClient(app) as client:
        res = client.post(
            "/api/v1/integrations/slack/actions",
            content=raw_form,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": sig,
                "X-Zelqora-Org-Id": "org-victim",
            },
        )
        assert res.status_code == 401


def test_v3_9_request_id_sanitization_version_and_terminal_banner(admin_stream_token):
    assert sanitize_request_id("req-valid_123:abc.45") == "req-valid_123:abc.45"
    # Newlines / control characters / overlong strings are rejected and replaced with a 32-char UUID hex
    injected = sanitize_request_id("bad\nINFO [spoofed] fake log line")
    assert "\n" not in injected and len(injected) == 32
    overlong = sanitize_request_id("a" * 200)
    assert len(overlong) == 32

    with TestClient(app) as client:
        root_res = client.get("/", headers={"X-Request-ID": "bad\r\nheader"})
        assert root_res.status_code == 200
        assert root_res.json()["version"] == APP_VERSION
        assert APP_VERSION != "1.0.0"
        echoed = root_res.headers.get("X-Request-ID", "")
        assert echoed != "bad\r\nheader" and len(echoed) == 32

        with client.websocket_connect(f"/api/v1/terminal/ws?token={admin_stream_token}") as ws:
            first = ws.receive_json()
            assert "Read-only. Answers come from each" in first["data"] and "last report" in first["data"]
            assert "Live Character-by-Character PTY Keystroke Streaming Active" not in first["data"]


def test_v3_10_discover_remote_branches_host_validation_and_no_token_in_argv(monkeypatch):
    calls: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(cmd, **kwargs):
        calls.append((list(cmd), dict(kwargs.get("env") or {})))
        return SimpleNamespace(returncode=0, stdout="abc123\trefs/heads/main\n")

    monkeypatch.setattr("app.api.ops_routes.validate_outbound_url", lambda u, **kw: u)
    monkeypatch.setattr("subprocess.run", fake_run)

    # 1. Legitimate https://github.com repo passes auth via GIT_CONFIG env, never in argv URL
    secret_tok = "ghp_super_secret_token_999"
    branches = _discover_remote_branches("https://github.com/acme/repo.git", secret_tok)
    assert branches == ["main"]
    assert len(calls) == 1
    cmd_args, env_passed = calls[0]
    assert all(secret_tok not in arg for arg in cmd_args)
    assert env_passed.get("GIT_CONFIG_KEY_0") == "http.https://github.com/.extraheader"
    assert "Authorization: Basic " in env_passed.get("GIT_CONFIG_VALUE_0", "")

    # 2. Lookalike host containing 'github.com' in path or subdomain must NOT receive the GitHub token
    calls.clear()
    _discover_remote_branches("https://evil.example.com/github.com/repo.git", secret_tok)
    assert len(calls) == 1
    _, evil_env = calls[0]
    assert "GIT_CONFIG_VALUE_0" not in evil_env
