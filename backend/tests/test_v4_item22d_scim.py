"""SCIM user provisioning (roadmap item 22, part D): an organization's identity provider creates, updates and
deactivates its users. The requests are the ones Okta and Microsoft Entra ID document."""

import asyncio
import json
import time
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app import main
from app.api import telemetry_routes
from app.core.security import create_access_token, create_refresh_token, create_stream_token
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, OrganizationDB, OrgInviteDB, ScimTokenDB, UserDB, save_org_setting
from app.main import app
from app.services import plans
from app.services.saml_service import SAML_SETTING_KEY
from app.services.sso_accounts import sign_in_sso_identity
from tests.db_cleanup import ensure_orgs

BASE = "https://zelqora.test"
USERS = "/api/v1/scim/v2/Users"
USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"


@pytest.fixture
def client():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.update(prev)


def _member(org_id, role="viewer", **kw):
    with SessionLocal() as db:
        user = UserDB(id=f"usr-{uuid.uuid4().hex[:12]}", email=kw.pop("email", _mail()), hashed_password="x", org_id=org_id,
                      role=role, full_name=kw.pop("full_name", "Member"), is_active=kw.pop("is_active", True), **kw)
        db.add(user)
        db.commit()
        return SimpleNamespace(id=user.id, email=user.email, org_id=org_id, role=role)


def _mail(name="user", domain="acme.test"):
    return f"{name}-{uuid.uuid4().hex[:10]}@{domain}"


def _claims(user):
    return {"sub": user.id, "email": user.email, "org_id": user.org_id, "role": user.role}


def _session(user):
    return {"Authorization": f"Bearer {create_access_token(_claims(user))}"}


def _new_org(client, monkeypatch):
    monkeypatch.setenv("SAML_SP_BASE_URL", BASE)
    org_id = f"org-scim-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        ensure_orgs(db, org_id)
    admin = _member(org_id, "admin")
    made = client.post("/api/v1/org/scim/tokens", headers=_session(admin))
    assert made.status_code == 201, made.text
    token = made.json()["token"]
    return SimpleNamespace(id=org_id, admin=admin, token=token, token_id=made.json()["id"],
                           h={"Authorization": f"Bearer {token}", "Content-Type": "application/scim+json"})


@pytest.fixture
def org(client, monkeypatch):
    return _new_org(client, monkeypatch)


def _okta_user(email, **kw):
    """The body Okta documents for a new user."""
    return {"schemas": [USER_SCHEMA], "userName": email, "name": {"givenName": "Ana", "familyName": "Pop"},
            "emails": [{"primary": True, "value": email, "type": "work"}], "displayName": "Ana Pop", "locale": "en-US",
            "externalId": "00ujl29u0le5T6Aj10h7", "groups": [], "password": "1mz050nq", "active": True, **kw}


def _create(client, org, email=None, **kw):
    res = client.post(USERS, headers=org.h, json=_okta_user(email or _mail("ana"), **kw))
    assert res.status_code == 201, res.text
    return res.json()


def _patch(client, org, user_id, *operations):
    return client.patch(f"{USERS}/{user_id}", headers=org.h, json={"schemas": [PATCH_SCHEMA], "Operations": list(operations)})


def _row(user_id):
    with SessionLocal() as db:
        return db.get(UserDB, user_id)


def _audit(org_id, action):
    with SessionLocal() as db:
        rows = db.query(AuditLogDB).filter(AuditLogDB.org_id == org_id, AuditLogDB.action == action).all()
        return [(r.result, r.target, r.actor_email, r.details or "") for r in rows]


def _set_plan(org_id, plan):
    with SessionLocal() as db:
        db.get(OrganizationDB, org_id).plan = plan
        db.commit()


def _set_saml(org_id, **cfg):
    with SessionLocal() as db:
        save_org_setting(org_id, SAML_SETTING_KEY, {"enabled": True, "idp_entity_id": "idp", "idp_sso_url": "https://idp.test/sso",
                                                    "idp_certificates": "saved", **cfg}, db=db)


def _refusal(res, status, scim_type=None):
    assert res.status_code == status, res.text
    assert res.headers["content-type"].startswith("application/scim+json")
    body = res.json()
    assert body["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"] and body["status"] == str(status)
    assert body.get("scimType") == scim_type, body
    return body["detail"]


# --------------------------------------------------------------------------- tokens


