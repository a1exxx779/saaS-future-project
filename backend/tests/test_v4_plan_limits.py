"""Plans and their limits on clusters, nodes and users (roadmap item 22)."""

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app import manage_plans
from app.api.auth import require_current_user
from app.core.time_utils import utc_now
from app.db import database
from app.db.database import SessionLocal, engine
from app.db.models import AuditLogDB, ClusterDB, OrganizationDB, OrgInviteDB, UserDB
from app.main import app
from app.services import oidc_service, plans
from app.services.organizations import ensure_organization
from tests.db_cleanup import ensure_orgs

client = TestClient(app)
PASSWORD = "correct-horse-battery-7"


class Org:
    """An organization on a plan, with one admin whose requests `client` makes."""

    def __init__(self, plan):
        self.id = f"org-plan-{uuid.uuid4().hex[:10]}"
        self.plan = plan
        with SessionLocal() as db:
            ensure_orgs(db, self.id)
            db.get(OrganizationDB, self.id).plan = plan
            db.commit()
        self.admin_id = self.add_user(role="admin")

    def add_user(self, role="viewer", is_active=True) -> str:
        user_id = f"usr-{uuid.uuid4().hex[:10]}"
        with SessionLocal() as db:
            db.add(UserDB(id=user_id, email=f"{user_id}@plans.test", hashed_password="x", org_id=self.id, role=role, is_active=is_active))
            db.commit()
        return user_id

    def add_invite(self, **values) -> None:
        row = {"token_hash": uuid.uuid4().hex, "expires_at": utc_now() + timedelta(hours=1), **values}
        with SessionLocal() as db:
            db.add(OrgInviteDB(org_id=self.id, **row))
            db.commit()

    def add_cluster(self, **values) -> str:
        cluster_id = f"cluster-{uuid.uuid4().hex[:10]}"
        row = {"connection_mode": "agent-push", "is_mock": False, **values}
        with SessionLocal() as db:
            db.add(ClusterDB(id=cluster_id, org_id=self.id, name=cluster_id, **row))
            db.commit()
        return cluster_id

    def usage(self) -> dict:
        with SessionLocal() as db:
            return plans.plan_view(db, self.id)["usage"]


@pytest.fixture
def make_org():
    def _make(plan):
        org = Org(plan)

        def _admin():
            with SessionLocal() as db:
                user = db.get(UserDB, org.admin_id)
                db.expunge(user)
                return user

        app.dependency_overrides[require_current_user] = _admin
        return org

    yield _make
    app.dependency_overrides.pop(require_current_user, None)


def _register_cluster(**body):
    return client.post("/api/v1/clusters", json={"name": "c", "is_mock": False, "connection_mode": "agent-push", **body})


def _register_user(**body):
    email = f"{uuid.uuid4().hex[:10]}@plans.test"
    return client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD, **body})


def _push(token, name="real", nodes=1):
    return client.post(
        "/api/v1/telemetry/push",
        headers={"X-Zelqora-Agent-Token": token},
        json={"cluster_name": name, "overall_status": "Healthy", "total_nodes": nodes, "ready_nodes": nodes, "total_pods": 3},
    )


# --------------------------------------------------------------------------- which plan


def test_the_plans_and_their_limits():
    assert {p.id: (p.max_clusters, p.max_nodes, p.max_users) for p in plans.PLANS.values()} == {
        "free": (1, 10, 3),
        "pro": (10, 50, 25),
        "enterprise": (None, None, None),
    }


@pytest.mark.parametrize("setting, expected", [(None, "free"), ("", "free"), (" Pro ", "pro"), ("enterprise", "enterprise"), ("gold", "free")])
def test_signing_up_gives_the_signup_plan(monkeypatch, setting, expected):
    if setting is None:
        monkeypatch.delenv("SIGNUP_PLAN", raising=False)
    else:
        monkeypatch.setenv("SIGNUP_PLAN", setting)
    res = _register_user()
    assert res.status_code == 200
    with SessionLocal() as db:
        assert db.get(OrganizationDB, res.json()["user"]["org_id"]).plan == expected


