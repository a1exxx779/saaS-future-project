"""Groups and roles from the identity provider (v5 item 22): SCIM groups, and the role an admin gives each one. The
requests are the ones Okta and Microsoft Entra ID document."""

import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.db.database import SessionLocal
from app.db.models import OrgInviteDB, ScimGroupDB, ScimGroupMemberDB, UserDB, utc_now
from app.main import app
from app.services import group_roles, scim_groups
from tests.test_v4_item22d_scim import PATCH_SCHEMA, USERS, _audit, _create, _mail, _member, _new_org, _refusal, _row, _session, _set_saml

GROUPS = "/api/v1/scim/v2/Groups"
PAGE = "/api/v1/org/groups"
MEMBERS = "/api/v1/org/members"
GROUP_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"


@pytest.fixture
def client():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.update(prev)


@pytest.fixture
def org(client, monkeypatch):
    return _new_org(client, monkeypatch)


def _group(client, org, name="Platform", members=(), **kw):
    res = client.post(GROUPS, headers=org.h, json={
        "schemas": [GROUP_SCHEMA, "http://schemas.microsoft.com/2006/11/ResourceManagement/ADSCIM/2.0/Group"],
        "externalId": "8aa1a0c0", "displayName": name, "meta": {"resourceType": "Group"},
        **({"members": [{"value": m} for m in members]} if members else {}), **kw,
    })
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _patch(client, org, group_id, *operations):
    return client.patch(f"{GROUPS}/{group_id}", headers=org.h, json={"schemas": [PATCH_SCHEMA], "Operations": list(operations)})


def _add(client, org, group_id, *users):
    res = _patch(client, org, group_id, {"op": "Add", "path": "members", "value": [{"$ref": None, "value": u} for u in users]})
    assert res.status_code == 204, res.text


def _remove(client, org, group_id, *users):
    return _patch(client, org, group_id, {"op": "Remove", "path": "members", "value": [{"$ref": None, "value": u} for u in users]})


def _in(group_id):
    with SessionLocal() as db:
        return group_roles.member_ids(db, group_id)


def _give(client, org, group_id, role, **kw):
    return client.put(f"{PAGE}/{group_id}/role", headers=_session(org.admin), json={"role": role, **kw})


def _given(client, org, group_id, role):
    res = _give(client, org, group_id, role)
    assert res.status_code == 200, res.text
    return res.json()


def _role(user_id):
    row = _row(user_id)
    return row.role, row.role_from_group


def _listed(client, org, user_id):
    return next(m for m in client.get(MEMBERS, headers=_session(org.admin)).json()["members"] if m["id"] == user_id)


# --------------------------------------------------------------------------- the SCIM API


def test_entra_creates_finds_renames_and_deletes_a_group(client, org):
    res = client.post(GROUPS, headers=org.h, json={"schemas": [GROUP_SCHEMA], "externalId": "8aa1a0c0", "displayName": "Platform admins"})
    body = res.json()
    assert res.status_code == 201 and body["members"] == [] and body["externalId"] == "8aa1a0c0"
    assert res.headers["location"] == body["meta"]["location"] == f"https://zelqora.test{GROUPS}/{body['id']}"
    assert body["meta"]["resourceType"] == "Group"

    found = client.get(GROUPS, headers=org.h, params={"excludedAttributes": "members", "filter": 'displayName eq "PLATFORM admins"'}).json()
    assert found["totalResults"] == 1 and found["Resources"][0]["id"] == body["id"] and "members" not in found["Resources"][0]
    nobody = client.get(GROUPS, headers=org.h, params={"filter": 'displayName eq "Nobody"'}).json()
    assert (nobody["totalResults"], nobody["Resources"]) == (0, [])

    renamed = _patch(client, org, body["id"], {"op": "Replace", "path": "displayName", "value": "Operators"})
    assert (renamed.status_code, renamed.content) == (204, b"")
    assert client.get(f"{GROUPS}/{body['id']}", headers=org.h).json()["displayName"] == "Operators"

    gone = client.delete(f"{GROUPS}/{body['id']}", headers=org.h)
    assert (gone.status_code, gone.content) == (204, b"")
    assert _refusal(client.get(f"{GROUPS}/{body['id']}", headers=org.h), 404) == "Group not found."
    assert [r[0] for a in ("CREATE", "UPDATE", "DELETE") for r in _audit(org.id, f"SCIM_GROUP_{a}")] == ["SUCCESS"] * 3