def test_a_token_is_shown_once_kept_as_a_hash_and_stops_working_when_revoked(client, org):
    view = client.get("/api/v1/org/scim", headers=_session(org.admin)).json()
    assert view["base_url"] == f"{BASE}/api/v1/scim/v2" and view["problem"] is None
    assert [t["id"] for t in view["tokens"]] == [org.token_id]
    assert org.token not in json.dumps(view) and view["tokens"][0]["hint"] == org.token[-4:]
    assert view["tokens"][0]["last_used_at"] is None
    with SessionLocal() as db:
        row = db.get(ScimTokenDB, org.token_id)
        assert org.token not in (row.token_hash, row.token_hint)

    assert client.get(USERS, headers=org.h).status_code == 200
    assert client.get("/api/v1/org/scim", headers=_session(org.admin)).json()["tokens"][0]["last_used_at"]
    assert client.delete(f"/api/v1/org/scim/tokens/{org.token_id}", headers=_session(org.admin)).status_code == 200
    _refusal(client.get(USERS, headers=org.h), 401)
    assert [a[0] for a in _audit(org.id, "ORG_SCIM_TOKEN_CREATE") + _audit(org.id, "ORG_SCIM_TOKEN_REVOKE")] == ["SUCCESS"] * 2
    assert org.token not in json.dumps(_audit(org.id, "ORG_SCIM_TOKEN_CREATE"))


def test_an_organization_has_at_most_two_tokens(client, org):
    assert client.post("/api/v1/org/scim/tokens", headers=_session(org.admin)).status_code == 201
    third = client.post("/api/v1/org/scim/tokens", headers=_session(org.admin))
    assert third.status_code == 400 and "at most 2" in third.json()["detail"]


def test_only_a_scim_token_opens_the_scim_api_and_it_opens_nothing_else(client, org):
    for header in ({}, {"Authorization": "Bearer zq_scim_wrong"}, {"Authorization": f"Basic {org.token}"},
                   {"Authorization": org.token}, _session(org.admin)):
        _refusal(client.get(USERS, headers=header), 401)
    # Refused before the body is read.
    _refusal(client.post(USERS, content="{", headers={"Content-Type": "application/json"}), 401)
    for path in ("/api/v1/auth/me", "/api/v1/org/members", "/api/v1/clusters", "/api/v1/org/scim"):
        assert client.get(path, headers=org.h).status_code == 401, path


def test_without_a_public_address_the_settings_say_what_is_missing(client, org, monkeypatch):
    monkeypatch.delenv("SAML_SP_BASE_URL")
    monkeypatch.setenv("ENVIRONMENT", "production")
    view = client.get("/api/v1/org/scim", headers=_session(org.admin)).json()
    assert view["base_url"] is None and "SAML_SP_BASE_URL" in view["problem"]
    assert client.get(USERS, headers=org.h).json()["Resources"][0]["meta"]["location"].startswith("/api/v1/scim/v2/Users/")


# --------------------------------------------------------------------------- Okta and Entra ID, as documented


def test_okta_finds_creates_updates_deactivates_and_reactivates_a_user(client, org):
    email = _mail("Ana")
    found = client.get(USERS, headers=org.h, params={"filter": f'userName eq "{email}"', "startIndex": 1, "count": 100})
    assert found.headers["content-type"].startswith("application/scim+json")
    assert found.json() == {"schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"], "totalResults": 0,
                            "startIndex": 1, "itemsPerPage": 0, "Resources": []}

    res = client.post(USERS, headers=org.h, json=_okta_user(email))
    user = res.json()
    assert res.status_code == 201 and res.headers["location"] == f"{BASE}{USERS}/{user['id']}" == user["meta"]["location"]
    assert (user["userName"], user["displayName"], user["active"]) == (email.lower(), "Ana Pop", True)
    assert user["externalId"] == "00ujl29u0le5T6Aj10h7" and "password" not in user
    row = _row(user["id"])
    assert (row.org_id, row.role, row.is_active) == (org.id, "viewer", True)
    assert client.post("/api/v1/auth/login", json={"email": email, "password": "1mz050nq"}).status_code == 401

    put = client.put(f"{USERS}/{user['id']}", headers=org.h, json={**_okta_user(email, displayName="Ana Ionescu"), "id": user["id"]})
    assert put.status_code == 200 and put.json()["displayName"] == "Ana Ionescu"
    off = _patch(client, org, user["id"], {"op": "replace", "value": {"active": False}})
    assert off.status_code == 200 and off.json()["active"] is False
    assert _patch(client, org, user["id"], {"op": "replace", "value": {"active": True}}).json()["active"] is True
    assert client.get(f"{USERS}/{user['id']}", headers=org.h).json()["active"] is True