def test_an_organization_the_operator_configured_has_no_plan():
    with SessionLocal() as db:
        assert ensure_organization(db, f"org-plan-{uuid.uuid4().hex[:8]}").plan is None
        db.rollback()


def test_no_request_can_set_the_plan(make_org):
    org = make_org("free")
    _register_user(plan="enterprise")
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert client.request(method, "/api/v1/org/plan", json={"plan": "enterprise"}).status_code == 405
    with SessionLocal() as db:
        assert db.get(OrganizationDB, org.id).plan == "free"


# --------------------------------------------------------------------------- clusters


def test_clusters_are_added_up_to_the_plans_limit(make_org):
    org = make_org("free")
    assert _register_cluster().status_code == 200
    refused = _register_cluster()
    assert refused.status_code == 402
    assert refused.json()["detail"].startswith("The Free plan includes 1 cluster. This organization has 1, and this would add 1.")
    assert org.usage()["clusters"] == 1


@pytest.mark.parametrize("plan, existing, allowed", [("pro", 9, True), ("pro", 10, False), ("enterprise", 30, True), (None, 30, True)])
def test_each_plans_cluster_limit(make_org, plan, existing, allowed):
    org = make_org(plan)
    for _ in range(existing):
        org.add_cluster()
    assert _register_cluster().status_code == (200 if allowed else 402)


def test_removing_a_cluster_frees_its_place(make_org):
    org = make_org("free")
    cluster_id = org.add_cluster()
    assert _register_cluster().status_code == 402
    assert client.delete(f"/api/v1/clusters/{cluster_id}").status_code == 200
    assert _register_cluster().status_code == 200


def test_another_organizations_clusters_do_not_count(make_org):
    make_org("free").add_cluster()
    make_org("free")
    assert _register_cluster().status_code == 200


def test_demo_clusters_do_not_count(make_org):
    org = make_org("free")
    for _ in range(3):
        assert _register_cluster(is_mock=True, connection_mode="mock").status_code == 200
    assert org.usage()["clusters"] == 0
    assert _register_cluster().status_code == 200
    assert _register_cluster(is_mock=True, connection_mode="mock").status_code == 200


def test_a_demo_cluster_is_no_way_around_the_limit(make_org):
    """An agent can report to a demo cluster, which then shows a real one: it takes a place, or is refused."""
    org = make_org("free")
    first, second = (_register_cluster(is_mock=True, connection_mode="mock").json() for _ in range(2))
    assert _push(first["agent_token"]).status_code == 200
    assert org.usage()["clusters"] == 1
    assert _push(first["agent_token"]).status_code == 200  # it keeps reporting

    refused = _push(second["agent_token"])
    assert refused.status_code == 402
    with SessionLocal() as db:
        row = db.get(ClusterDB, second["cluster_id"])
        assert row.last_telemetry_pushed_at is None and row.connection_mode == "mock"
    assert _register_cluster().status_code == 402


def test_over_the_limit_nothing_stops_working(make_org):
    """A smaller plan than what is used: clusters keep reporting and users keep their access."""
    org = make_org("pro")
    tokens = [_register_cluster().json()["agent_token"] for _ in range(3)]
    for _ in range(5):
        org.add_user()
    with SessionLocal() as db:
        db.get(OrganizationDB, org.id).plan = "free"
        db.commit()
    assert [_push(t).status_code for t in tokens] == [200, 200, 200]
    assert client.get("/api/v1/clusters").status_code == 200
    assert client.get("/api/v1/org/plan").json()["usage"] == {"clusters": 3, "nodes": 3, "users": 6, "open_invites": 0}
    assert _register_cluster().status_code == 402


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="SQLite has no advisory locks (development only)")
def test_two_requests_cannot_both_take_the_last_place(make_org):
    org = make_org("free")
    with ThreadPoolExecutor(8) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda _: _register_cluster(), range(8)))
    assert codes == [200] + [402] * 7
    assert org.usage()["clusters"] == 1


# --------------------------------------------------------------------------- nodes