def test_members_join_and_leave_the_way_entra_and_okta_say_it(client, org):
    ana, ion, eva = (_create(client, org)["id"] for _ in range(3))
    group = _group(client, org)
    _add(client, org, group, ana, ion)
    assert _in(group) == {ana, ion}
    assert _remove(client, org, group, ana).status_code == 204  # Entra ID: the members in the value
    assert _in(group) == {ion}
    okta = _patch(client, org, group, {"op": "remove", "path": f'members[value eq "{ion}"]'},
                  {"op": "add", "path": "members", "value": [{"value": eva, "display": "eva@acme.test"}]})
    assert okta.status_code == 204 and _in(group) == {eva}
    _patch(client, org, group, {"op": "replace", "path": "members", "value": [{"value": ana}, {"value": ion}]})
    assert _in(group) == {ana, ion}
    _patch(client, org, group, {"op": "replace", "value": {"id": group, "displayName": "Renamed"}})  # Okta's rename
    assert _in(group) == {ana, ion}
    _patch(client, org, group, {"op": "add", "value": {"members": [{"value": eva}]}})
    assert _in(group) == {ana, ion, eva}
    _patch(client, org, group, {"op": "remove", "path": "members", "value": []})  # nobody named: nobody leaves
    assert _in(group) == {ana, ion, eva}
    _patch(client, org, group, {"op": "remove", "path": "members"})
    assert _in(group) == set()
    # Said again, neither is an error, nor another entry in the audit log.
    entries = len(_audit(org.id, "SCIM_GROUP_UPDATE"))
    _add(client, org, group, ana)
    _add(client, org, group, ana)
    assert _remove(client, org, group, ion).status_code == 204
    assert len(_audit(org.id, "SCIM_GROUP_UPDATE")) == entries + 1


def test_put_keeps_what_it_leaves_out(client, org):
    ana = _create(client, org)["id"]
    group = _group(client, org, members=[ana])
    res = client.put(f"{GROUPS}/{group}", headers=org.h, json={"schemas": [GROUP_SCHEMA], "displayName": "Renamed"})
    assert res.status_code == 200 and [m["value"] for m in res.json()["members"]] == [ana] and res.json()["externalId"] == "8aa1a0c0"
    res = client.put(f"{GROUPS}/{group}", headers=org.h, json={"displayName": "Renamed", "members": []})
    assert res.status_code == 200 and res.json()["members"] == [] and _in(group) == set()


def test_groups_are_listed_in_pages_and_looked_up_by_member(client, org):
    ana, ion = _create(client, org)["id"], _create(client, org)["id"]
    ids = [_group(client, org, f"Group {n}", members=[ana] if n == 1 else [ana, ion]) for n in range(3)]
    page = client.get(GROUPS, headers=org.h, params={"startIndex": 2, "count": 1}).json()
    assert (page["totalResults"], page["itemsPerPage"], page["Resources"][0]["id"]) == (3, 1, ids[1])
    assert [m["value"] for m in page["Resources"][0]["members"]] == [ana]
    one = client.get(GROUPS, headers=org.h, params={"filter": f'id eq "{ids[1]}" and members eq "{ion}"'}).json()
    both = client.get(GROUPS, headers=org.h, params={"filter": f'members.value eq "{ion}"', "attributes": "id,displayName"}).json()
    assert one["totalResults"] == 0 and both["totalResults"] == 2 and "members" not in both["Resources"][0]
    user = client.get(f"{USERS}/{ion}", headers=org.h).json()
    assert [(g["value"], g["display"]) for g in user["groups"]] == [(ids[0], "Group 0"), (ids[2], "Group 2")]
    kinds = client.get("/api/v1/scim/v2/ResourceTypes", headers=org.h).json()["Resources"]
    assert [k["id"] for k in kinds] == ["User", "Group"]
    assert GROUP_SCHEMA in [s["id"] for s in client.get("/api/v1/scim/v2/Schemas", headers=org.h).json()["Resources"]]