@pytest.mark.parametrize("off", [
    {"op": "Replace", "path": "active", "value": "False"},  # without the aadOptscim062020 flag
    {"op": "replace", "path": "active", "value": False},
    {"op": "Add", "value": {"active": "false"}},
    {"op": "replace", "path": f"{USER_SCHEMA}:active", "value": False},
])
def test_entra_id_deactivates_a_user(client, org, off):
    user = _create(client, org)
    assert _patch(client, org, user["id"], off).json()["active"] is False
    assert _row(user["id"]).is_active is False


def test_entra_id_updates_attributes_and_deletes_a_user(client, org):
    user, email = _create(client, org), _mail("new")
    res = _patch(client, org, user["id"],
                 {"op": "Replace", "path": "userName", "value": email},
                 {"op": "Add", "path": "displayName", "value": "Ana Maria Pop"},
                 {"op": "Add", "path": "externalId", "value": "aad-1"},
                 {"op": "Add", "path": 'emails[type eq "work"].value', "value": "other@acme.test"},
                 {"op": "Replace", "path": "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User:department", "value": "IT"})
    assert res.status_code == 200, res.text
    assert (res.json()["userName"], res.json()["displayName"], res.json()["externalId"]) == (email, "Ana Maria Pop", "aad-1")
    # The flag's form: one replace of several attributes, with dotted names.
    many = _patch(client, org, user["id"], {"op": "replace", "value": {"name.givenName": "Ana", "name.familyName": "Radu"}})
    assert many.json()["name"] == {"formatted": "Ana Radu"}
    assert "externalId" not in _patch(client, org, user["id"], {"op": "Remove", "path": "externalId"}).json()

    gone = client.delete(f"{USERS}/{user['id']}", headers=org.h)
    assert gone.status_code == 204 and gone.content == b""
    assert "not found" in _refusal(client.get(f"{USERS}/{user['id']}", headers=org.h), 404).lower()
    _refusal(client.delete(f"{USERS}/{user['id']}", headers=org.h), 404)


def test_a_provisioned_user_signs_in_through_single_sign_on_to_the_same_account(client, org):
    user = _create(client, org)

    def sign_in():
        with SessionLocal() as db:
            return sign_in_sso_identity(db, org_id=org.id, issuer="idp", subject="s-1", email=user["userName"], full_name="Ana",
                                        cfg={"auto_provision": False}, protocol="SAML", audit_action="AUTH_SAML_LOGIN",
                                        audit_target="saml").id

    assert sign_in() == user["id"]  # sign-up through single sign-on can stay off
    _patch(client, org, user["id"], {"op": "replace", "value": {"active": False}})
    with pytest.raises(Exception, match="suspended"):
        sign_in()


# --------------------------------------------------------------------------- losing access


def test_deactivating_a_user_ends_their_sessions(client, org):
    member = _member(org.id, "operator")
    refresh = create_refresh_token(_claims(member))
    assert client.get("/api/v1/auth/me", headers=_session(member)).status_code == 200
    assert _patch(client, org, member.id, {"op": "replace", "value": {"active": False}}).status_code == 200
    assert client.get("/api/v1/auth/me", headers=_session(member)).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": refresh}).status_code == 403


@pytest.mark.parametrize("keeps_access", [True, False])
def test_an_open_live_stream_ends_with_the_account(client, org, monkeypatch, keeps_access):
    member = _member(org.id)
    monkeypatch.setattr(telemetry_routes, "STREAM_ACCOUNT_CHECK_SECONDS", 0)

    async def read():
        response = await telemetry_routes.stream_live_telemetry_events(max_events=3, user=member)
        events = [await anext(response.body_iterator)]
        if not keeps_access:
            _patch(client, org, member.id, {"op": "replace", "value": {"active": False}})
        for _ in range(3):
            await telemetry_routes.broadcaster.broadcast({"event": "x", "org_id": org.id})
        events += [e async for e in response.body_iterator]
        return len(events)

    assert asyncio.run(asyncio.wait_for(read(), 20)) == (3 if keeps_access else 1)