@pytest.mark.parametrize("plan, nodes, allowed", [("pro", 49, True), ("pro", 50, False), ("enterprise", 900, True), (None, 900, True)])
def test_no_cluster_is_added_once_the_nodes_are_used(make_org, plan, nodes, allowed):
    org = make_org(plan)
    org.add_cluster(total_nodes=nodes - 9)
    org.add_cluster(total_nodes=9)
    added = _register_cluster()
    assert added.status_code == (200 if allowed else 402)
    if not allowed:
        assert added.json()["detail"].startswith(
            "The Pro plan includes 50 nodes in all clusters together. This organization's clusters have 50, so no cluster"
        )


def test_a_connected_cluster_grows_past_the_limit_and_keeps_reporting(make_org):
    """Nodes often come from autoscaling during an incident: the cluster must not lose its monitoring then."""
    org = make_org("pro")
    token = _register_cluster().json()["agent_token"]
    assert [_push(token, nodes=n).status_code for n in (3, 60, 61)] == [200, 200, 200]
    assert org.usage()["nodes"] == 61
    assert _register_cluster().status_code == 402
    assert _push(token, nodes=12).status_code == 200  # it shrank again
    assert _register_cluster().status_code == 200


def test_which_nodes_count(make_org):
    make_org("pro").add_cluster(total_nodes=40)  # another organization's
    org = make_org("pro")
    assert org.usage()["nodes"] == 0
    org.add_cluster(total_nodes=4)
    org.add_cluster(total_nodes=None)  # hasn't reported yet
    org.add_cluster(total_nodes=-40)  # a wrong report hides no other nodes
    org.add_cluster(is_mock=True, connection_mode="mock", total_nodes=30)  # a demo
    org.add_cluster(is_mock=True, connection_mode="agent-push", total_nodes=5, last_telemetry_pushed_at=utc_now())  # shows a real one
    assert org.usage()["nodes"] == 9


def test_a_demo_cluster_becomes_real_only_while_nodes_are_left(make_org):
    org = make_org("pro")
    demo = _register_cluster(is_mock=True, connection_mode="mock").json()
    org.add_cluster(total_nodes=50)
    assert _push(demo["agent_token"]).status_code == 402


def test_a_backup_adds_clusters_only_while_nodes_are_left(make_org):
    org = make_org("pro")
    existing = org.add_cluster(total_nodes=55)
    assert client.post("/api/v1/org/import", json=_bundle({"id": existing, "total_nodes": 55})).status_code == 200
    assert client.post("/api/v1/org/import", json=_bundle({})).status_code == 402
    assert org.usage()["clusters"] == 1


# --------------------------------------------------------------------------- restoring a backup


def _bundle(*clusters):
    return {"clusters": [{"id": f"cluster-{uuid.uuid4().hex[:10]}", "name": "restored", **c} for c in clusters]}


def test_a_backup_with_too_many_clusters_restores_nothing(make_org):
    org = make_org("free")
    refused = client.post("/api/v1/org/import", json=_bundle({}, {}))
    assert refused.status_code == 402
    assert org.usage()["clusters"] == 0


def test_a_backup_of_an_organization_at_its_limit_restores(make_org):
    """Its clusters that still exist add nothing, and its demo clusters come back as demo clusters."""
    org = make_org("free")
    org.add_cluster()
    demo = org.add_cluster(is_mock=True, connection_mode="mock")
    bundle = client.get("/api/v1/org/export").json()
    assert client.post("/api/v1/org/import", json=bundle).status_code == 200
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.org_id == org.id).delete()
        db.commit()
    assert client.post("/api/v1/org/import", json=bundle).status_code == 200
    assert org.usage()["clusters"] == 1
    with SessionLocal() as db:
        assert db.get(ClusterDB, demo).is_mock is True


# --------------------------------------------------------------------------- users