@pytest.mark.parametrize("operation, status, scim_type", [
    ({"op": "remove", "path": "displayName"}, 400, "mutability"),
    ({"op": "remove"}, 400, "noTarget"),
    ({"op": "replace", "path": "displayName", "value": " "}, 400, "invalidValue"),
    ({"op": "replace", "path": "displayName", "value": None}, 400, "invalidValue"),
    ({"op": "replace", "path": "displayName", "value": "x" * 257}, 400, "invalidValue"),
    ({"op": "add", "path": "members", "value": ["usr-1"]}, 400, "invalidValue"),
    ({"op": "add", "path": "members", "value": [{"display": "ana"}]}, 400, "invalidValue"),
    ({"op": "add", "path": "members", "value": [{"value": "nobody"}]}, 400, "invalidValue"),
    ({"op": "add", "path": 'members[value eq "x"]', "value": "y"}, 400, "invalidPath"),
    ({"op": "remove", "path": 'members[display eq "x"]'}, 400, "invalidPath"),
    ({"op": "remove", "path": 'members[value eq "\\q"]'}, 400, "invalidPath"),
    ({"op": "add", "value": "x"}, 400, "invalidValue"),
    ({"op": "move", "path": "members"}, 400, "invalidSyntax"),
])
def test_a_change_that_cannot_be_read_changes_nothing(client, org, operation, status, scim_type):
    ana = _create(client, org)["id"]
    group = _group(client, org, members=[ana])
    _refusal(_patch(client, org, group, {"op": "Replace", "path": "displayName", "value": "Other"}, operation), status, scim_type)
    after = client.get(f"{GROUPS}/{group}", headers=org.h).json()
    assert (after["displayName"], [m["value"] for m in after["members"]]) == ("Platform", [ana])


def test_names_are_unique_and_numbers_limited(client, org, monkeypatch):
    first, second = _group(client, org, "Platform"), _group(client, org, "Other")
    body = {"schemas": [GROUP_SCHEMA], "displayName": "PLATFORM"}
    assert "already has a group" in _refusal(client.post(GROUPS, headers=org.h, json=body), 409, "uniqueness")
    _refusal(_patch(client, org, second, {"op": "replace", "path": "displayName", "value": "platform"}), 409, "uniqueness")
    assert _patch(client, org, first, {"op": "replace", "path": "displayName", "value": "PLATFORM"}).status_code == 204  # its own
    assert sorted(r[:2] for r in _audit(org.id, "SCIM_GROUP_CREATE")) == [("FAILURE", "PLATFORM"), ("SUCCESS", "Other"), ("SUCCESS", "Platform")]
    _refusal(client.post(GROUPS, headers=org.h, json={"schemas": [GROUP_SCHEMA]}), 400, "invalidValue")
    for text in ("displayName sw \"P\"", "name eq \"P\"", "displayName eq P", 'id eq "a" or id eq "b"'):
        _refusal(client.get(GROUPS, headers=org.h, params={"filter": text}), 400, "invalidFilter")
    monkeypatch.setattr(scim_groups, "MAX_MEMBERS_PER_REQUEST", 1)
    _refusal(_patch(client, org, first, {"op": "add", "path": "members", "value": [{"value": "a"}, {"value": "b"}]}), 413, "tooMany")
    monkeypatch.setattr(scim_groups, "MAX_GROUPS_PER_ORG", 2)
    _refusal(client.post(GROUPS, headers=org.h, json={"displayName": "Third"}), 400, "tooMany")


def test_a_user_removed_meanwhile_is_a_conflict_not_a_server_error(client, org, monkeypatch):
    group = _group(client, org)
    ana = _create(client, org)["id"]

    def removed_once_checked(ids):
        if ids:
            yield sorted(ids)  # looked up here, and there
            with SessionLocal() as other:
                other.query(UserDB).filter(UserDB.id == ana).delete()
                other.commit()

    monkeypatch.setattr(scim_groups, "in_parts", removed_once_checked)
    _refusal(_patch(client, org, group, {"op": "add", "path": "members", "value": [{"value": ana}]}), 409, "uniqueness")
    assert _in(group) == set()