@pytest.mark.parametrize("typed", [json.dumps({"command": "help"}), "help\r"])
def test_an_open_console_runs_nothing_more_after_the_account_ends(client, org, typed):
    other_admin = _member(org.id, "admin")
    token = create_stream_token(_claims(other_admin))
    with client.websocket_connect(f"/api/v1/terminal/ws?token={token}") as ws:
        ws.receive_text()
        assert _patch(client, org, other_admin.id, {"op": "replace", "value": {"active": False}}).status_code == 200
        ws.send_text(typed)
        seen = ""
        for _ in range(12):
            message = ws.receive()
            if message["type"] == "websocket.close":
                assert message["code"] == 1008
                break
            seen += message.get("text") or ""
        else:
            pytest.fail("the console stayed open")
    assert "access has ended" in seen


def test_a_live_stream_whose_account_cannot_be_checked_ends_without_an_error(org, monkeypatch):
    def no_database():
        raise OperationalError("select", {}, Exception("down"))

    monkeypatch.setattr(telemetry_routes, "STREAM_ACCOUNT_CHECK_SECONDS", 0)
    monkeypatch.setattr(telemetry_routes, "SessionLocal", no_database)

    async def read():
        response = await telemetry_routes.stream_live_telemetry_events(user=org.admin)
        return [e async for e in response.body_iterator]

    assert len(asyncio.run(asyncio.wait_for(read(), 20))) == 1


@pytest.mark.parametrize("how", ["scim deactivates", "scim deletes", "admin suspends", "admin demotes", "admin removes"])
def test_an_admin_who_loses_access_cannot_come_back_with_an_invite_they_made(client, org, how):
    leaving = _member(org.id, "admin", email=f"Leaving-{uuid.uuid4().hex[:8]}@acme.test")

    def invite(admin):
        made = client.post("/api/v1/org/invites", headers=_session(admin), json={"role": "admin", "expires_hours": 720})
        assert made.status_code == 200, made.text
        return made.json()["invite_token"]

    kept, others = invite(leaving), invite(org.admin)
    member_url = f"/api/v1/org/members/{leaving.id}"
    res = {
        "scim deactivates": lambda: _patch(client, org, leaving.id, {"op": "replace", "value": {"active": False}}),
        "scim deletes": lambda: client.delete(f"{USERS}/{leaving.id}", headers=org.h),
        "admin suspends": lambda: client.patch(member_url, headers=_session(org.admin), json={"is_active": False}),
        "admin demotes": lambda: client.patch(member_url, headers=_session(org.admin), json={"role": "viewer"}),
        "admin removes": lambda: client.delete(member_url, headers=_session(org.admin)),
    }[how]()
    assert res.status_code in (200, 204), res.text

    def sign_up(token):
        body = {"email": _mail("back"), "password": "Harbour-Lantern-42x", "full_name": "Back", "invite_token": token}
        return client.post("/api/v1/auth/register", json=body).status_code

    assert sign_up(kept) == 400 and sign_up(others) == 200
    action = {"scim deactivates": "SCIM_USER_UPDATE", "scim deletes": "SCIM_USER_DELETE", "admin removes": "ORG_MEMBER_REMOVE"}
    assert "open_invites_revoked=1" in _audit(org.id, action.get(how, "ORG_MEMBER_UPDATE"))[-1][3]


def test_a_changed_email_doesnt_hide_who_made_an_invite_or_a_token(client, org):
    leaving = _member(org.id, "admin")
    client.post("/api/v1/org/invites", headers=_session(leaving), json={"role": "admin"})
    client.post("/api/v1/org/scim/tokens", headers=_session(leaving))

    def creators():
        tokens = client.get("/api/v1/org/scim", headers=_session(org.admin)).json()["tokens"]
        return sorted((t["created_by"], t["creator_is_admin"]) for t in tokens)

    renamed = _mail("renamed")
    _patch(client, org, leaving.id, {"op": "replace", "value": {"userName": renamed}})
    assert creators() == sorted([(org.admin.email, True), (renamed, True)])
    with SessionLocal() as db:  # and once more by the single sign-on, which can change it too
        user = db.get(UserDB, leaving.id)
        user.oidc_issuer, user.oidc_sub = "idp", "s-renamed"
        db.commit()
        again = _mail("again")
        sign_in_sso_identity(db, org_id=org.id, issuer="idp", subject="s-renamed", email=again, full_name="", cfg={},
                             protocol="SAML", audit_action="AUTH_SAML_LOGIN", audit_target="saml")
    _patch(client, org, leaving.id, {"op": "replace", "value": {"active": False}})
    assert creators() == sorted([(org.admin.email, True), (again, False)])
    with SessionLocal() as db:
        assert db.query(OrgInviteDB).filter(OrgInviteDB.org_id == org.id).count() == 0


