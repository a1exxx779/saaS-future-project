"""Growth item 4, part A: API keys. An organization's own scripts read a short, documented list of addresses, and nothing else.

The organization is item 3's: two clusters with the same things in them, so a key for one shows whether anything of the other
gets out.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import Request, Response

from app import main
from app.api.public_routes import PREFIX, description, require_api_key
from app.core.time_utils import format_utc_iso, utc_now
from app.db.database import SessionLocal
from app.db.models import ApiKeyDB, AuditLogDB, ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB, UserDB
from app.services import api_keys
from app.services.cluster_overview import SILENT_AGENT_POD
from app.services.public_api import FIX_STATUSES
from tests.db_cleanup import ensure_orgs
from tests.test_growth_item3a_limited_members import API, HIDDEN, SEEN, _member, _real_auth, _rows, org  # noqa: F401  (fixtures)
from tests.test_qa_api_surface import PUBLIC_ROUTES, ROUTES, _call, _fill, _min_role

KEYS = f"{API}/org/api-keys"
OPENAPI = f"{PREFIX}/openapi.json"
OURS = [(m, r) for m, r in ROUTES if r.path.startswith(f"{PREFIX}/") and r.path != OPENAPI]
LISTS = ["clusters", "incidents", "fixes", "costs"]
DOCS = Path(__file__).resolve().parents[2] / "docs" / "PUBLIC_API.md"


@pytest.fixture(autouse=True)
def _nothing_claimed(monkeypatch):
    monkeypatch.setattr("app.core.replay_guard._SEEN", {})


def _make(org, clusters=None, **more):  # noqa: F811
    body = {"name": "Dashboard", "expires_days": 90, "all_clusters": clusters is None, "cluster_ids": clusters or [], **more}
    return _call("POST", KEYS, org.admin.token, json=body)


def _key(org, clusters=None, **more):  # noqa: F811
    res = _make(org, clusters, **more)
    assert res.status_code == 201, res.text
    return res.json()


def _get(key, path, **params):
    return _call("GET", f"{PREFIX}/{path}", key["key"] if isinstance(key, dict) else key, params=params)


def _stored(key_id, **values):
    with SessionLocal() as db:
        if values:
            db.query(ApiKeyDB).filter(ApiKeyDB.id == key_id).update(values)
            db.commit()
        row = db.get(ApiKeyDB, key_id)
        return {c.name: getattr(row, c.name) for c in ApiKeyDB.__table__.columns}


def _change(model, row_id, **values):
    with SessionLocal() as db:
        db.query(model).filter(model.id == row_id).update(values)
        db.commit()


def _audit(org, *actions):  # noqa: F811
    with SessionLocal() as db:
        rows = db.query(AuditLogDB).filter(AuditLogDB.org_id == org.id, AuditLogDB.action.in_(actions)).order_by(AuditLogDB.created_at, AuditLogDB.id)
        return [(r.action, r.actor_id, r.target, r.result, r.ip_address, r.details) for r in rows]


# ------------------------------------------------------------------------------------------- what a key opens, and what not


def test_every_address_only_reads_and_asks_for_a_key(org):  # noqa: F811
    assert len(OURS) >= 7 and {m for m, _ in OURS} == {"GET"}
    key = _key(org)
    for _, route in OURS:
        path = _fill(route.path, org.seen)
        assert _call("GET", path, key["key"]).status_code == 200, path
        for other in (None, org.admin.token, org.viewer.token, "zq_api_", "zq_api_" + "x" * 43, key["key"][:-1], key["key"] + "x", key["id"], key["key"].upper()):
            res = _call("GET", path, other)
            assert res.status_code == 401 and res.headers["www-authenticate"] == "Bearer", (path, other, res.text[:200])
            assert "API key" in res.json()["detail"]


def test_a_key_opens_nothing_else(org):  # noqa: F811
    """Every other route answers as if nothing was sent."""
    key, before = _key(org)["key"], _rows(org.id)
    others = [(m, r) for m, r in ROUTES if not r.path.startswith(f"{PREFIX}/") and (m, r.path) not in PUBLIC_ROUTES]
    assert len(others) > 100
    for method, route in others:
        res = _call(method, _fill(route.path, org.seen), key, json={} if method != "GET" else None)
        assert res.status_code == 401, (method, route.path, res.status_code, res.text[:200])
    assert _rows(org.id) == before


def test_a_key_is_not_read_from_the_address(org):  # noqa: F811
    key = _key(org)["key"]
    for name in ("key", "token", "api_key", "access_token"):
        assert _call("GET", f"{PREFIX}/clusters", None, params={name: key}).status_code == 401


def test_reading_changes_nothing(org):  # noqa: F811
    key = _key(org)
    _get(key, "key")  # the first use is noted beside the key
    before = _rows(org.id)
    for _, route in OURS:
        assert _call("GET", _fill(route.path, org.seen), key["key"]).status_code == 200
    assert _rows(org.id) == before


# ------------------------------------------------------------------------------------------------------- only its clusters


@pytest.mark.parametrize("path", LISTS)
def test_a_list_holds_only_the_keys_clusters(org, path):  # noqa: F811
    idle = {"namespace": "shop", "cpu_request_cores": 8, "cpu_usage_cores": 0.5}
    with SessionLocal() as db:  # so that Costs has something to tell
        for c in db.query(ClusterDB).filter(ClusterDB.org_id == org.id):
            c.raw_telemetry_json = json.dumps({**json.loads(c.raw_telemetry_json), "namespaces": [idle]})
        db.commit()
    everything, one = _key(org), _key(org, [org.seen["cluster_id"]])
    for _ in range(2):  # the second time from whatever is cached
        whole, part = _get(everything, path), _get(one, path)
        assert whole.status_code == part.status_code == 200, whole.text + part.text
        for theirs, its in ((SEEN, True), (HIDDEN, False)):
            assert theirs in whole.text and (theirs in part.text) == its, part.text[:400]
    if path != "costs":
        assert whole.json()["total"] == len(whole.json()["items"]) == 2 and part.json()["total"] == 1


@pytest.mark.parametrize("path, name", [("clusters", "cluster_id"), ("incidents", "incident_id")])
def test_an_id_outside_the_key_is_answered_like_one_that_does_not_exist(org, path, name):  # noqa: F811
    one = _key(org, [org.seen["cluster_id"]])
    real, absent = _get(one, f"{path}/{org.hidden[name]}"), _get(one, f"{path}/qa-missing")
    assert real.status_code == absent.status_code == 404
    assert real.text.replace(org.hidden[name], "qa-missing") == absent.text
    assert _get(one, f"{path}/{org.seen[name]}").status_code == 200
    assert _get(one, "incidents", cluster_id=org.hidden["cluster_id"]).json() == {"total": 0, "items": []}
    assert _get(one, "fixes", cluster_id=org.hidden["cluster_id"]).json() == {"total": 0, "items": []}


def test_a_query_that_forgets_to_ask_finds_only_the_keys_clusters(org):  # noqa: F811
    key = _key(org, [org.seen["cluster_id"]])["key"]
    request = Request({"type": "http", "headers": [(b"authorization", f"Bearer {key}".encode())], "client": ("203.0.113.9", 1)})
    with SessionLocal() as db:
        require_api_key(request, Response(), db)
        assert [c.id for c in db.query(ClusterDB).filter(ClusterDB.org_id == org.id)] == [org.seen["cluster_id"]]


def test_another_organizations_key_sees_nothing_of_this_one(org):  # noqa: F811
    other_id = f"org-4a-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        ensure_orgs(db, other_id)
        db.commit()
    other = type(org)(id=other_id, admin=_member(other_id, "admin"))
    theirs, ours = _key(other), _key(org)
    for path in ("clusters", "incidents", "fixes"):
        assert _get(theirs, path).json() == {"total": 0, "items": []}
    assert _get(theirs, "costs").json()["items"] == []
    assert _get(theirs, f"clusters/{org.seen['cluster_id']}").status_code == 404
    assert _get(theirs, f"incidents/{org.seen['incident_id']}").status_code == 404
    assert _call("GET", KEYS, other.admin.token).json()["api_keys"][0]["id"] == theirs["id"]
    assert len(_call("GET", KEYS, other.admin.token).json()["api_keys"]) == 1
    assert _call("DELETE", f"{KEYS}/{ours['id']}", other.admin.token).status_code == 404
    assert _get(ours, "key").status_code == 200
    assert _make(other, [org.seen["cluster_id"]]).status_code == 400, "nor can it name this one's clusters"


@pytest.mark.parametrize("stored", ["[]", "not json", "{}", "[1]", '"c"'])
def test_what_cannot_be_read_allows_nothing(org, stored):  # noqa: F811
    key = _key(org, [org.seen["cluster_id"]])
    _stored(key["id"], cluster_ids_json=stored)
    assert _get(key, "clusters").json() == {"total": 0, "items": []}
    assert _get(key, "key").json()["all_clusters"] is False
    assert _call("GET", KEYS, org.admin.token).json()["api_keys"][0]["all_clusters"] is False


def test_a_cluster_that_is_removed_leaves_a_key_with_nothing_rather_than_everything(org):  # noqa: F811
    key = _key(org, [org.seen["cluster_id"]])
    assert _call("DELETE", f"{API}/clusters/{org.seen['cluster_id']}", org.admin.token).status_code == 200
    assert _get(key, "clusters").json()["total"] == 0
    assert (_call("GET", KEYS, org.admin.token).json()["api_keys"][0]["cluster_ids"]) == []


# ------------------------------------------------------------------------------------------- making and withdrawing a key


def test_a_key_is_shown_once_and_kept_as_a_hash(org):  # noqa: F811
    key = _key(org, [org.seen["cluster_id"]], name="  Grafana   board ")
    raw = key["key"]
    assert raw.startswith("zq_api_") and len(raw) > 45 and key["hint"] == raw[-4:] and key["name"] == "Grafana board"
    row = _stored(key["id"])
    assert row["key_hash"] == hashlib.sha256(raw.encode()).hexdigest() and raw not in str(row)
    listed = _call("GET", KEYS, org.admin.token)
    assert raw not in listed.text and row["key_hash"] not in listed.text
    shown = listed.json()["api_keys"][0]
    assert {k: v for k, v in key.items() if k != "key"} == shown
    assert (shown["cluster_ids"], shown["all_clusters"], shown["creator_is_admin"], shown["last_used_at"]) == ([org.seen["cluster_id"]], False, True, None)
    assert timedelta(days=89, hours=23) < row["expires_at"] - utc_now() <= timedelta(days=90)
    assert _get(key, "key").json() == {"name": "Grafana board", "ends_at": shown["expires_at"], "all_clusters": False, "cluster_ids": shown["cluster_ids"]}
    assert _call("GET", KEYS, org.admin.token).json()["api_keys"][0]["last_used_at"] is not None
    with SessionLocal() as db:
        assert not [r for r in db.query(AuditLogDB).filter(AuditLogDB.org_id == org.id) if raw in str(vars(r))]


@pytest.mark.parametrize("change, why", [
    ({"name": "  "}, "name"), ({"name": "x" * 81}, "name"), ({"name": "a\u202eb"}, "name"),
    ({"expires_days": 0}, "1 to 365 days"), ({"expires_days": -5}, "1 to 365 days"), ({"expires_days": 366}, "1 to 365 days"),
    ({"all_clusters": False}, "at least one cluster"), ({"all_clusters": False, "cluster_ids": ["nope"]}, "Unknown cluster"),
    ({"all_clusters": True, "cluster_ids": ["nope"]}, "all_clusters as false"),
])
def test_a_key_that_makes_no_sense_is_not_made(org, change, why):  # noqa: F811
    res = _make(org, **change)
    assert res.status_code == 400 and why in res.json()["detail"], res.text
    assert _call("GET", KEYS, org.admin.token).json()["api_keys"] == []


@pytest.mark.parametrize("field", ["name", "expires_days", "all_clusters", "cluster_ids"])
def test_what_is_forgotten_is_refused(org, field):  # noqa: F811
    body = {"name": "x", "expires_days": 1, "all_clusters": True, "cluster_ids": []}
    del body[field]
    assert _call("POST", KEYS, org.admin.token, json=body).status_code == 422
    assert _call("POST", KEYS, org.admin.token, json={**body, field: None}).status_code == 422


def test_only_admins_see_make_and_withdraw_keys(org):  # noqa: F811
    key = _key(org)
    for who in (org.viewer, org.operator, org.everything):
        assert _call("GET", KEYS, who.token).status_code == 403
        assert _call("POST", KEYS, who.token, json={"name": "x", "expires_days": 1, "all_clusters": True, "cluster_ids": []}).status_code == 403
        assert _call("DELETE", f"{KEYS}/{key['id']}", who.token).status_code == 403
    assert _get(key, "key").status_code == 200


def test_there_is_a_most_of_keys(org, monkeypatch):  # noqa: F811
    monkeypatch.setattr(api_keys, "MAX_KEYS_PER_ORG", 2)
    first, _ = _key(org), _key(org)
    res = _make(org)
    assert res.status_code == 400 and "at most 2 API keys" in res.json()["detail"]
    assert _call("DELETE", f"{KEYS}/{first['id']}", org.admin.token).status_code == 200
    assert _make(org).status_code == 201


def test_a_withdrawn_key_is_refused_at_once(org):  # noqa: F811
    key = _key(org)
    assert _get(key, "clusters").status_code == 200
    assert _call("DELETE", f"{KEYS}/{key['id']}", org.admin.token).json() == {"status": "WITHDRAWN", "id": key["id"]}
    assert _get(key, "clusters").status_code == 401
    assert _call("DELETE", f"{KEYS}/{key['id']}", org.admin.token).status_code == 404


def test_a_key_ends_on_its_day_and_says_so(org):  # noqa: F811
    key, end = _key(org), utc_now() - timedelta(seconds=1)
    _stored(key["id"], expires_at=end)
    res = _get(key, "clusters")
    assert res.status_code == 401 and f"ended on {format_utc_iso(end)}" in res.json()["detail"] and SEEN not in res.text
    assert _stored(key["id"])["last_used_at"] is None, "a refused request isn't a use"
    _get(key, "clusters")
    (entry,) = _audit(org, "API_KEY_USE")
    assert entry[3] == "FAILURE" and "ended on" in entry[5]


def test_a_key_outlives_who_made_it_and_the_list_says_that_they_left(org):  # noqa: F811
    key = _key(org)
    _change(UserDB, org.admin.id, is_active=False)
    boss = _member(org.id, "admin")
    assert _get(key, "clusters").status_code == 200
    assert _call("GET", KEYS, boss.token).json()["api_keys"][0]["creator_is_admin"] is False


# ----------------------------------------------------------------------------------------------- the audit log and the limit


def test_the_audit_log_says_who_made_used_and_withdrew_a_key(org, monkeypatch):  # noqa: F811
    address = ["203.0.113.5"]
    monkeypatch.setattr("app.api.public_routes.get_client_ip", lambda request: address[0])
    key = _key(org, [org.seen["cluster_id"]])
    for _ in range(3):
        _get(key, "clusters")
    address[0] = "203.0.113.6"
    _get(key, "incidents")
    _call("DELETE", f"{KEYS}/{key['id']}", org.admin.token)
    made, first, second, gone = _audit(org, "API_KEY_CREATE", "API_KEY_USE", "API_KEY_REVOKE")
    assert made[:4] == ("API_KEY_CREATE", org.admin.id, "Dashboard", "SUCCESS") and org.seen["cluster_id"] in made[5] and "ends=" in made[5]
    assert first[:5] == ("API_KEY_USE", f"api_key:{key['id']}", "Dashboard", "SUCCESS", "203.0.113.5") and second[4] == "203.0.113.6"
    assert gone[0] == "API_KEY_REVOKE" and key["id"] in gone[5]


def test_many_addresses_do_not_flood_the_audit_log(org, monkeypatch):  # noqa: F811
    addresses = iter(range(10**6))
    monkeypatch.setattr("app.api.public_routes.get_client_ip", lambda request: f"2001:db8::{next(addresses):x}")
    monkeypatch.setattr(api_keys, "MAX_AUDITED_ADDRESSES", 3)
    key = _key(org)
    assert {_get(key, "key").status_code for _ in range(8)} == {200}
    assert len(_audit(org, "API_KEY_USE")) == 3


def test_each_key_has_its_own_limit(org, monkeypatch):  # noqa: F811
    monkeypatch.setitem(main.RATE_LIMITS, "public", 3)
    one, two = _key(org), _key(org)
    assert [_get(one, "key").status_code for _ in range(4)] == [200, 200, 200, 429]
    refused = _get(one, "key")
    assert refused.headers["retry-after"] == "60" and _get(two, "key").status_code == 200
    assert _call("GET", KEYS, org.admin.token).status_code == 200, "the website isn't slowed down by a script"
    monkeypatch.setitem(main.RATE_LIMITS, "public_ip", 1)
    assert _get(two, "key").status_code == 429, "and one address can't try keys without end"


def test_the_limits_are_the_documented_ones():
    assert (main.DEFAULT_RATE_LIMITS["public"], main.DEFAULT_RATE_LIMITS["public_ip"]) == (120, 600)
    assert "120 requests a minute" in DOCS.read_text(encoding="utf-8")


# ------------------------------------------------------------------------------------------------------- what it answers


def _cluster(org, key=None):  # noqa: F811
    return _get(key or _key(org), f"clusters/{org.seen['cluster_id']}").json()


def test_a_cluster_and_what_fails_in_it(org):  # noqa: F811
    key = _key(org)
    answer = _get(key, f"clusters/{org.seen['cluster_id']}")
    c = answer.json()
    assert answer.headers["cache-control"] == "no-store"
    assert (c["id"], c["status"], c["demo"], c["nodes"], c["nodes_ready"], c["pods"], c["problem_count"]) == (org.seen["cluster_id"], "warning", False, 1, 1, 1, 1)
    assert c["last_report_at"].endswith("Z") and c["agent_version"] == "1.29.0"
    (problem,) = c["problems"]
    assert (problem["type"], problem["critical"], problem["namespace"], problem["restarts"], problem["reason"]) == ("CrashLoopBackOff", True, f"{SEEN}-ns", 4, "Error")
    listed = next(x for x in _get(key, "clusters").json()["items"] if x["id"] == c["id"])
    assert listed == {k: v for k, v in c.items() if k != "problems"}


def test_a_cluster_without_news_never_looks_healthy(org):  # noqa: F811
    cid, key = org.seen["cluster_id"], _key(org)
    _change(ClusterDB, cid, overall_status="Healthy", problematic_pods_count=0, last_telemetry_pushed_at=utc_now() - timedelta(hours=2))
    c = _cluster(org, key)
    assert (c["status"], c["problem_count"]) == ("offline", 0) and SILENT_AGENT_POD[1] not in json.dumps(c)
    _change(ClusterDB, cid, last_telemetry_pushed_at=utc_now() - timedelta(seconds=60))
    assert _cluster(org, key)["status"] == "warning"
    _change(ClusterDB, cid, last_telemetry_pushed_at=None, raw_telemetry_json=None)
    c = _cluster(org, key)
    assert (c["status"], c["last_report_at"], c["nodes"], c["nodes_ready"], c["pods"], c["problem_count"]) == ("no_report", None, None, None, None, None)
    _change(ClusterDB, cid, last_telemetry_pushed_at=utc_now(), raw_telemetry_json=json.dumps({"issues": []}), overall_status="Strange")
    assert _cluster(org, key)["status"] == "no_report"


def test_a_demo_cluster_is_called_one(org):  # noqa: F811
    made = _call("POST", f"{API}/clusters", org.admin.token, json={"name": "demo", "is_mock": True}).json()
    c = _get(_key(org), f"clusters/{made['cluster_id']}").json()
    assert c["demo"] is True and c["last_report_at"] is None and c["nodes"] > 0


def test_incidents_are_filtered_and_come_in_pages(org):  # noqa: F811
    key = _key(org)
    _change(IncidentDB, org.hidden["incident_id"], status="RESOLVED", resolved_at=utc_now(), severity="WARNING", created_at=utc_now() - timedelta(hours=3))
    both = _get(key, "incidents").json()
    assert both["total"] == 2 and [i["id"] for i in both["items"]] == [org.seen["incident_id"], org.hidden["incident_id"]]
    first, second = both["items"]
    assert (first["status"], first["severity"], first["type"], first["resolved_at"]) == ("open", "critical", "CrashLoopBackOff", None)
    assert (second["status"], second["severity"]) == ("resolved", "warning") and second["resolved_at"].endswith("Z")
    assert _get(key, "incidents", limit=1, offset=1).json() == {"total": 2, "items": [second]}
    for params, found in (
        ({"status": "open"}, first), ({"status": "resolved"}, second), ({"severity": "warning"}, second),
        ({"cluster_id": org.seen["cluster_id"]}, first), ({"namespace": f"{HIDDEN}-ns"}, second),
    ):
        assert _get(key, "incidents", **params).json() == {"total": 1, "items": [found]}, params
    for wrong in ({"status": "ACTIVE"}, {"severity": "x"}, {"limit": 201}, {"limit": 0}, {"offset": -1}, {"since_hours": 0}):
        assert _get(key, "incidents", **wrong).status_code == 422, wrong


@pytest.mark.parametrize("details, cause", [
    ("provider=x, action=restart, root_cause=The password, or the host, is wrong", "The password, or the host, is wrong"),
    ("provider=x, action=restart, root_cause=Out of memory, looked up: the log; the events", "Out of memory"),
    ("provider=x, action=restart, root_cause=None", None), ("something else", None), (None, None),
])
def test_an_incident_has_its_likely_cause_and_its_fixes(org, details, cause):  # noqa: F811
    inc = org.seen["incident_id"]
    with SessionLocal() as db:
        db.query(IncidentEventDB).filter(IncidentEventDB.incident_id == inc, IncidentEventDB.event_type == "DIAGNOSED").delete()
        row = db.get(IncidentDB, inc)
        if details:
            db.add(IncidentEventDB(cluster_id=row.cluster_id, org_id=org.id, incident_id=inc, event_type="DIAGNOSED", details=details, ts=utc_now()))
        db.commit()
    answer = _get(_key(org), f"incidents/{inc}").json()
    assert answer["likely_cause"] == cause
    (fix,) = answer["fixes"]
    assert (fix["id"], fix["action"], fix["status"], fix["undone"]) == (org.seen["action_id"], "Restart", "waiting_for_approval", False)


def test_an_incident_shows_the_same_fixes_as_the_website(org):  # noqa: F811
    with SessionLocal() as db:
        inc = db.get(IncidentDB, org.seen["incident_id"])
        where = dict(cluster_id=inc.cluster_id, org_id=org.id, action_type="restart", status="COMPLETED")
        db.add_all([
            RemediationActionDB(**where, pod_name=inc.pod_name, namespace=inc.namespace, queued_at=utc_now()),
            RemediationActionDB(**where, pod_name=inc.pod_name, namespace="elsewhere", queued_at=utc_now()),
            RemediationActionDB(**where, pod_name=inc.pod_name, namespace=inc.namespace, queued_at=utc_now() - timedelta(days=9)),
        ])
        db.commit()
    ours = _get(_key(org), f"incidents/{org.seen['incident_id']}").json()["fixes"]
    theirs = _call("GET", f"{API}/incidents/{org.seen['incident_id']}", org.admin.token).json()["fixes"]
    assert [f["id"] for f in ours] == [f["action_id"] for f in theirs] and len(ours) == 2


def test_fixes_in_their_own_words(org):  # noqa: F811
    key, act = _key(org), org.seen["action_id"]
    for stored, said in FIX_STATUSES.items():
        _change(RemediationActionDB, act, status=stored)
        found = _get(key, "fixes", status=said, cluster_id=org.seen["cluster_id"]).json()
        assert found["total"] == 1 and found["items"][0]["status"] == said
    _change(RemediationActionDB, act, status="SOMETHING_NEW", runbook_name="Clear the queue", queued_at=utc_now() - timedelta(hours=5))
    fix = next(f for f in _get(key, "fixes").json()["items"] if f["id"] == act)
    assert (fix["status"], fix["action"]) == ("unknown", "Runbook: Clear the queue")
    assert act not in _get(key, "fixes", since_hours=4).text and act in _get(key, "fixes", since_hours=6).text
    assert _get(key, "fixes", limit=1, offset=1).json()["items"] == [fix]
    assert _get(key, "fixes", status="COMPLETED").status_code == 422


def test_every_state_of_a_fix_has_a_word():
    from app.models.public_api import Fix

    said = set(Fix.model_json_schema()["properties"]["status"]["enum"])
    assert said == set(FIX_STATUSES.values())
    source = (Path(__file__).resolve().parents[1] / "app" / "db" / "models.py").read_text(encoding="utf-8")
    listed = next(line for line in source.splitlines() if 'default="PENDING", index=True)' in line).split("#")[1]
    assert {s.strip() for s in listed.split(",")} == set(FIX_STATUSES)


def test_costs_are_an_estimate_and_name_what_is_not_measured(org):  # noqa: F811
    namespaces = [
        {"namespace": "shop", "cpu_request_cores": 8, "cpu_usage_cores": 0.5, "memory_request_mb": 8192, "memory_usage_mb": 100},
        {"namespace": "dark", "cpu_request_cores": 8},
    ]
    pvcs = [{"name": "old-data", "namespace": "shop", "phase": "Available", "capacity_gb": 50}]
    _change(ClusterDB, org.seen["cluster_id"], raw_telemetry_json=json.dumps({"namespaces": namespaces, "pvcs": pvcs}))
    costs = _get(_key(org, [org.seen["cluster_id"]]), "costs").json()
    assert costs["estimate"] is True and costs["namespaces_measured"] == 1
    assert costs["not_measured"] == [{"cluster_name": f"{SEEN} cluster", "namespace": "dark"}]
    by_type = {i["type"]: i for i in costs["items"]}
    assert {t: (i["unit"], i["requested"], i["used"], i["name"]) for t, i in by_type.items()} == {
        "cpu": ("cores", 8, 0.5, None), "memory": ("MiB", 8192, 100, None), "storage": ("GiB", 50, None, "old-data"),
    }
    assert costs["monthly_waste_usd"] == pytest.approx(sum(i["monthly_usd"] for i in costs["items"]))
    assert [i["monthly_usd"] for i in costs["items"]] == sorted((i["monthly_usd"] for i in costs["items"]), reverse=True)


def test_nobodys_name_or_address_is_in_an_answer(org):  # noqa: F811
    """Who approved a fix or owns an incident is people's data: a dashboard doesn't need it."""
    _change(RemediationActionDB, org.seen["action_id"], approved_by="ann@acme.test")
    key = _key(org)
    for _, route in OURS:
        text = _call("GET", _fill(route.path, org.seen), key["key"]).text
        assert "@" not in text and "-owner" not in text, route.path


# ------------------------------------------------------------------------------------------------------------ the promise


CONTRACT = {
    "/key": "ApiKeyInfo", "/clusters": "ClusterPage", "/clusters/{cluster_id}": "ClusterDetail", "/incidents": "IncidentPage",
    "/incidents/{incident_id}": "IncidentDetail", "/fixes": "FixPage", "/costs": "Costs",
}
_CLUSTER = {"id", "name", "provider", "demo", "status", "last_report_at", "nodes", "nodes_ready", "pods", "problem_count", "agent_version"}
_INCIDENT = {"id", "cluster_id", "cluster_name", "type", "severity", "status", "namespace", "name", "message", "opened_at", "resolved_at"}
FIELDS = {
    "ApiKeyInfo": {"name", "ends_at", "all_clusters", "cluster_ids"},
    "Cluster": _CLUSTER,
    "ClusterDetail": _CLUSTER | {"problems"},
    "ClusterPage": {"total", "items"},
    "Problem": {"type", "critical", "namespace", "name", "reason", "message", "restarts"},
    "Incident": _INCIDENT,
    "IncidentDetail": _INCIDENT | {"likely_cause", "fixes"},
    "IncidentPage": {"total", "items"},
    "Fix": {"id", "cluster_id", "action", "namespace", "name", "status", "undone", "reason", "result", "proposed_at", "approved_at", "ended_at"},
    "FixPage": {"total", "items"},
    "Costs": {"estimate", "monthly_waste_usd", "namespaces_measured", "items", "not_measured"},
    "Waste": {"cluster_id", "cluster_name", "namespace", "type", "name", "unit", "requested", "used", "monthly_usd"},
    "NotMeasured": {"cluster_name", "namespace"},
}


def test_what_customers_scripts_rely_on_stays():
    """Adding to the lists above is fine. Renaming or removing something in them breaks customers' scripts: make a version 2."""
    document = description()
    answers = {p: m["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1] for p, m in document["paths"].items()}
    assert answers == CONTRACT and all(set(m) == {"get"} for m in document["paths"].values())
    schemas = {name: s for name, s in document["components"]["schemas"].items() if "ValidationError" not in name}
    assert {name: set(s["properties"]) for name, s in schemas.items()} == FIELDS
    assert all(set(s["required"]) == set(s["properties"]) for s in schemas.values()), "every field is always there, null when unknown"
    assert schemas["Cluster"]["properties"]["status"]["enum"] == ["healthy", "warning", "critical", "offline", "unreachable", "no_report"]


def test_the_description_is_open_and_holds_nobodys_data(org):  # noqa: F811
    res = _call("GET", OPENAPI, None)
    assert res.status_code == 200 and res.json()["servers"] == [{"url": PREFIX}] and res.json()["security"] == [{"apiKey": []}]


def test_the_guide_has_every_address_field_and_word():
    guide = DOCS.read_text(encoding="utf-8")
    for path in CONTRACT:
        assert f"GET {PREFIX}{path}" in guide, path
    for name, fields in FIELDS.items():
        assert not [f for f in fields if f"`{f}`" not in guide], name
    for prop in (p for s in description()["components"]["schemas"].values() for p in s["properties"].values()):
        assert not [v for v in prop.get("enum", ()) if f"`{v}`" not in guide]
    for path in description()["paths"].values():
        assert not [p["name"] for p in path["get"].get("parameters", []) if f"`{p['name']}`" not in guide and f"{{{p['name']}}}" not in guide]


def test_the_export_has_the_keys_without_their_hash(org):  # noqa: F811
    key = _key(org)
    exported = _call("GET", f"{API}/org/export", org.admin.token)
    assert exported.json()["api_keys"][0]["name"] == "Dashboard"
    assert key["key"] not in exported.text and _stored(key["id"])["key_hash"] not in exported.text


def test_these_routes_ask_for_an_admin():
    assert {_min_role(r) for _, r in ROUTES if r.path.startswith(KEYS)} == {"admin"}