# --------------------------------------------------------------------------- tenants and sessions


def test_a_token_reaches_only_its_own_organization(client, org, monkeypatch):
    other = _new_org(client, monkeypatch)
    theirs, their_user = _group(client, other, "Theirs"), _create(client, other)["id"]
    mine = _group(client, org, "Mine")
    assert _refusal(client.get(f"{GROUPS}/{theirs}", headers=org.h), 404) == "Group not found."
    _refusal(_patch(client, org, theirs, {"op": "replace", "path": "displayName", "value": "Mine now"}), 404)
    _refusal(client.put(f"{GROUPS}/{theirs}", headers=org.h, json={"displayName": "Mine now"}), 404)
    _refusal(client.delete(f"{GROUPS}/{theirs}", headers=org.h), 404)
    assert [g["id"] for g in client.get(GROUPS, headers=org.h).json()["Resources"]] == [mine]
    # Somebody else's user gets the same answer as nobody at all.
    said = [_refusal(_patch(client, org, mine, {"op": "add", "path": "members", "value": [{"value": u}]}), 400, "invalidValue") for u in (their_user, "usr-none")]
    assert said[0] == said[1]
    _group(client, org, "Theirs")  # the same name in another organization is free

    assert client.put(f"{PAGE}/{theirs}/role", headers=_session(org.admin), json={"role": "admin"}).status_code == 404
    assert client.delete(f"{PAGE}/{theirs}", headers=_session(org.admin)).status_code == 404
    assert {g["name"] for g in client.get(PAGE, headers=_session(org.admin)).json()["groups"]} == {"Mine", "Theirs"}


def test_only_admins_give_roles_and_only_scim_tokens_send_groups(client, org):
    group = _group(client, org)
    for role in ("viewer", "operator"):
        session = _session(_member(org.id, role))
        assert client.get(PAGE, headers=session).status_code == 403
        assert client.put(f"{PAGE}/{group}/role", headers=session, json={"role": "admin"}).status_code == 403
        assert client.delete(f"{PAGE}/{group}", headers=session).status_code == 403
    assert client.get(PAGE, headers=org.h).status_code == 401
    for method, url in (("GET", GROUPS), ("POST", GROUPS), ("GET", f"{GROUPS}/{group}"), ("PUT", f"{GROUPS}/{group}"),
                        ("PATCH", f"{GROUPS}/{group}"), ("DELETE", f"{GROUPS}/{group}")):
        _refusal(client.request(method, url, headers=_session(org.admin), json={}), 401)


# --------------------------------------------------------------------------- roles


def test_a_group_gives_its_members_the_role_an_admin_chose(client, org):
    ana, ion = _create(client, org)["id"], _create(client, org)["id"]
    group = _group(client, org, "Platform", members=[ana])
    assert _role(ana) == ("viewer", False)  # a group without a role decides nothing

    answer = _given(client, org, group, "operator")
    assert (answer["changed"], answer["changes"][0]["from"], answer["changes"][0]["to"]) == (1, "viewer", "operator")
    assert _role(ana) == ("operator", True)
    _add(client, org, group, ion)
    assert _role(ion) == ("operator", True)
    shown = _listed(client, org, ion)
    assert (shown["role"], shown["role_from_group"], shown["role_groups"]) == ("operator", True, ["Platform"])
    assert _listed(client, org, org.admin.id)["role_from_group"] is False

    assert _remove(client, org, group, ion).status_code == 204
    assert _role(ion) == ("viewer", False) and _role(ana) == ("operator", True)
    assert client.delete(f"{GROUPS}/{group}", headers=org.h).status_code == 204
    assert _role(ana) == ("viewer", False)

    changes = _audit(org.id, "GROUP_ROLE_CHANGE")
    assert [d.split("role:")[1].split(",")[0] for _, _, _, d in changes].count("operator->viewer") == 2
    assert {actor for _, _, actor, _ in changes} == {org.admin.email, "SCIM"} and all("group=Platform" in d for *_, d in changes)
    assert "role:none->operator" in _audit(org.id, "ORG_GROUP_ROLE_SET")[0][3]


