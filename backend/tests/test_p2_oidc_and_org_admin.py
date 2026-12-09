"""Tests for P2-4: OIDC SSO (PKCE, signed state, JWKS ID-token verification, SSRF guard) and Org Admin Console."""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.core.security import create_access_token, create_refresh_token, get_password_hash
from app.db.audit_guard import purge_audit_logs_for_orgs
from app.db.database import SessionLocal
from app.db.models import ClusterDB, OrgInviteDB, OrgSettingDB, UserDB
from app.main import app
from tests.db_cleanup import ensure_orgs


def _seed_user(org_id: str, role: str = "admin", password: str = "TestPass123!") -> tuple[UserDB, str, str]:
    db = SessionLocal()
    ensure_orgs(db, org_id)
    u_id = f"usr-{uuid.uuid4().hex[:8]}"
    email = f"{u_id}@acme.test"
    try:
        user = UserDB(
            id=u_id,
            email=email,
            hashed_password=get_password_hash(password),
            full_name=f"User {role}",
            org_id=org_id,
            role=role,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        db.expunge(user)
    finally:
        db.close()
    claims = {"sub": u_id, "email": email, "org_id": org_id, "role": role}
    return user, create_access_token(claims), create_refresh_token(claims)


def _generate_rsa_jwk_pair(kid: str = "test-kid-1"):
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(priv.public_key()))
    pub_jwk["kid"] = kid
    pub_jwk["use"] = "sig"
    pub_jwk["alg"] = "RS256"
    return priv, pub_jwk


def test_org_admin_member_management_suspension_cluster_preservation_and_invites():
    org_a = f"org-adm-{uuid.uuid4().hex[:8]}"
    org_b = f"org-oth-{uuid.uuid4().hex[:8]}"
    admin_a, tok_admin_a, _ = _seed_user(org_a, role="admin")
    member_a, tok_member_a, ref_member_a = _seed_user(org_a, role="viewer")
    _, tok_admin_b, _ = _seed_user(org_b, role="admin")
    cluster_id = f"cls-keep-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        db.add(
            ClusterDB(
                id=cluster_id,
                owner_id=member_a.id,
                org_id=org_a,
                name="prod-owned-by-member",
                provider="AWS EKS",
            )
        )
        db.commit()

        with TestClient(app) as client:
            # Non-admin cannot list org members
            r_forbid = client.get("/api/v1/org/members", headers={"Authorization": f"Bearer {tok_member_a}"})
            assert r_forbid.status_code == 403

            # Admin lists members scoped strictly to org_a
            r_list = client.get("/api/v1/org/members", headers={"Authorization": f"Bearer {tok_admin_a}"})
            assert r_list.status_code == 200
            member_ids = {m["id"] for m in r_list.json()["members"]}
            assert member_ids == {admin_a.id, member_a.id}

            # Last-active-admin cannot demote or suspend themselves
            r_demote_last = client.patch(
                f"/api/v1/org/members/{admin_a.id}",
                headers={"Authorization": f"Bearer {tok_admin_a}"},
                json={"role": "operator"},
            )
            assert r_demote_last.status_code == 400
            r_suspend_last = client.patch(
                f"/api/v1/org/members/{admin_a.id}",
                headers={"Authorization": f"Bearer {tok_admin_a}"},
                json={"is_active": False},
            )
            assert r_suspend_last.status_code == 400

            # Cross-org admin cannot touch org_a member
            r_cross = client.patch(
                f"/api/v1/org/members/{member_a.id}",
                headers={"Authorization": f"Bearer {tok_admin_b}"},
                json={"role": "admin"},
            )
            assert r_cross.status_code == 404

            # Promote member to operator & suspend them -> active token, login, and refresh all blocked
            r_upd = client.patch(
                f"/api/v1/org/members/{member_a.id}",
                headers={"Authorization": f"Bearer {tok_admin_a}"},
                json={"role": "operator", "is_active": False},
            )
            assert r_upd.status_code == 200
            assert r_upd.json()["role"] == "operator"
            assert r_upd.json()["is_active"] is False

            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_member_a}"}).status_code == 401
            assert (
                client.post("/api/v1/auth/login", json={"email": member_a.email, "password": "TestPass123!"}).status_code
                == 403
            )
            assert client.post("/api/v1/auth/refresh", json={"refresh_token": ref_member_a}).status_code == 403

            # Admin cannot remove self
            assert (
                client.delete(
                    f"/api/v1/org/members/{admin_a.id}",
                    headers={"Authorization": f"Bearer {tok_admin_a}"},
                ).status_code
                == 400
            )

            # Removing member_a preserves org_a's ClusterDB (detaches owner_id instead of cascading delete)
            r_del = client.delete(
                f"/api/v1/org/members/{member_a.id}",
                headers={"Authorization": f"Bearer {tok_admin_a}"},
            )
            assert r_del.status_code == 200
            db.expire_all()
            kept_cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
            assert kept_cluster is not None
            assert kept_cluster.owner_id is None

            # Create and revoke an org invite
            r_inv = client.post(
                "/api/v1/org/invites",
                headers={"Authorization": f"Bearer {tok_admin_a}"},
                json={"email": "newdev@acme.test", "role": "operator", "expires_hours": 24},
            )
            assert r_inv.status_code == 200
            inv_id = r_inv.json()["invite_id"]

            # Cross-org cannot revoke org_a invite
            assert (
                client.delete(
                    f"/api/v1/org/invites/{inv_id}",
                    headers={"Authorization": f"Bearer {tok_admin_b}"},
                ).status_code
                == 404
            )
            r_rev = client.delete(
                f"/api/v1/org/invites/{inv_id}",
                headers={"Authorization": f"Bearer {tok_admin_a}"},
            )
            assert r_rev.status_code == 200
            assert r_rev.json()["status"] == "REVOKED"
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        db.query(ClusterDB).filter(ClusterDB.id == cluster_id).delete()
        db.query(OrgInviteDB).filter(OrgInviteDB.org_id.in_([org_a, org_b])).delete()
        purge_audit_logs_for_orgs(db, [org_a, org_b], reason="test cleanup")
        db.query(UserDB).filter(UserDB.org_id.in_([org_a, org_b])).delete()
        db.commit()
        db.close()


