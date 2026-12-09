"""Regression tests for cross-PR hardening (#53-#56): verify token non-exfiltration, netloc secret clearing, Postgres audit advisory lock, and audit-log parity."""

from __future__ import annotations

import asyncio
import uuid
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.core.security import create_access_token, get_password_hash
from app.db.audit_guard import purge_audit_logs_for_orgs
from app.db.database import SessionLocal
from app.db.models import OrgSettingDB, UserDB
from app.main import app
from app.services.audit import _acquire_pg_audit_lock_if_needed, _audit_pg_lock_key
from app.services.gitops_controllers_service import save_org_gitops_controllers_config
from app.services.observability_context_service import (
    update_observability_context_config,
    verify_observability_connections,
)
from app.services.oidc_service import save_org_oidc_config
from tests.db_cleanup import ensure_orgs


def _seed_admin(org_id: str) -> tuple[UserDB, str]:
    db = SessionLocal()
    ensure_orgs(db, org_id)
    u_id = f"usr-{uuid.uuid4().hex[:8]}"
    email = f"{u_id}@hardening.test"
    try:
        user = UserDB(
            id=u_id,
            email=email,
            hashed_password=get_password_hash("TestPass123!"),
            full_name="Hardening Admin",
            org_id=org_id,
            role="admin",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        db.expunge(user)
    finally:
        db.close()
    tok = create_access_token({"sub": u_id, "email": email, "org_id": org_id, "role": "admin"})
    return user, tok


def test_observability_verify_does_not_exfiltrate_saved_tokens_to_new_url(monkeypatch):
    org_id = f"org-obs-exf-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as setup_db:
        ensure_orgs(setup_db, org_id)
    captured_headers: list[tuple[str, dict]] = []

    class _FakeResp:
        status_code = 200

    class _FakeClient:
        def __init__(self, timeout=None):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            captured_headers.append((url, dict(headers or {})))
            return _FakeResp()

    monkeypatch.setattr("app.services.observability_context_service.validate_outbound_url", lambda u, **kw: u)

    db = SessionLocal()
    try:
        update_observability_context_config(
            org_id=org_id,
            prometheus_enabled=True,
            prometheus_url="https://prom.acme.io",
            prometheus_auth_token="prom-secret-token-12345",
            loki_enabled=True,
            loki_url="https://loki.acme.io",
            loki_auth_token="loki-secret-token-67890",
            validator_fn=lambda u, **kw: u,
        )

        # 1. Probing SAME saved URLs with masked/omitted tokens reuses saved tokens
        asyncio.run(
            verify_observability_connections(
                org_id=org_id,
                prometheus_url="https://prom.acme.io",
                prometheus_auth_token="prom...2345",
                loki_url="https://loki.acme.io",
                loki_auth_token=None,
                client_cls=_FakeClient,
            )
        )
        assert captured_headers[0][1].get("Authorization") == "Bearer prom-secret-token-12345"
        assert captured_headers[1][1].get("Authorization") == "Bearer loki-secret-token-67890"

        captured_headers.clear()

        # 2. Probing DIFFERENT URLs with masked/omitted tokens MUST NOT transmit saved tokens
        asyncio.run(
            verify_observability_connections(
                org_id=org_id,
                prometheus_url="https://attacker.example.com",
                prometheus_auth_token="prom...2345",
                loki_url="https://attacker-loki.example.com",
                loki_auth_token=None,
                client_cls=_FakeClient,
            )
        )
        assert "Authorization" not in captured_headers[0][1]
        assert "Authorization" not in captured_headers[1][1]
    finally:
        db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id).delete()
        db.commit()
        db.close()