def test_the_highest_role_of_several_groups_counts(client, org):
    ana = _create(client, org)["id"]
    viewers, operators, admins = (_group(client, org, n, members=[ana]) for n in ("Viewers", "Operators", "Admins"))
    _given(client, org, admins, "admin")
    _given(client, org, viewers, "viewer")
    _given(client, org, operators, "operator")
    assert _role(ana) == ("admin", True)
    assert _listed(client, org, ana)["role_groups"] == ["Admins"]  # the others don't decide it
    _remove(client, org, admins, ana)
    assert _role(ana) == ("operator", True)
    _given(client, org, operators, None)
    assert _role(ana) == ("viewer", True)  # another group still decides


def test_nobody_outside_the_groups_changes(client, org):
    by_hand = _member(org.id, "operator")
    ana = _create(client, org)["id"]
    group = _group(client, org, members=[ana, by_hand.id])
    _remove(client, org, group, by_hand.id)
    _given(client, org, group, "admin")
    _remove(client, org, group, ana)
    assert _role(by_hand.id) == ("operator", False) and _role(org.admin.id) == ("admin", False)


@pytest.mark.parametrize("default, in_group, after", [("operator", "admin", "operator"), ("admin", "viewer", "viewer"), ("viewer", "admin", "viewer")])
def test_leaving_a_group_never_raises_a_role(client, org, default, in_group, after):
    _set_saml(org.id, default_role=default)
    ana = _create(client, org)["id"]
    group = _group(client, org, members=[ana])
    _given(client, org, group, in_group)
    _remove(client, org, group, ana)
    assert _role(ana) == (after, False)


def test_a_lowered_role_holds_for_the_session_that_is_open(client, org):
    ana = _create(client, org)
    group = _group(client, org, members=[ana["id"]])
    _given(client, org, group, "admin")
    session = _session(SimpleNamespace(id=ana["id"], email=ana["userName"], org_id=org.id, role="admin"))
    assert client.get(MEMBERS, headers=session).status_code == 200
    with SessionLocal() as db:
        db.add(OrgInviteDB(org_id=org.id, role="admin", token_hash=uuid.uuid4().hex, created_by=ana["userName"], expires_at=utc_now() + timedelta(days=1)))
        db.commit()
    _remove(client, org, group, ana["id"])
    assert client.get(MEMBERS, headers=session).status_code == 403
    with SessionLocal() as db:  # nor can they come back with an invite they kept
        assert db.query(OrgInviteDB).filter(OrgInviteDB.org_id == org.id).count() == 0
    assert any("open_invites_revoked=1" in d for *_, d in _audit(org.id, "GROUP_ROLE_CHANGE"))


def test_a_role_from_a_group_is_not_changed_by_hand(client, org):
    ana = _create(client, org)["id"]
    group = _group(client, org, members=[ana])
    _given(client, org, group, "operator")
    admin = _session(org.admin)
    refused = client.patch(f"{MEMBERS}/{ana}", headers=admin, json={"role": "admin"})
    assert refused.status_code == 409 and "group in your identity provider" in refused.json()["detail"]
    assert _role(ana) == ("operator", True)
    # The same role again and suspending are fine.
    suspended = client.patch(f"{MEMBERS}/{ana}", headers=admin, json={"role": "operator", "is_active": False})
    assert suspended.status_code == 200 and suspended.json()["role_groups"] == ["Platform"]
    # Without a role on the group, everybody keeps theirs and it is changed by hand again.
    answer = _given(client, org, group, None)
    assert (answer["changed"], answer["released"]) == (0, 1) and _role(ana) == ("operator", False)
    assert client.patch(f"{MEMBERS}/{ana}", headers=admin, json={"role": "viewer"}).json()["role"] == "viewer"


# --------------------------------------------------------------------------- the last admin


def _only_admin_from_a_group(client, org):
    ana = _create(client, org)["id"]
    group = _group(client, org, "Admins", members=[ana])
    _given(client, org, group, "admin")
    with SessionLocal() as db:
        db.get(UserDB, org.admin.id).role = "viewer"
        db.commit()
    return ana, group