def test_oidc_sso_config_discovery_pkce_callback_jwks_and_guards(monkeypatch):
    org_id = f"org-sso-{uuid.uuid4().hex[:8]}"
    _, tok_admin, _ = _seed_user(org_id, role="admin")
    priv_key, pub_jwk = _generate_rsa_jwk_pair("kid-oidc-1")

    issuer = "https://idp.example.com"
    discovery_doc = {
        "issuer": issuer,
        "authorization_endpoint": f"{issuer}/oauth2/authorize",
        "token_endpoint": f"{issuer}/oauth2/token",
        "jwks_uri": f"{issuer}/oauth2/jwks.json",
    }

    issued_id_token_holder = {"token": ""}

    class _FakeResp:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._body = body

        def json(self):
            return self._body

    class _FakeAsyncClient:
        async def get(self, url: str, headers=None):
            if url.endswith("/.well-known/openid-configuration"):
                return _FakeResp(200, discovery_doc)
            if url == discovery_doc["jwks_uri"]:
                return _FakeResp(200, {"keys": [pub_jwk]})
            return _FakeResp(404, {})

        async def post(self, url: str, data=None, headers=None):
            if url == discovery_doc["token_endpoint"]:
                assert data.get("code_verifier")
                assert data.get("client_secret") == "super-oidc-secret-value"
                return _FakeResp(200, {"id_token": issued_id_token_holder["token"], "access_token": "idp-at"})
            return _FakeResp(400, {})

    @asynccontextmanager
    async def _fake_pinned_client(url: str, **kwargs):
        yield _FakeAsyncClient()

    monkeypatch.setattr("app.services.oidc_service.validate_outbound_url", lambda u, **kw: u if "169.254.169.254" not in u else (_ for _ in ()).throw(ValueError("blocked metadata IP")))
    monkeypatch.setattr("app.services.oidc_service.safe_async_http_client", _fake_pinned_client)

    db = SessionLocal()
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        with TestClient(app) as client:
            # SSRF guard blocks metadata issuer URL
            bad_cfg = client.put(
                "/api/v1/org/sso/oidc",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={"enabled": True, "issuer_url": "http://169.254.169.254", "client_id": "cid-1"},
            )
            assert bad_cfg.status_code == 400

            # Save valid OIDC config
            save_res = client.put(
                "/api/v1/org/sso/oidc",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={
                    "enabled": True,
                    "provider_name": "Acme Okta",
                    "issuer_url": issuer,
                    "client_id": "zelqora-web",
                    "client_secret": "super-oidc-secret-value",
                    "allowed_domains": ["acme.test"],
                    "default_role": "operator",
                    "auto_provision": True,
                },
            )
            assert save_res.status_code == 200
            saved_body = save_res.json()
            assert saved_body["enabled"] is True
            assert saved_body["has_client_secret"] is True
            assert "super-oidc-secret-value" not in saved_body["masked_client_secret"]

            # Verify secret is encrypted in OrgSettingDB
            raw_setting = db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id, OrgSettingDB.key == "oidc_sso").first()
            assert raw_setting is not None
            assert "super-oidc-secret-value" not in raw_setting.value_json

            # Public provider check
            prov_res = client.get(f"/api/v1/auth/oidc/providers?org_id={org_id}")
            assert prov_res.status_code == 200
            assert prov_res.json() == {"org_id": org_id, "enabled": True, "provider_name": "Acme Okta"}

            # Verify discovery endpoint
            ver_res = client.post(
                "/api/v1/org/sso/oidc/verify",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={},
            )
            assert ver_res.status_code == 200
            assert ver_res.json()["valid"] is True

            # Start OIDC PKCE flow
            start_res = client.post(
                "/api/v1/auth/oidc/start",
                json={"org_id": org_id, "redirect_uri": "https://app.zelqora.io/auth/oidc/callback"},
            )
            assert start_res.status_code == 200
            start_data = start_res.json()
            qs = parse_qs(urlparse(start_data["authorization_url"]).query)
            assert qs["code_challenge_method"] == ["S256"]
            assert qs["client_id"] == ["zelqora-web"]
            nonce = qs["nonce"][0]
            state = start_data["state"]

            # Verify PKCE code_verifier is encrypted (not plaintext) inside the signed state JWT
            unverified_state = jwt.decode(state, options={"verify_signature": False})
            assert "code_verifier" not in unverified_state
            assert unverified_state.get("code_verifier_enc", "").startswith("enc:v1:")

            # Issue RSA-2048 signed ID token for a brand-new user in allowed domain
            sso_email = f"sso-{uuid.uuid4().hex[:6]}@acme.test"
            issued_id_token_holder["token"] = jwt.encode(
                {
                    "iss": issuer,
                    "sub": "idp-sub-999",
                    "aud": "zelqora-web",
                    "nonce": nonce,
                    "email": sso_email,
                    "email_verified": True,
                    "name": "SSO Operator",
                    "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
                },
                priv_key,
                algorithm="RS256",
                headers={"kid": "kid-oidc-1"},
            )

            cb_res = client.post("/api/v1/auth/oidc/callback", json={"code": "auth-code-123", "state": state})
            assert cb_res.status_code == 200, cb_res.text
            cb_data = cb_res.json()
            assert cb_data["access_token"]
            assert cb_data["user"]["email"] == sso_email
            assert cb_data["user"]["org_id"] == org_id
            assert cb_data["user"]["role"] == "operator"

            # Replaying the same state token is rejected
            replay_res = client.post("/api/v1/auth/oidc/callback", json={"code": "auth-code-123", "state": state})
            assert replay_res.status_code == 400

            # Domain allowlist rejects non-acme.test emails
            start_res2 = client.post(
                "/api/v1/auth/oidc/start",
                json={"org_id": org_id, "redirect_uri": "https://app.zelqora.io/auth/oidc/callback"},
            )
            qs2 = parse_qs(urlparse(start_res2.json()["authorization_url"]).query)
            issued_id_token_holder["token"] = jwt.encode(
                {
                    "iss": issuer,
                    "sub": "idp-sub-outsider",
                    "aud": "zelqora-web",
                    "nonce": qs2["nonce"][0],
                    "email": "outsider@evil.org",
                    "email_verified": True,
                    "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
                },
                priv_key,
                algorithm="RS256",
                headers={"kid": "kid-oidc-1"},
            )
            dom_res = client.post(
                "/api/v1/auth/oidc/callback",
                json={"code": "code-2", "state": start_res2.json()["state"]},
            )
            assert dom_res.status_code == 403
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id).delete()
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.query(UserDB).filter(UserDB.org_id == org_id).delete()
        db.commit()
        db.close()