# --------------------------------------------------------------------------- the Organization page's rules


def test_a_token_reaches_only_its_own_organization(client, org, monkeypatch):
    other = _new_org(client, monkeypatch)
    theirs = _create(client, other)
    listed = client.get(USERS, headers=org.h).json()
    assert [u["id"] for u in listed["Resources"]] == [org.admin.id]
    for query in (f'userName eq "{theirs["userName"]}"', f'id eq "{theirs["id"]}"', f'externalId eq "{theirs["externalId"]}"'):
        assert client.get(USERS, headers=org.h, params={"filter": query}).json()["totalResults"] == 0, query
    url = f"{USERS}/{theirs['id']}"
    _refusal(client.get(url, headers=org.h), 404)
    _refusal(client.put(url, headers=org.h, json=_okta_user(_mail(), active=False)), 404)
    _refusal(_patch(client, org, theirs["id"], {"op": "replace", "value": {"active": False}}), 404)
    _refusal(client.delete(url, headers=org.h), 404)
    row = _row(theirs["id"])
    assert row.is_active and row.org_id == other.id
    # An email with an account elsewhere is neither taken over nor taken twice.
    assert "different organization" in _refusal(client.post(USERS, headers=org.h, json=_okta_user(theirs["userName"].upper())), 409, "uniqueness")
    mine = _create(client, org)
    _refusal(_patch(client, org, mine["id"], {"op": "replace", "value": {"userName": theirs["userName"]}}), 409, "uniqueness")
    assert _row(mine["id"]).email == mine["userName"]


def test_the_last_active_admin_stays(client, org):
    detail = _refusal(_patch(client, org, org.admin.id, {"op": "replace", "value": {"active": False}}), 400)
    assert "last active admin" in detail
    _refusal(client.delete(f"{USERS}/{org.admin.id}", headers=org.h), 400)
    assert _row(org.admin.id).is_active is True
    assert [a[0] for a in _audit(org.id, "SCIM_USER_UPDATE") + _audit(org.id, "SCIM_USER_DELETE")] == ["FAILURE", "FAILURE"]
    _member(org.id, "admin")
    assert client.delete(f"{USERS}/{org.admin.id}", headers=org.h).status_code == 204


def test_plan_limits_hold_for_new_and_reactivated_users(client, org):
    _set_plan(org.id, "free")  # 3 users, the admin is one
    first, _ = _create(client, org), _create(client, org)
    refused = _mail("full")
    assert "every place is taken" in _refusal(client.post(USERS, headers=org.h, json=_okta_user(refused)), 402)
    assert ("FAILURE", refused, "SCIM") in [a[:3] for a in _audit(org.id, "SCIM_USER_CREATE")]
    waiting = _create(client, org, active=False)  # takes no place
    _refusal(_patch(client, org, waiting["id"], {"op": "replace", "value": {"active": True, "displayName": "Changed"}}), 402)
    row = _row(waiting["id"])
    assert row.is_active is False and row.full_name == "Ana Pop", "nothing of a refused change is kept"
    _patch(client, org, first["id"], {"op": "replace", "value": {"active": False}})
    assert _patch(client, org, waiting["id"], {"op": "replace", "value": {"active": True}}).status_code == 200


def test_deactivated_accounts_cant_be_piled_up_to_reserve_email_addresses(client, org, monkeypatch):
    monkeypatch.setattr(plans, "ACCOUNTS_PER_PLACE", 2)
    _set_plan(org.id, "free")  # 3 places, so 6 accounts; the admin is one
    made = [_create(client, org, active=False) for _ in range(5)]
    assert "suspended ones included" in _refusal(client.post(USERS, headers=org.h, json=_okta_user(_mail(), active=False)), 402)
    assert client.delete(f"{USERS}/{made[0]['id']}", headers=org.h).status_code == 204
    _create(client, org, active=False)
    _set_plan(org.id, None)
    _create(client, org, active=False)