@pytest.mark.parametrize("ask", [
    lambda c, o, g, u: _remove(c, o, g, u),
    lambda c, o, g, u: c.put(f"{GROUPS}/{g}", headers=o.h, json={"displayName": "Admins", "members": []}),
    lambda c, o, g, u: c.delete(f"{GROUPS}/{g}", headers=o.h),
])
def test_the_identity_provider_cannot_take_the_last_admin_away(client, org, ask):
    ana, group = _only_admin_from_a_group(client, org)
    assert "without an active admin" in _refusal(ask(client, org, group, ana), 400)
    assert _role(ana) == ("admin", True) and _in(group) == {ana}
    assert [r for r in _audit(org.id, "SCIM_GROUP_UPDATE") + _audit(org.id, "SCIM_GROUP_DELETE") if r[0] == "FAILURE"]


def test_the_last_admin_can_be_replaced_in_one_request(client, org):
    ana, group = _only_admin_from_a_group(client, org)
    ion = _create(client, org)["id"]
    res = _patch(client, org, group, {"op": "replace", "path": "members", "value": [{"value": ion}]})
    assert res.status_code == 204 and _role(ana) == ("viewer", False) and _role(ion) == ("admin", True)


def test_a_suspended_admin_does_not_count_as_one_left(client, org):
    ana, group = _only_admin_from_a_group(client, org)
    suspended = _member(org.id, "viewer", is_active=False)
    _refusal(_patch(client, org, group, {"op": "replace", "path": "members", "value": [{"value": suspended.id}]}), 400)
    assert _role(ana) == ("admin", True) and _role(suspended.id) == ("viewer", False)


def test_an_admin_cannot_lower_the_last_admin_through_a_group_and_is_not_locked_in(client, org):
    group = _group(client, org, "Everybody", members=[org.admin.id])
    for preview in (True, False):
        refused = _give(client, org, group, "viewer", preview=preview)
        assert refused.status_code == 400 and "without an active admin" in refused.json()["detail"]
    assert _role(org.admin.id) == ("admin", False)
    _given(client, org, group, "admin")
    assert _role(org.admin.id) == ("admin", True)
    _given(client, org, group, None)  # the way out: still an admin, by hand again
    assert _role(org.admin.id) == ("admin", False)


def test_groups_never_decide_who_runs_the_server(client, org, monkeypatch):
    operator = _member(org.id, "viewer", email=_mail("runs"))
    monkeypatch.setenv("OPERATOR_EMAILS", operator.email)
    group = _group(client, org, members=[operator.id])
    assert _given(client, org, group, "admin")["changed"] == 0
    assert _role(operator.id) == ("viewer", False)
    _remove(client, org, group, operator.id)
    _add(client, org, group, operator.id)
    assert _role(operator.id) == ("viewer", False)


def test_an_address_added_to_the_operators_later_is_changed_by_hand_again(client, org, monkeypatch):
    ana = _create(client, org)
    group = _group(client, org, members=[ana["id"]])
    _given(client, org, group, "operator")
    monkeypatch.setenv("OPERATOR_EMAILS", ana["userName"])
    assert _listed(client, org, ana["id"])["role_from_group"] is False
    assert client.patch(f"{MEMBERS}/{ana['id']}", headers=_session(org.admin), json={"role": "admin"}).status_code == 200
    assert _role(ana["id"]) == ("admin", False)
    # Neither then nor once the address is off the list does leaving the group take away what was given by hand.
    monkeypatch.delenv("OPERATOR_EMAILS")
    _remove(client, org, group, ana["id"])
    assert _role(ana["id"]) == ("admin", False)


# --------------------------------------------------------------------------- the Organization page


def test_a_preview_says_what_would_change_and_changes_nothing(client, org, monkeypatch):
    monkeypatch.setattr(group_roles, "CHANGES_SHOWN", 2)
    users = [_create(client, org) for _ in range(3)]
    group = _group(client, org, members=[u["id"] for u in users])
    entries = len(_audit(org.id, "GROUP_ROLE_CHANGE"))
    answer = _give(client, org, group, "operator", preview=True).json()
    assert (answer["changed"], len(answer["changes"])) == (3, 2)
    assert {c["email"] for c in answer["changes"]} <= {u["userName"] for u in users}
    assert [_role(u["id"]) for u in users] == [("viewer", False)] * 3
    assert client.get(PAGE, headers=_session(org.admin)).json()["groups"][0]["role"] is None
    assert len(_audit(org.id, "GROUP_ROLE_CHANGE")) == entries and _audit(org.id, "ORG_GROUP_ROLE_SET") == []