def test_netloc_change_clears_stored_secrets_across_obs_oidc_and_gitops_controllers(monkeypatch):
    org_id = f"org-netloc-{uuid.uuid4().hex[:8]}"
    admin, _ = _seed_admin(org_id)
    monkeypatch.setattr("app.services.oidc_service.validate_outbound_url", lambda u, **kw: u)
    monkeypatch.setattr("app.services.gitops_controllers_service.validate_outbound_url", lambda u, **kw: u)

    db = SessionLocal()
    try:
        # 1. Observability Context: changing host with masked token clears stored token
        update_observability_context_config(
            org_id=org_id,
            prometheus_enabled=True,
            prometheus_url="https://prom-a.acme.io",
            prometheus_auth_token="secret-prom-tok-aaaa",
            validator_fn=lambda u, **kw: u,
        )
        after_obs = update_observability_context_config(
            org_id=org_id,
            prometheus_url="https://prom-b.other.io",
            prometheus_auth_token="secr...aaaa",
            validator_fn=lambda u, **kw: u,
        )
        assert after_obs["prometheus_token_configured"] is False

        # 2. OIDC SSO: changing issuer host with masked secret clears client_secret
        save_org_oidc_config(
            db,
            org_id=org_id,
            payload={
                "enabled": True,
                "issuer_url": "https://idp-a.acme.io",
                "client_id": "cid-1",
                "client_secret": "oidc-super-secret-1111",
            },
            actor=admin,
        )
        after_oidc = save_org_oidc_config(
            db,
            org_id=org_id,
            payload={
                "enabled": True,
                "issuer_url": "https://idp-b.other.io",
                "client_id": "cid-1",
                "client_secret": "oidc...1111",
            },
            actor=admin,
        )
        assert after_oidc["has_client_secret"] is False

        # 3. GitOps Controllers: changing Argo CD / Flux host with masked token clears stored token
        save_org_gitops_controllers_config(
            db,
            org_id=org_id,
            payload={
                "argocd_enabled": True,
                "argocd_url": "https://argocd-a.acme.io",
                "argocd_token": "argo-secret-token-1111",
                "flux_enabled": True,
                "flux_url": "https://flux-a.acme.io",
                "flux_token": "flux-secret-token-2222",
            },
            actor=admin,
        )
        after_ctrl = save_org_gitops_controllers_config(
            db,
            org_id=org_id,
            payload={
                "argocd_enabled": True,
                "argocd_url": "https://argocd-b.other.io",
                "argocd_token": "argo...1111",
                "flux_enabled": True,
                "flux_url": "https://flux-b.other.io",
                "flux_token": None,
            },
            actor=admin,
        )
        assert after_ctrl["has_argocd_token"] is False
        assert after_ctrl["has_flux_token"] is False
    finally:
        db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id).delete()
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.query(UserDB).filter(UserDB.org_id == org_id).delete()
        db.commit()
        db.close()


def test_postgres_audit_advisory_lock_helper_and_audit_logs_verify_parity():
    # 1. Verify PostgreSQL dialect acquires deterministic transaction-scoped advisory lock
    fake_db = MagicMock()
    fake_bind = MagicMock()
    fake_bind.dialect.name = "postgresql"
    fake_db.get_bind.return_value = fake_bind

    _acquire_pg_audit_lock_if_needed(fake_db, "org-prod-1")
    assert fake_db.execute.call_count == 1
    sql_arg, params_arg = fake_db.execute.call_args[0]
    assert "pg_advisory_xact_lock" in str(sql_arg)
    assert params_arg == {"k": _audit_pg_lock_key("org-prod-1")}
    assert 0 <= params_arg["k"] <= 0x7FFFFFFFFFFFFFFF

    # 2. Verify GET /api/v1/audit-logs and GET /api/v1/audit-logs/verify share identical org-default query scoping
    _, tok_default = _seed_admin("org-default")
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    db = SessionLocal()
    try:
        with TestClient(app) as client:
            r_list = client.get("/api/v1/audit-logs?limit=500", headers={"Authorization": f"Bearer {tok_default}"})
            r_ver = client.get("/api/v1/audit-logs/verify", headers={"Authorization": f"Bearer {tok_default}"})
            assert r_list.status_code == 200 and r_ver.status_code == 200
            if r_ver.json()["total_records"] <= 500:
                assert r_list.json()["count"] == r_ver.json()["total_records"]
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        db.query(UserDB).filter(UserDB.email.like("%@hardening.test")).delete()
        db.commit()
        db.close()