def test_the_settings_say_when_first_sign_in_also_creates_accounts(client, org):
    def jit():
        return client.get("/api/v1/org/scim", headers=_session(org.admin)).json()["jit_enabled"]

    assert jit() is False
    _set_saml(org.id)
    assert jit() is True
    _set_saml(org.id, auto_provision=False)
    assert jit() is False


def test_single_sign_on_settings_give_the_role_and_the_allowed_domains(client, org):
    _set_saml(org.id, allowed_domains=["acme.test"], default_role="operator")
    view = client.get("/api/v1/org/scim", headers=_session(org.admin)).json()
    assert view["sso_enabled"] is True and view["default_role"] == "operator"
    user = _create(client, org)
    assert _row(user["id"]).role == "operator"
    assert "not permitted" in _refusal(client.post(USERS, headers=org.h, json=_okta_user(_mail(domain="evil.test"))), 400, "invalidValue")
    _refusal(_patch(client, org, user["id"], {"op": "replace", "value": {"userName": _mail(domain="evil.test")}}), 400, "invalidValue")
    # A member from before the rule can still be deactivated.
    old = _member(org.id, email=_mail(domain="old.test"))
    assert _patch(client, org, old.id, {"op": "replace", "value": {"active": False}}).status_code == 200


def test_a_role_in_the_request_changes_nothing(client, org):
    user = _create(client, org, roles=[{"value": "admin"}], role="admin", org_id="org-default", is_active=True)
    _patch(client, org, user["id"], {"op": "replace", "path": "roles", "value": [{"value": "admin"}]},
           {"op": "replace", "value": {"role": "admin", "org_id": "org-default", "id": "x"}})
    row = _row(user["id"])
    assert (row.id, row.role, row.org_id) == (user["id"], "viewer", org.id)


def test_removing_a_user_keeps_the_clusters_they_added(client, org):
    member, cluster_id = _member(org.id, "operator"), f"cluster-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(ClusterDB(id=cluster_id, name="c", org_id=org.id, owner_id=member.id))
        db.commit()
    assert client.delete(f"{USERS}/{member.id}", headers=org.h).status_code == 204
    with SessionLocal() as db:
        assert db.get(ClusterDB, cluster_id).owner_id is None


def test_leaving_active_out_never_lets_a_deactivated_user_back_in(client, org):
    user = _create(client, org, active=False)
    body = _okta_user(user["userName"], displayName="Ana P.")
    for absent in ({k: v for k, v in body.items() if k != "active"}, {**body, "active": None}):
        res = client.put(f"{USERS}/{user['id']}", headers=org.h, json=absent)
        assert res.status_code == 200 and res.json()["active"] is False


def test_changes_are_audited_and_repeats_are_not(client, org):
    user = _create(client, org)
    for _ in range(3):
        assert client.put(f"{USERS}/{user['id']}", headers=org.h, json=_okta_user(user["userName"])).status_code == 200
    assert _audit(org.id, "SCIM_USER_UPDATE") == []
    _patch(client, org, user["id"], {"op": "replace", "value": {"active": False}})
    [(result, target, actor, details)] = _audit(org.id, "SCIM_USER_UPDATE")
    assert (result, target, actor) == ("SUCCESS", user["userName"], "SCIM") and "active:True->False" in details


# --------------------------------------------------------------------------- lists and bad input


def test_lists_are_paged_and_filtered(client, org):
    made = [_create(client, org, externalId=f"ext-{i}") for i in range(4)]
    seen = []
    for start in (1, 3, 5, 7):
        page = client.get(USERS, headers=org.h, params={"startIndex": start, "count": 2}).json()
        assert page["totalResults"] == 5 and page["startIndex"] == start and page["itemsPerPage"] == len(page["Resources"])
        seen += [u["id"] for u in page["Resources"]]
    assert sorted(seen) == sorted([org.admin.id, *(u["id"] for u in made)])
    assert client.get(USERS, headers=org.h, params={"count": 0}).json()["Resources"] == []
    email = made[1]["userName"]
    for query in (f'userName eq "{email.upper()}"', f'USERNAME Eq "{email}"', 'externalId eq "ext-1"', f'id eq "{made[1]["id"]}"',
                  f'emails.value eq "{email}"', f'emails[type eq "work"].value eq "{email}"', f'{USER_SCHEMA}:userName eq "{email}"'):
        found = client.get(USERS, headers=org.h, params={"filter": query}).json()
        assert [u["id"] for u in found["Resources"]] == [made[1]["id"]], query


