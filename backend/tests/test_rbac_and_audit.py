"""Tests for RBAC role enforcement, multi-tenant org_id isolation, and audit logging."""

from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.db.database import SessionLocal
from app.db.models import UserDB
from app.main import app

client = TestClient(app)


@contextmanager
def _as_user(user: UserDB):
    db = SessionLocal()
    try:
        existing = db.query(UserDB).filter(UserDB.id == user.id).first()
        if not existing:
            db_user = UserDB(
                id=user.id,
                email=user.email,
                hashed_password="test-hashed-password",
                full_name=user.full_name,
                org_id=user.org_id,
                role=user.role,
            )
            db.add(db_user)
            db.commit()
    finally:
        db.close()

    prev = dict(app.dependency_overrides)
    app.dependency_overrides[require_current_user] = lambda: user
    try:
        yield
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def test_viewer_is_read_only():
    viewer = UserDB(
        id="usr-viewer-1",
        email="viewer@org-rbac.io",
        full_name="Viewer User",
        org_id="org-rbac",
        role="viewer",
    )
    with _as_user(viewer):
        assert client.get("/api/v1/clusters").status_code == 200
        assert client.get("/api/v1/incidents").status_code == 200
        assert client.get("/api/v1/cost-radar").status_code == 200

        # Mutations & admin endpoints must return 403
        assert client.post("/api/v1/clusters", json={"name": "v-cluster", "is_mock": True}).status_code == 403
        assert client.post("/api/v1/clusters/c-any/self-heal?dry_run=true").status_code == 403
        assert client.post("/api/v1/settings/ai-config", json={"enabled": False}).status_code == 403
        assert client.get("/api/v1/settings/ai-config").status_code == 403
        assert client.get("/api/v1/audit-logs").status_code == 403


def test_operator_can_remediate_but_not_access_admin_endpoints():
    operator = UserDB(
        id="usr-op-1",
        email="op@org-rbac.io",
        full_name="Operator User",
        org_id="org-rbac",
        role="operator",
    )
    with _as_user(operator):
        res_create = client.post(
            "/api/v1/clusters",
            json={"name": "op-demo-cluster", "provider": "Azure AKS", "is_mock": True},
        )
        assert res_create.status_code == 200
        cluster_id = res_create.json()["cluster_id"]

        res_heal = client.post(f"/api/v1/clusters/{cluster_id}/self-heal?pod_name=web-0&dry_run=true")
        assert res_heal.status_code == 200

        # Admin-only endpoints must return 403 for operator
        assert client.get(f"/api/v1/clusters/{cluster_id}/token").status_code == 403
        assert client.post(f"/api/v1/clusters/{cluster_id}/token/rotate").status_code == 403
        assert client.get("/api/v1/settings/ai-config").status_code == 403
        assert client.post("/api/v1/settings/ai-config", json={"enabled": False}).status_code == 403
        assert client.get("/api/v1/audit-logs").status_code == 403
        assert client.delete("/api/v1/clusters").status_code == 403

        # Cleanup
        assert client.delete(f"/api/v1/clusters/{cluster_id}").status_code == 200


def test_multi_tenant_org_isolation_and_audit_logs():
    admin_a = UserDB(id="usr-a", email="a@org-alpha.io", full_name="Admin A", org_id="org-alpha", role="admin")
    admin_b = UserDB(id="usr-b", email="b@org-beta.io", full_name="Admin B", org_id="org-beta", role="admin")

    with _as_user(admin_a):
        c_res = client.post("/api/v1/clusters", json={"name": "alpha-prod", "is_mock": True})
        assert c_res.status_code == 200
        alpha_id = c_res.json()["cluster_id"]

        assert client.post(f"/api/v1/clusters/{alpha_id}/token/rotate").status_code == 200
        deleted_id = client.post("/api/v1/clusters", json={"name": "alpha-old", "is_mock": True}).json()["cluster_id"]
        assert client.delete(f"/api/v1/clusters/{deleted_id}").status_code == 200

        logs_a = client.get("/api/v1/audit-logs").json()["logs"]
        actions_a = {row["action"] for row in logs_a}
        assert {"CLUSTER_REGISTER", "TOKEN_ROTATE", "CLUSTER_DELETE"}.issubset(actions_a)

    with _as_user(admin_b):
        # Org B cannot see or touch Org A's cluster
        list_b = client.get("/api/v1/clusters").json()
        assert all(c["cluster_id"] != alpha_id for c in list_b)
        assert client.get(f"/api/v1/clusters/{alpha_id}").status_code == 404
        assert client.post(f"/api/v1/clusters/{alpha_id}/self-heal?dry_run=true").status_code == 404
        assert client.delete(f"/api/v1/clusters/{alpha_id}").status_code == 404

        # Org B audit logs do not leak Org A events
        logs_b = client.get("/api/v1/audit-logs").json()["logs"]
        assert all(row["org_id"] == "org-beta" for row in logs_b)

    with _as_user(admin_a):
        assert client.delete(f"/api/v1/clusters/{alpha_id}").status_code == 200


def test_registration_assigns_isolated_org_and_admin_first_user():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        r1 = client.post(
            "/api/v1/auth/register",
            json={"email": "founder@acme-test.io", "password": "StrongPassword123!"},
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["user"]["role"] == "admin"
        org_id = d1["user"]["org_id"]
        token1 = d1["access_token"]

        # Uninvited signup passing client org_id must NOT join org_id; it gets a fresh isolated org
        r_uninvited = client.post(
            "/api/v1/auth/register",
            json={"email": "stranger@acme-test.io", "password": "StrongPassword123!", "org_id": org_id},
        )
        assert r_uninvited.status_code == 200
        assert r_uninvited.json()["user"]["org_id"] != org_id
        assert r_uninvited.json()["user"]["role"] == "admin"

        # Invited user joins the existing org with the invited role
        inv = client.post(
            "/api/v1/org/invites",
            headers={"Authorization": f"Bearer {token1}"},
            json={"email": "analyst@acme-test.io", "role": "viewer"},
        )
        assert inv.status_code == 200
        invite_token = inv.json()["invite_token"]

        r2 = client.post(
            "/api/v1/auth/register",
            json={
                "email": "analyst@acme-test.io",
                "password": "StrongPassword123!",
                "invite_token": invite_token,
            },
        )
        assert r2.status_code == 200
        assert r2.json()["user"]["role"] == "viewer"
        assert r2.json()["user"]["org_id"] == org_id
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