def test_invites_promise_the_places_that_are_left(make_org):
    org = make_org("free")  # 3 users, the admin is one
    org.add_invite(expires_at=utc_now() - timedelta(hours=1))  # expired: no place
    org.add_invite(used_at=utc_now())  # used: that user is counted as a user
    org.add_user(is_active=False)  # suspended: no place
    first = client.post("/api/v1/org/invites", json={})
    assert first.status_code == 200
    assert client.post("/api/v1/org/invites", json={}).status_code == 200
    refused = client.post("/api/v1/org/invites", json={})
    assert refused.status_code == 402
    assert "has 1 active user and 2 open invites" in refused.json()["detail"]
    assert client.delete(f"/api/v1/org/invites/{first.json()['invite_id']}").status_code == 200
    assert client.post("/api/v1/org/invites", json={}).status_code == 200


def test_joining_a_full_organization_is_refused_and_keeps_the_invite(make_org):
    org = make_org("free")
    token = client.post("/api/v1/org/invites", json={"role": "operator"}).json()["invite_token"]
    extra = org.add_user()
    org.add_user()
    refused = _register_user(invite_token=token)
    assert refused.status_code == 402
    assert "Free plan includes 3 users, and every place is taken" in refused.json()["detail"]

    with SessionLocal() as db:
        db.get(UserDB, extra).is_active = False
        db.commit()
    joined = _register_user(invite_token=token)
    assert joined.status_code == 200
    assert joined.json()["user"]["org_id"] == org.id


def test_reactivating_a_user_needs_a_place(make_org):
    org = make_org("free")
    org.add_user()
    org.add_user()
    suspended = org.add_user(is_active=False)
    url = f"/api/v1/org/members/{suspended}"
    assert client.patch(url, json={"is_active": True}).status_code == 402
    assert client.patch(url, json={"role": "operator"}).status_code == 200  # changes no place
    with SessionLocal() as db:
        assert db.get(UserDB, suspended).is_active is False


def test_changing_an_active_user_in_a_full_organization_works(make_org):
    org = make_org("free")
    member = org.add_user()
    org.add_user()
    assert client.patch(f"/api/v1/org/members/{member}", json={"role": "operator", "is_active": True}).status_code == 200


@contextmanager
def _identity_provider(org_id, claims):
    """Stands in for the identity provider; the code that decides who may sign in is the real one."""
    token_endpoint = AsyncMock()
    token_endpoint.__aenter__.return_value.post.return_value = httpx.Response(200, json={"id_token": "signed"})
    issuer = "https://idp.plans.test"
    config = {**oidc_service.DEFAULT_OIDC_CONFIG, "enabled": True, "issuer_url": issuer, "client_id": "zelqora"}
    with (
        patch.object(
            oidc_service,
            "_decode_and_consume_oidc_state",
            return_value={"org_id": org_id, "nonce": "n", "code_verifier": "v", "redirect_uri": "https://app.plans.test/cb"},
        ),
        patch.object(oidc_service, "get_org_oidc_config_raw", return_value=config),
        patch.object(
            oidc_service,
            "fetch_oidc_discovery",
            AsyncMock(return_value={"issuer": issuer, "token_endpoint": f"{issuer}/token", "jwks_uri": f"{issuer}/jwks"}),
        ),
        patch.object(oidc_service, "safe_async_http_client", return_value=token_endpoint),
        patch.object(oidc_service, "_verify_id_token_with_jwks", AsyncMock(return_value=claims)),
    ):
        yield


def _sign_in(db):
    return asyncio.run(oidc_service.complete_oidc_callback_service(db, code="c", state="s"))["user"]


@pytest.mark.parametrize("plan, others, allowed", [("free", 1, True), ("free", 2, False), (None, 10, True)])
def test_a_first_single_sign_on_needs_a_place(make_org, plan, others, allowed):
    org = make_org(plan)
    for _ in range(others):
        org.add_user()
    claims = {"sub": uuid.uuid4().hex, "email": f"{uuid.uuid4().hex[:8]}@plans.test", "email_verified": True}
    with SessionLocal() as db, _identity_provider(org.id, claims):
        if allowed:
            first = _sign_in(db)
            assert first.org_id == org.id
            assert _sign_in(db).id == first.id  # later sign-ins need no place, even in a full organization
        else:
            with pytest.raises(HTTPException) as refused:
                _sign_in(db)
            assert refused.value.status_code == 402
    assert org.usage()["users"] == 1 + others + (1 if allowed else 0)