def test_filters_and_pages_that_make_no_sense_are_refused(client, org):
    for query in ('title eq "x"', "userName eq ana", 'userName co "a"', 'userName eq "a" or id eq "b"', "x" * 2000,
                  'userName eq "\\ud800"', 'userName eq "\\u0000"', 'userName eq "\\q"'):
        res = client.get(USERS, headers=org.h, params={"filter": query})
        assert res.status_code == 400 and res.json()["scimType"] in ("invalidFilter", "invalidValue"), query
    for params in ({"startIndex": "x"}, {"count": "1.5"}, {"count": "9" * 40}):
        _refusal(client.get(USERS, headers=org.h, params=params), 400, "invalidValue")
    assert client.get(USERS, headers=org.h, params={"startIndex": -5, "count": 10**6}).status_code == 200


def test_bad_bodies_are_refused_without_a_server_error(client, org):
    user = _create(client, org)
    url = f"{USERS}/{user['id']}"
    raw = ["", "{", "[]", "null", '"x"', "NaN", '{"a":' * 100_000, '{"userName": "\\ud800@acme.test"}', b"\xff\xfe"]
    values = [None, True, 0, 1e308, "", " ", "x", "a@b", "a\u0000@acme.test", "😀" * 500, "a" * 100_000, [], [None], {}, {"a": 1}]
    bodies = [{"userName": v} for v in values]
    bodies += [{"userName": _mail(), key: v} for key in ("active", "displayName", "externalId", "name") for v in values]
    bodies += [{"Operations": v} for v in values] + [{"Operations": [v]} for v in values]
    bodies += [{"Operations": [{"op": op, "path": p, "value": v}]} for op in ("add", "remove", "drop", 1)
               for p in (None, 5, "", "userName", "active", "name", "emails[") for v in (None, 1, "x", {}, [])]
    bodies.append({"Operations": [{"op": "replace", "value": {"active": True}}] * 101})
    for method, target in (("POST", USERS), ("PUT", url), ("PATCH", url)):
        for body in raw:
            assert client.request(method, target, headers=org.h, content=body).status_code == 400, (method, body[:20])
        for body in bodies:
            res = client.request(method, target, headers=org.h, json=body)
            assert res.status_code < 500 and "Traceback" not in res.text, (method, str(body)[:80], res.text[:200])
    for user_id in ("%00", "a" * 500, "..%2f..", "%F0%9F%98%80"):
        assert client.get(f"{USERS}/{user_id}", headers=org.h).status_code == 404, user_id


def test_a_patch_applies_whole_or_not_at_all(client, org):
    user = _create(client, org)
    _refusal(_patch(client, org, user["id"], {"op": "replace", "path": "displayName", "value": "Changed"},
                    {"op": "replace", "path": "active", "value": "maybe"}), 400, "invalidValue")
    assert _row(user["id"]).full_name == "Ana Pop"


def test_what_the_service_supports_is_described(client, org):
    config = client.get("/api/v1/scim/v2/ServiceProviderConfig", headers=org.h).json()
    assert config["patch"]["supported"] is True and config["bulk"]["supported"] is False
    assert client.get("/api/v1/scim/v2/ResourceTypes", headers=org.h).json()["Resources"][0]["endpoint"] == "/Users"
    assert client.get("/api/v1/scim/v2/Schemas", headers=org.h).json()["Resources"][0]["id"] == USER_SCHEMA


def test_requests_are_limited_per_token_and_not_with_the_rest_of_the_api(client, org, monkeypatch):
    other = _new_org(client, monkeypatch)
    monkeypatch.setitem(main.RATE_LIMITS, "scim", 3)
    monkeypatch.setitem(main.RATE_LIMITS, "api", 0)
    assert [client.get(USERS, headers=org.h).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert client.get(USERS, headers=other.h).status_code == 200, "another organization's provider shares the address, not the limit"
    monkeypatch.setitem(main.RATE_LIMITS, "scim_ip", 0)
    assert client.get(USERS, headers=other.h).status_code == 429


def test_the_last_use_is_written_at_most_once_a_minute(client, org):
    client.get(USERS, headers=org.h)
    with SessionLocal() as db:
        first = db.get(ScimTokenDB, org.token_id).last_used_at
    time.sleep(0.01)
    client.get(USERS, headers=org.h)
    with SessionLocal() as db:
        assert db.get(ScimTokenDB, org.token_id).last_used_at == first
