"""Growth item 3, part B: teams give their members a role and its clusters, made here or from the identity provider's groups.

The organization is part A's: two clusters with the same things in them. Whoever is an operator in one team and a viewer in
another must be able to change the first team's cluster only, whichever route they ask. The routes come from part A's REVIEWED, which
a new route can't miss.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, inspect, text

from app.core.cluster_access import act_as_operator, allowed_clusters, limit_session, only_operates
from app.core.rbac import ONLY_A_VIEWER
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, ScimGroupDB, TeamDB, TeamMemberDB, UserDB
from app.services import teams as teams_service
from tests.db_cleanup import ensure_orgs
from tests.test_growth_item3a_limited_members import (  # noqa: F401  (fixtures)
    API,
    HIDDEN,
    REVIEWED,
    SEEN,
    WHOLE,
    _ask,
    _fill_cluster,
    _member,
    _of,
    _real_auth,
    _rows,
    org,
)
from tests.test_qa_api_surface import ROUTES, _call, _min_role

TEAMS, GROUPS, SCIM = f"{API}/org/teams", f"{API}/org/groups", f"{API}/scim/v2/Groups"
OPERATOR_ROUTES = {f"{m} {r.path.removeprefix(API)}" for m, r in ROUTES if _min_role(r) == "operator"}


def _team(org, _name, _role, clusters, *members, team_id=None, **more):  # noqa: F811
    body = {
        "name": _name, "role": _role, "all_clusters": clusters is None, "cluster_ids": clusters or [], "member_ids": [m.id for m in members], **more,
    }
    return _call("PUT" if team_id else "POST", f"{TEAMS}/{team_id}" if team_id else TEAMS, org.admin.token, json=body)


def _made(org, name, role, clusters, *members, **more):  # noqa: F811
    res = _team(org, name, role, clusters, *members, **more)
    assert res.status_code == 200, res.text
    return res.json()


def _hand(org, who, **body):  # noqa: F811
    return _call("PATCH", f"{API}/org/members/{who.id}", org.admin.token, json=body)


def _shown(org, who):  # noqa: F811
    return next(m for m in _call("GET", f"{API}/org/members", org.admin.token).json()["members"] if m["id"] == who.id)


def _stands(who):
    """(role, clusters they see, clusters they may change), as the server decides it for a request. None: all."""
    with SessionLocal() as db:
        user = db.get(UserDB, who.id)
        changes = allowed_clusters(user, "operator") if user.role != "viewer" else frozenset()
        return user.role, allowed_clusters(user), changes


def _audit(org, *actions):  # noqa: F811
    with SessionLocal() as db:
        rows = db.query(AuditLogDB).filter(AuditLogDB.org_id == org.id, AuditLogDB.action.in_(actions)).order_by(AuditLogDB.created_at, AuditLogDB.id)
        return [(r.action, r.target, r.details) for r in rows]


@pytest.fixture
def mixed(org):  # noqa: F811
    """An operator of one cluster who only looks at the other."""
    who = org.mixed = _member(org.id, "viewer")
    _made(org, "Everybody", "viewer", None, who)
    _made(org, "Payments", "operator", [org.seen["cluster_id"]], who)
    return org


# ------------------------------------------------------------------------------- a role counts for its own team's clusters


@pytest.mark.parametrize("key", sorted(k for k in _of("id") + _of("body") if k in OPERATOR_ROUTES))
def test_whoever_only_looks_at_a_cluster_changes_nothing_in_it(mixed, key):
    check, who = REVIEWED[key], mixed.mixed
    body = check.body if check.kind == "id" else None
    before = _rows(mixed.id)
    nothing = {**dict.fromkeys(mixed.hidden, "qa-missing"), "runbook_id": mixed.hidden["runbook_id"]}
    real, absent = (
        _ask(key, who, ids, body if check.kind == "id" else check.body(ids), getattr(check, "params", None)) for ids in (mixed.hidden, nothing)
    )
    assert real.status_code == absent.status_code == 404, (real.text[:200], absent.text[:200])
    assert ONLY_A_VIEWER in real.json()["detail"] and ONLY_A_VIEWER in absent.json()["detail"]
    assert _rows(mixed.id) == before, "nothing was changed"
    own = _ask(key, who, mixed.seen, body if check.kind == "id" else check.body(mixed.seen), getattr(check, "params", None))
    assert own.status_code != 404 and own.status_code < 500 and own.status_code != 403, own.text[:300]


def test_there_are_such_routes():
    assert len([k for k in _of("id") + _of("body") if k in OPERATOR_ROUTES]) >= 14


@pytest.mark.parametrize("key", [k for k in _of("id") + _of("list") if k not in OPERATOR_ROUTES and not k.startswith("GET /gitops/drift")])
def test_they_still_see_what_their_other_team_shows_them(mixed, key):
    check = REVIEWED[key]
    res = _ask(key, mixed.mixed, mixed.hidden, getattr(check, "body", None), check.params)
    assert res.status_code == 200, res.text[:300]
    if check.kind == "list" and check.shows:
        assert HIDDEN in res.text


@pytest.mark.parametrize("key", _of(WHOLE))
def test_an_operator_of_some_clusters_connects_no_other(mixed, key):
    res = _ask(key, mixed.mixed, {}, {"name": "new", "is_mock": True})
    assert res.status_code == 403, res.text[:200]


def test_refreshing_the_prices_keeps_every_cluster_they_see_in_the_report(mixed, monkeypatch):
    def names(answer):
        return sorted({leak["cluster_name"] for leak in answer.json()["leaks"]}), answer.json()["total_monthly_waste_usd"]

    idle = {"namespace": "shop", "cpu_request_cores": 8, "cpu_usage_cores": 0.5}
    with SessionLocal() as db:
        for c in db.query(ClusterDB).filter(ClusterDB.org_id == mixed.id):
            c.raw_telemetry_json = json.dumps({**json.loads(c.raw_telemetry_json), "namespaces": [idle]})
        db.commit()
    refreshed = names(_ask("POST /cost-radar/pricing/refresh", mixed.mixed))
    assert len(refreshed[0]) == 2 and refreshed == names(_ask("GET /cost-radar", mixed.mixed))


@pytest.mark.parametrize("path, body", [
    ("/integrations/alertmanager/webhook", lambda ids: {"cluster_id": ids["cluster_id"], "alerts": [{"status": "firing", "labels": {"alertname": "X", "pod": "p"}}]}),
    ("/integrations/slack/actions", lambda ids: {"action_id": ids["action_id"], "decision": "approve", "slack_user": "x"}),
])
def test_the_addresses_for_other_tools_are_no_way_around_it(mixed, path, body):
    before = _rows(mixed.id)
    assert _call("POST", API + path, mixed.mixed.token, json=body(mixed.hidden)).status_code == 404
    assert _rows(mixed.id) == before
    assert _call("POST", API + path, mixed.mixed.token, json=body(mixed.seen)).status_code == 200


def test_a_query_that_forgets_to_ask_finds_only_what_they_may_change(mixed):
    with SessionLocal() as db:
        user = db.get(UserDB, mixed.mixed.id)
        limit_session(db, user)
        assert db.query(ClusterDB).filter(ClusterDB.org_id == mixed.id).count() == 2
        assert act_as_operator(db, user) is True
        assert [c.id for c in db.query(ClusterDB).filter(ClusterDB.org_id == mixed.id)] == [mixed.seen["cluster_id"]]
        assert act_as_operator(db, db.get(UserDB, mixed.everything.id)) is False


def test_their_page_is_told_where_they_may_change_something(mixed):
    me = _ask("GET /auth/me", mixed.mixed).json()
    assert (me["role"], me["limited_to_clusters"], me["operator_clusters"]) == ("operator", False, [mixed.seen["cluster_id"]])
    for who in (mixed.operator, mixed.viewer, mixed.everything, mixed.admin):
        assert _ask("GET /auth/me", who).json()["operator_clusters"] is None
    shown = _shown(mixed, mixed.mixed)
    assert (shown["all_clusters"], shown["operator_cluster_ids"], shown["clusters_from_group"]) == (True, [mixed.seen["cluster_id"]], True)
    assert (shown["role"], shown["role_from_group"], shown["role_groups"]) == ("operator", True, ["Payments"])


@pytest.mark.parametrize("by_hand, teams, sees, changes", [
    (None, None, None, None),
    (["a"], None, {"a"}, {"a"}),
    (None, [["operator", ["a"]]], {"a"}, {"a"}),
    (None, [["operator", ["a"]], ["viewer", ["b"]]], {"a", "b"}, {"a"}),
    (None, [["operator", ["a"]], ["viewer", None]], None, {"a"}),
    (None, [["operator", None], ["viewer", ["b"]]], None, None),
    (["c"], [["operator", None], ["viewer", ["b"]]], {"b", "c"}, {"c"}),  # a team for all clusters: those an admin lets them see
    (["c"], [["operator", ["a"]]], {"a"}, {"a"}),
    (["c"], [], set(), set()),  # left every team
    (None, "not json", set(), set()),  # what can't be read allows nothing
    (None, [["operator"]], set(), set()),
    (None, [["operator", 7]], set(), set()),
    (None, {"operator": None}, set(), set()),
    (None, [["admin", ["a"]]], {"a"}, set()),
])
def test_what_is_stored_decides(by_hand, teams, sees, changes):
    stored = teams if teams is None or isinstance(teams, str) else json.dumps(teams)
    user = UserDB(role="operator", cluster_ids_json=None if by_hand is None else json.dumps(by_hand), team_access_json=stored)
    assert (allowed_clusters(user), allowed_clusters(user, "operator")) == tuple(None if s is None else frozenset(s) for s in (sees, changes))
    assert only_operates(user) == (None if changes is None or changes == sees else sorted(changes))
    user.role = "admin"
    assert allowed_clusters(user) is None and allowed_clusters(user, "operator") is None and only_operates(user) is None


# --------------------------------------------------------------------------------------------------- joining and leaving


def test_a_team_gives_its_role_and_clusters_at_once_and_takes_them_away(org):  # noqa: F811
    who, cid = org.everything, org.seen["cluster_id"]
    made = _made(org, "  Payments   team ", "viewer", [cid], who)
    assert made["changed"] == 1 and made["changes"] == [{
        "user_id": who.id, "email": who.user.email, "from": "operator", "to": "viewer",
        "clusters_from": {"all_clusters": True, "cluster_ids": [], "operator_cluster_ids": None},
        "clusters_to": {"all_clusters": False, "cluster_ids": [cid], "operator_cluster_ids": None},
    }]
    assert _stands(who) == ("viewer", {cid}, frozenset())
    assert [c["cluster_id"] for c in _ask("GET /clusters", who).json()] == [cid], "in the session they have"
    listed = _call("GET", TEAMS, org.admin.token).json()["teams"]
    assert [(t["name"], t["role"], t["all_clusters"], t["cluster_ids"], t["member_ids"]) for t in listed] == [("Payments team", "viewer", False, [cid], [who.id])]

    both = [cid, org.hidden["cluster_id"]]
    changed = _made(org, "Payments", "operator", both, who, team_id=made["id"])
    assert changed["changed"] == 1 and _stands(who) == ("operator", set(both), set(both))
    assert _made(org, "Payments", "operator", both, who, team_id=made["id"])["changed"] == 0

    left = _made(org, "Payments", "operator", both, team_id=made["id"])
    assert left["changes"][0]["clusters_to"]["cluster_ids"] == [] and left["changes"][0]["clusters_to"]["all_clusters"] is False
    assert _stands(who) == ("viewer", frozenset(), frozenset()), "not every cluster, as somebody without a limit has"
    assert _ask("GET /clusters", who).json() == []
    _made(org, "Everybody", "viewer", None, who)
    assert _stands(who) == ("viewer", None, frozenset()), "and the next team counts as if nothing had been"

    details = {(a, t): d for a, t, d in _audit(org, "TEAM_CREATE", "TEAM_UPDATE")}
    assert f"members:+1-0, role:none->viewer, clusters:none->{cid}" in details[("TEAM_CREATE", "Payments team")]
    people = [d for _, t, d in _audit(org, "GROUP_ROLE_CHANGE") if t == who.user.email]
    assert len(people) == 4 and f"role:operator->viewer, group=Payments team, clusters:all->{cid}" in people[0] and people[2].endswith("->none")


def test_deleting_a_team_is_everybody_leaving_it(org):  # noqa: F811
    a, b = _member(org.id, "viewer"), _member(org.id, "operator")
    cid = org.seen["cluster_id"]
    first = _made(org, "First", "operator", [cid], a, b)["id"]
    _made(org, "Second", "viewer", [org.hidden["cluster_id"]], b)
    asked = _call("DELETE", f"{TEAMS}/{first}", org.admin.token, params={"preview": "true"}).json()
    assert asked["changed"] == 2 and _stands(a)[0] == "operator", "only asked"
    done = _call("DELETE", f"{TEAMS}/{first}", org.admin.token)
    assert done.status_code == 200 and done.json() == asked
    assert _stands(a) == ("viewer", frozenset(), frozenset()) and _stands(b) == ("viewer", {org.hidden["cluster_id"]}, frozenset())
    assert _call("DELETE", f"{TEAMS}/{first}", org.admin.token).status_code == 404
    with SessionLocal() as db:
        assert db.query(TeamMemberDB).filter(TeamMemberDB.team_id == first).count() == 0


def test_asking_first_changes_nothing(org):  # noqa: F811
    _member(org.id, "admin")  # somebody else stays one
    before, logged = _rows(org.id), _audit(org, "TEAM_CREATE", "GROUP_ROLE_CHANGE")
    asked = _made(org, "Payments", "operator", [org.seen["cluster_id"]], org.everything, org.admin, org.operator, preview=True)
    assert asked["id"] is None and asked["changed"] == 2, "the operator has that role and cluster already"
    assert [c["user_id"] for c in asked["changes"]] == [org.admin.id, org.everything.id], "their own change first"
    assert _rows(org.id) == before and _audit(org, "TEAM_CREATE", "GROUP_ROLE_CHANGE") == logged


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 2, 0)])
def test_several_teams_add_up_whichever_comes_first(org, order):  # noqa: F811
    who, seen, hidden = _member(org.id, "viewer"), org.seen["cluster_id"], org.hidden["cluster_id"]
    teams = [("Ops", "operator", [seen]), ("Look", "viewer", [hidden]), ("Same", "viewer", [seen])]
    ids = {teams[i][0]: _made(org, *teams[i], who)["id"] for i in order}
    assert _stands(who) == ("operator", {seen, hidden}, {seen})
    _made(org, "Ops", "operator", [seen], team_id=ids["Ops"])
    assert _stands(who) == ("viewer", {seen, hidden}, frozenset()), "the role goes with its team"


def test_a_limit_set_by_hand_holds_in_a_team_for_all_clusters(org):  # noqa: F811
    who, seen, hidden = org.viewer, org.seen["cluster_id"], org.hidden["cluster_id"]
    team = _made(org, "Everybody", "operator", None, who)["id"]
    assert _stands(who) == ("operator", {seen}, {seen})
    assert _hand(org, who, all_clusters=False, cluster_ids=[hidden]).status_code == 200, "and can still be changed"
    assert _stands(who) == ("operator", {hidden}, {hidden})
    _made(org, "Everybody", "operator", None, team_id=team)
    assert _stands(who) == ("viewer", {hidden}, frozenset())


def test_what_a_team_gives_is_not_changed_by_hand(org):  # noqa: F811
    who, cid = org.everything, org.seen["cluster_id"]
    team = _made(org, "Payments", "operator", [cid], who)["id"]
    before = _rows(org.id)
    for body, why in ((dict(role="admin"), "a team or a group"), (dict(all_clusters=True), "come from their teams"), (dict(all_clusters=False, cluster_ids=[cid]), "come from their teams")):
        res = _hand(org, who, **body)
        assert res.status_code == 409 and why in res.json()["detail"]
    assert _rows(org.id) == before
    assert _hand(org, who, is_active=False).status_code == 200 and _hand(org, who, is_active=True).status_code == 200
    assert _stands(who) == ("operator", {cid}, {cid}), "suspending somebody changes neither"

    _call("DELETE", f"{TEAMS}/{team}", org.admin.token)
    assert _hand(org, who, role="operator").status_code == 200
    assert _stands(who) == ("operator", frozenset(), frozenset()), "a role by hand brings no clusters back"
    assert _hand(org, who, all_clusters=True).status_code == 200 and _stands(who) == ("operator", None, None)


def test_an_admin_team_sees_everything_and_the_last_admin_stays(org):  # noqa: F811
    who = org.viewer
    team = _made(org, "Leads", "admin", None, who, org.admin)["id"]
    _made(org, "Payments", "viewer", [org.seen["cluster_id"]], who)
    assert _stands(who) == ("admin", None, None)
    assert _team(org, "Leads", "admin", [org.seen["cluster_id"]], who, team_id=team).status_code == 400
    refused = _team(org, "Leads", "viewer", None, who, org.admin, team_id=team)
    assert refused.status_code == 400 and "without an active admin" in refused.json()["detail"] and "under People" in refused.json()["detail"]
    assert _call("DELETE", f"{TEAMS}/{team}", org.admin.token).status_code == 400
    assert _stands(org.admin)[0] == "admin" and _stands(who)[0] == "admin"
    _made(org, "Leads", "admin", None, org.admin, team_id=team)
    assert _stands(who) == ("viewer", {org.seen["cluster_id"]}, frozenset())


def test_teams_never_decide_who_runs_the_server(org, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OPERATOR_EMAILS", org.viewer.user.email)
    assert _made(org, "Leads", "admin", None, org.viewer)["changed"] == 0
    assert _stands(org.viewer)[0] == "viewer"


def test_removing_a_member_or_a_cluster_leaves_a_working_team(org):  # noqa: F811
    who, cid = _member(org.id, "viewer"), org.seen["cluster_id"]
    _made(org, "Payments", "viewer", [cid], who, org.everything)
    assert _call("DELETE", f"{API}/org/members/{who.id}", org.admin.token).status_code == 200
    assert _call("DELETE", f"{API}/clusters/{cid}", org.admin.token).status_code == 200
    (team,) = _call("GET", TEAMS, org.admin.token).json()["teams"]
    assert (team["all_clusters"], team["cluster_ids"], team["member_ids"]) == (False, [], [org.everything.id])
    assert _ask("GET /clusters", org.everything).json() == [], "no cluster left isn't every cluster"


# --------------------------------------------------------------------------------------------------------- what is refused


@pytest.mark.parametrize("change, status, why", [
    (dict(name=" \n "), 400, "Give the team a name"),
    (dict(name="x" * 81), 400, "at most 80"),
    (dict(name="a\u202eb"), 400, "Give the team a name"),
    (dict(name="PAYMENTS"), 409, "already a team"),
    (dict(role="owner"), 422, ""),
    (dict(all_clusters=False), 400, "Choose at least one cluster"),
    (dict(all_clusters=False, cluster_ids=["nowhere"]), 400, "Unknown cluster(s): nowhere"),
    (dict(all_clusters=True, cluster_ids=["c"]), 400, "Send all_clusters as false"),
    (dict(member_ids=["nobody"]), 400, "isn't in your organization"),
])
def test_a_team_that_makes_no_sense_changes_nothing(org, change, status, why):  # noqa: F811
    _made(org, "Payments", "viewer", None)
    before = _rows(org.id)
    for preview in (True, False):
        res = _team(org, "Other", "viewer", None, **{**change, "preview": preview})
        assert res.status_code == status and why in str(res.json()["detail"]), res.text
    assert _rows(org.id) == before


@pytest.mark.parametrize("field", ["name", "role", "all_clusters", "cluster_ids", "member_ids"])
def test_a_forgotten_part_is_refused_rather_than_emptied(org, field):  # noqa: F811
    body = {"name": "A", "role": "viewer", "all_clusters": True, "cluster_ids": [], "member_ids": []}
    body.pop(field)
    assert _call("POST", TEAMS, org.admin.token, json=body).status_code == 422


def test_there_is_a_most_of_teams(org, monkeypatch):  # noqa: F811
    monkeypatch.setattr(teams_service, "MAX_TEAMS_PER_ORG", 1)
    team = _made(org, "One", "viewer", None)["id"]
    assert _team(org, "Two", "viewer", None).status_code == 400
    _made(org, "One renamed", "viewer", None, team_id=team)


def test_an_organization_reaches_only_its_own_teams_people_and_clusters(org):  # noqa: F811
    other_id = f"org-3b-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        ensure_orgs(db, other_id)
        cid = _fill_cluster(db, other_id, HIDDEN)["cluster_id"]
    other = SimpleNamespace(id=other_id, admin=_member(other_id, "admin"), member=_member(other_id, "viewer"))
    theirs = _made(other, "Theirs", "viewer", [cid], other.member)["id"]
    before = _rows(other_id)
    assert _team(org, "Mine", "viewer", None, team_id=theirs).status_code == 404
    assert _call("DELETE", f"{TEAMS}/{theirs}", org.admin.token).status_code == 404
    said = [_team(org, "Mine", "viewer", None, SimpleNamespace(id=i)).json() for i in (other.member.id, "nobody")]
    assert said[0] == said[1], "nothing tells that the account exists"
    assert _team(org, "Mine", "viewer", [cid]).status_code == 400
    assert _call("GET", TEAMS, org.admin.token).json() == {"teams": []} and _rows(other_id) == before
    _made(org, "Theirs", "viewer", None)  # the same name in another organization is free


def test_only_admins_see_and_change_teams(org):  # noqa: F811
    team = _made(org, "Payments", "viewer", None)["id"]
    body = {"name": "A", "role": "admin", "all_clusters": True, "cluster_ids": [], "member_ids": [org.everything.id]}
    for who in (org.viewer, org.everything):
        for method, url in (("GET", TEAMS), ("POST", TEAMS), ("PUT", f"{TEAMS}/{team}"), ("DELETE", f"{TEAMS}/{team}")):
            assert _call(method, url, who.token, **({} if method in ("GET", "DELETE") else {"json": body})).status_code == 403


# --------------------------------------------------------------------------------------------- the identity provider's groups


@pytest.fixture
def idp(org):  # noqa: F811
    """A SCIM token, and two users it put in a group."""
    token = _call("POST", f"{API}/org/scim/tokens", org.admin.token).json()["token"]
    ana, ion = _member(org.id, "viewer"), _member(org.id, "viewer")

    def scim(method, path="", **body):
        return _call(method, SCIM + path, token, **({"json": body} if body else {}))

    def members(op, *who):
        res = scim("PATCH", f"/{org.group}", schemas=["urn:ietf:params:scim:api:messages:2.0:PatchOp"], Operations=[{"op": op, "path": "members", "value": [{"value": w.id} for w in who]}])
        assert res.status_code == 204, res.text

    org.group = scim("POST", displayName="Platform", members=[{"value": ana.id}]).json()["id"]
    org.ana, org.ion, org.scim, org.members = ana, ion, scim, members
    return org


def _give(org, role, **body):  # noqa: F811
    return _call("PUT", f"{GROUPS}/{org.group}/role", org.admin.token, json={"role": role, **body})


def test_a_group_of_the_identity_provider_gives_clusters_too(idp):
    cid, other = idp.seen["cluster_id"], idp.hidden["cluster_id"]
    asked = _give(idp, "operator", all_clusters=False, cluster_ids=[cid], preview=True).json()
    assert asked["changed"] == 1 and asked["changes"][0]["clusters_to"]["cluster_ids"] == [cid] and _stands(idp.ana) == ("viewer", None, frozenset())
    assert _give(idp, "operator", all_clusters=False, cluster_ids=[cid]).status_code == 200
    assert _stands(idp.ana) == ("operator", {cid}, {cid})
    idp.members("Add", idp.ion)
    assert _stands(idp.ion) == ("operator", {cid}, {cid})
    (group,) = _call("GET", GROUPS, idp.admin.token).json()["groups"]
    assert (group["role"], group["all_clusters"], group["cluster_ids"]) == ("operator", False, [cid])

    assert _give(idp, "viewer").status_code == 200, "as an older page asks: the clusters stay"
    assert _stands(idp.ion) == ("viewer", {cid}, frozenset())
    assert _give(idp, "viewer", all_clusters=False, cluster_ids=[other]).json()["changed"] == 2
    assert _stands(idp.ana) == ("viewer", {other}, frozenset())
    idp.members("Remove", idp.ion)
    assert _stands(idp.ion) == ("viewer", frozenset(), frozenset()), "leaving opens nothing"
    details = [d for _, _, d in _audit(idp, "ORG_GROUP_ROLE_SET")]
    assert f"role:viewer->viewer, clusters:{cid}->{other}" in details[-1] and "clusters" not in details[1]


def test_taking_the_role_off_a_group_keeps_what_its_members_have(idp):
    cid = idp.seen["cluster_id"]
    _give(idp, "operator", all_clusters=False, cluster_ids=[cid])
    _made(idp, "Look", "viewer", None, idp.ion)
    idp.members("Add", idp.ion)
    assert _stands(idp.ion) == ("operator", None, {cid})
    done = _give(idp, None).json()
    assert (done["changed"], done["released"]) == (1, 1), "the other one's team still decides"
    assert _stands(idp.ion) == ("viewer", None, frozenset()) and _stands(idp.ana) == ("operator", {cid}, {cid})
    shown = _shown(idp, idp.ana)
    assert shown["role_from_group"] is False and shown["clusters_from_group"] is False and shown["cluster_ids"] == [cid]
    assert _hand(idp, idp.ana, role="viewer").status_code == 200 and _stands(idp.ana) == ("viewer", {cid}, frozenset())
    with SessionLocal() as db:
        assert db.get(ScimGroupDB, idp.group).cluster_ids_json is None


def test_a_role_kept_from_two_teams_stays_as_narrow_as_it_was(idp):
    """Operator of one cluster, viewer of all: by hand there is no such thing, so it stays until an admin chooses."""
    cid = idp.seen["cluster_id"]
    _give(idp, "operator", all_clusters=False, cluster_ids=[cid])
    second = idp.scim("POST", displayName="Everybody", members=[{"value": idp.ana.id}]).json()["id"]
    assert _call("PUT", f"{GROUPS}/{second}/role", idp.admin.token, json={"role": "viewer"}).status_code == 200
    _give(idp, None)
    assert _stands(idp.ana) == ("viewer", None, frozenset())
    _give(idp, "operator", all_clusters=False, cluster_ids=[cid])
    with SessionLocal() as db:  # both roles taken off in one go
        db.query(ScimGroupDB).filter(ScimGroupDB.id == second).update({"role": None})
        db.commit()
    _give(idp, None)
    assert _stands(idp.ana) == ("operator", None, {cid})
    assert _hand(idp, idp.ana, all_clusters=True).status_code == 200 and _stands(idp.ana) == ("operator", None, None)


@pytest.mark.parametrize("body, why", [
    (dict(role=None, cluster_ids=["SEEN"]), "Clusters need a role"),
    (dict(role="admin", all_clusters=False, cluster_ids=["SEEN"]), "An admin always sees every cluster"),
    (dict(role="viewer", all_clusters=False), "Choose at least one cluster"),
    (dict(role="viewer", cluster_ids=["SEEN"], all_clusters=True), "Send all_clusters as false"),
])
def test_a_groups_choice_that_makes_no_sense_changes_nothing(idp, body, why):
    body = {**body, "cluster_ids": [idp.seen["cluster_id"] for _ in body.get("cluster_ids", [])]}
    before = _rows(idp.id)
    res = _give(idp, **body)
    assert res.status_code == 400 and why in res.json()["detail"] and _rows(idp.id) == before


def test_an_admin_role_takes_the_clusters_off_a_group(idp):
    _give(idp, "viewer", all_clusters=False, cluster_ids=[idp.seen["cluster_id"]])
    assert _give(idp, "admin").status_code == 200 and _stands(idp.ana) == ("admin", None, None)
    (group,) = _call("GET", GROUPS, idp.admin.token).json()["groups"]
    assert group["all_clusters"] is True
    with SessionLocal() as db:
        assert db.get(ScimGroupDB, idp.group).cluster_ids_json is None


def test_the_identity_provider_neither_sees_nor_changes_the_teams_made_here(idp):
    team = _made(idp, "Payments", "operator", [idp.seen["cluster_id"]], idp.ion)["id"]
    before = _rows(idp.id)
    assert [g["id"] for g in idp.scim("GET").json()["Resources"]] == [idp.group]
    assert idp.scim("GET", f"/{team}").status_code == 404 and idp.scim("DELETE", f"/{team}").status_code == 404
    assert idp.scim("PUT", f"/{team}", displayName="Mine").status_code == 404
    users = _call("GET", f"{API}/scim/v2/Users/{idp.ion.id}", idp.admin.token)
    assert users.status_code == 401  # a session isn't a SCIM token
    after = _rows(idp.id)
    assert after["teams"] == before["teams"] and after["team_members"] == before["team_members"] and after["users"] == before["users"]
    assert idp.scim("POST", displayName="Payments").status_code == 201, "the same name on both sides is fine"


def test_the_organizations_export_has_its_teams(org):  # noqa: F811
    cid = org.seen["cluster_id"]
    _made(org, "Payments", "operator", [cid], org.everything)
    data = json.loads(_call("GET", f"{API}/org/export", org.admin.token).text)
    (team,) = data["teams"]
    assert (team["name"], team["role"], json.loads(team["cluster_ids_json"])) == ("Payments", "operator", [cid])
    member = next(m for m in data["members"] if m["id"] == org.everything.id)
    assert json.loads(member["team_access_json"]) == [["operator", [cid]]]


# ------------------------------------------------------------------------------------------------------------ the migration


def test_going_back_to_the_version_before_gives_nobody_more(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    url = f"sqlite:///{(tmp_path / 'm041.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(cfg, "041_teams")
    engine = create_engine(url)
    try:
        with engine.begin() as db:
            for model in (TeamDB, TeamMemberDB):
                assert {c["name"] for c in inspect(db).get_columns(model.__tablename__)} == {c.name for c in model.__table__.columns}
            db.execute(text("INSERT INTO organizations (id, name, created_at) VALUES ('org-m', 'M', '2027-01-01')"))
            for name, role, access, given in (
                ("by-hand", "operator", None, False), ("in-group", "operator", None, True), ("in-team", "operator", None, True),
                ("narrow", "operator", '[["operator", ["c"]]]', True), ("left", "viewer", "[]", False), ("admin", "admin", None, True),
            ):
                db.execute(text("INSERT INTO users (id, email, hashed_password, org_id, role, is_active, session_version, team_access_json, role_from_group) "
                                "VALUES (:n, :n || '@m.test', 'x', 'org-m', :r, true, 0, :a, :g)"), {"n": name, "r": role, "a": access, "g": given})
            db.execute(text("INSERT INTO scim_groups (id, org_id, name, name_key, role, created_at, updated_at) VALUES ('g', 'org-m', 'G', 'g', 'operator', '2027-01-01', '2027-01-01')"))
            db.execute(text("INSERT INTO scim_group_members (group_id, user_id, org_id) VALUES ('g', 'in-group', 'org-m')"))
        command.downgrade(cfg, "040_member_clusters")
        with engine.connect() as db:
            assert {i for (i,) in db.execute(text("SELECT id FROM users WHERE is_active"))} == {"by-hand", "in-group", "in-team", "admin"}
            assert {i for (i,) in db.execute(text("SELECT id FROM users WHERE role_from_group"))} == {"in-group"}
            assert not inspect(db).has_table("teams") and not inspect(db).has_table("team_members")
            assert "team_access_json" not in {c["name"] for c in inspect(db).get_columns("users")}
            assert "cluster_ids_json" not in {c["name"] for c in inspect(db).get_columns("scim_groups")}
        command.upgrade(cfg, "041_teams")
    finally:
        engine.dispose()