def test_a_preview_names_whoever_asks_first(client, org, monkeypatch):
    monkeypatch.setattr(group_roles, "CHANGES_SHOWN", 1)
    _member(org.id, "admin")
    others = [_member(org.id, "operator") for _ in range(4)]
    group = _group(client, org, members=[org.admin.id, *(o.id for o in others)])
    answer = _give(client, org, group, "viewer", preview=True).json()
    assert answer["changed"] == 5 and [c["user_id"] for c in answer["changes"]] == [org.admin.id]


def test_the_page_lists_groups_and_refuses_what_is_not_a_role(client, org):
    _set_saml(org.id, default_role="operator")
    assert client.get(PAGE, headers=_session(org.admin)).json() == {"default_role": "operator", "groups": []}
    ana = _create(client, org)["id"]
    group = _group(client, org, "beta", members=[ana])
    _group(client, org, "Alpha")
    listed = client.get(PAGE, headers=_session(org.admin)).json()["groups"]
    assert [(g["name"], g["members"], g["role"]) for g in listed] == [("Alpha", 0, None), ("beta", 1, None)]
    for body in ({"role": "owner"}, {}, {"role": ""}):
        assert client.put(f"{PAGE}/{group}/role", headers=_session(org.admin), json=body).status_code == 422
    assert _give(client, org, "group-none", "viewer").status_code == 404


def test_a_group_left_behind_is_removed_once_it_gives_no_role(client, org):
    ana = _create(client, org)["id"]
    group = _group(client, org, members=[ana])
    _given(client, org, group, "operator")
    assert client.delete(f"{PAGE}/{group}", headers=_session(org.admin)).status_code == 409
    _given(client, org, group, None)
    assert client.delete(f"{PAGE}/{group}", headers=_session(org.admin)).status_code == 200
    assert client.get(PAGE, headers=_session(org.admin)).json()["groups"] == [] and _role(ana) == ("operator", False)
    assert _audit(org.id, "ORG_GROUP_REMOVE")[0][:2] == ("SUCCESS", "Platform")


def test_removing_a_user_takes_them_out_of_their_groups(client, org):
    ana, ion = _create(client, org)["id"], _create(client, org)["id"]
    group = _group(client, org, members=[ana, ion])
    assert client.delete(f"{USERS}/{ana}", headers=org.h).status_code == 204
    assert client.delete(f"{MEMBERS}/{ion}", headers=_session(org.admin)).status_code == 200
    assert _in(group) == set()


# --------------------------------------------------------------------------- the database


def test_the_migration_adds_and_removes_groups_and_keeps_roles(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(cfg, "037_git_repositories")
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO organizations (id, name, created_at) VALUES ('org-m', 'M', '2026-12-30')"))
        conn.execute(sa.text("INSERT INTO users (id, email, hashed_password, org_id, role, is_active) VALUES ('u1', 'm@x.io', 'x', 'org-m', 'admin', 1)"))
    command.upgrade(cfg, "038_scim_groups")
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT role, role_from_group FROM users WHERE id = 'u1'")).one() == ("admin", 0)
        insp = sa.inspect(conn)
        for model in (ScimGroupDB, ScimGroupMemberDB):
            later = {"cluster_ids_json"} if model is ScimGroupDB else set()  # migration 041
            assert {c["name"] for c in insp.get_columns(model.__tablename__)} == {c.name for c in model.__table__.columns} - later
    command.downgrade(cfg, "037_git_repositories")
    with engine.begin() as conn:
        assert not sa.inspect(conn).has_table("scim_groups") and "role_from_group" not in {c["name"] for c in sa.inspect(conn).get_columns("users")}
        assert conn.execute(sa.text("SELECT role FROM users WHERE id = 'u1'")).scalar() == "admin"
    engine.dispose()