# --------------------------------------------------------------------------- what the organization and operator see


def test_every_member_sees_the_plan_and_its_use(make_org):
    org = make_org("free")
    org.add_cluster(total_nodes=4)
    org.add_invite()
    assert client.get("/api/v1/org/plan").json() == {
        "plan": "free",
        "name": "Free",
        "limits": {"clusters": 1, "nodes": 10, "users": 3},
        "usage": {"clusters": 1, "nodes": 4, "users": 1, "open_invites": 1},
    }
    make_org(None)
    unlimited = client.get("/api/v1/org/plan").json()
    assert (unlimited["plan"], unlimited["limits"]) == (None, {"clusters": None, "nodes": None, "users": None})


def test_the_operator_sets_and_lists_plans(make_org, capsys):
    org = make_org(None)
    org.add_cluster()
    assert manage_plans.main(["set", org.id, "free"]) == 0
    assert capsys.readouterr().out == f"{org.id}: none -> free\n"
    assert _register_cluster().status_code == 402
    assert manage_plans.main(["set", org.id, "free"]) == 0  # no change, nothing to audit
    assert manage_plans.main(["set", org.id, "none"]) == 0
    assert _register_cluster().status_code == 200

    with SessionLocal() as db:
        rows = db.query(AuditLogDB).filter(AuditLogDB.org_id == org.id, AuditLogDB.action == "ORG_PLAN_CHANGED").all()
        assert sorted(r.details for r in rows) == ["plan:free->none", "plan:none->free"]

    capsys.readouterr()
    assert manage_plans.main(["list"]) == 0
    line = next(row for row in capsys.readouterr().out.splitlines() if row.startswith(org.id))
    assert line.split()[1:6] == ["none", "2", "1", "0", "-"]


def test_the_operator_sees_who_is_over_a_limit(make_org, capsys):
    at_limit, over = make_org("free"), make_org("free")
    at_limit.add_cluster(total_nodes=10)
    over.add_cluster(total_nodes=11)
    for _ in range(3):
        over.add_user()
    assert manage_plans.main(["list"]) == 0
    lines = {row.split()[0]: row.split()[1:6] for row in capsys.readouterr().out.splitlines()}
    assert lines[at_limit.id] == ["free", "1", "1", "10", "-"]
    assert lines[over.id] == ["free", "1", "4", "11", "nodes,users"]


def test_the_operators_command_refuses_mistakes(capsys):
    assert manage_plans.main(["set", "org-that-does-not-exist", "pro"]) == 1
    assert "There is no organization" in capsys.readouterr().err
    with pytest.raises(SystemExit) as refused:
        manage_plans.main(["set", "org-default", "gold"])
    assert refused.value.code == 2


def test_an_unknown_plan_in_the_database_is_logged_and_limits_nothing(make_org, caplog):
    make_org("retired-plan").add_cluster()
    assert _register_cluster().status_code == 200
    assert "unknown plan 'retired-plan'" in caplog.text


def test_a_development_database_from_before_plans_gets_the_column(tmp_path, monkeypatch):
    old = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with old.begin() as conn:
        conn.execute(text("CREATE TABLE organizations (id VARCHAR PRIMARY KEY, name VARCHAR NOT NULL, created_at VARCHAR NOT NULL)"))
        conn.execute(text("CREATE TABLE users (id VARCHAR PRIMARY KEY, org_id VARCHAR)"))
        conn.execute(text("INSERT INTO users VALUES ('u1', 'org-old')"))
    monkeypatch.setattr(database, "engine", old)
    database._ensure_dev_organizations()
    database._ensure_dev_organizations()
    with old.connect() as conn:
        assert conn.execute(text("SELECT plan FROM organizations WHERE id = 'org-old'")).all() == [(None,)]
    old.dispose()
