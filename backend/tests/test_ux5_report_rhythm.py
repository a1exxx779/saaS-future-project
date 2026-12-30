"""UX item 5: how often a cluster usually reports is measured from its reports, never guessed or taken from the agent."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app.api.telemetry_routes as tr
from app.core.cache import response_cache
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.main import app
from app.services.report_rhythm import KEPT_GAPS, remember_gap, usual_gap
from tests.db_cleanup import purge_clusters
from tests.test_v4_clusters_pagination import _new_org, _sign_in_as

client = TestClient(app)
START = datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc)


def _after(gaps):
    """The stored report of a cluster whose reports arrived `gaps` seconds apart."""
    report, at = {}, START
    for gap in gaps:
        now = at + timedelta(seconds=gap)
        report = {"report_gaps": remember_gap(json.dumps(report), at, now)}
        at = now
    return report


@pytest.mark.parametrize("gaps, usual", [
    ([], None),
    ([30], None),
    ([30, 31], None),  # two say nothing about what is usual
    ([30, 31, 33], 31),
    ([15, 15, 10_800, 16], 16),  # three hours off: still a report every 15 seconds
    ([10_800, 30, 31], 31),
    ([30] * 9 + [60] * 5, 60),  # installed again with another interval
    ([15.4, 15.6, 16.2], 16),
    ([0.2, 30, 30, 30], 30),  # two reports at once are no gap
])
def test_the_usual_gap_is_the_median_of_the_last_ones(gaps, usual):
    assert usual_gap(_after(gaps)) == usual


def test_only_the_last_gaps_are_kept():
    assert len(_after(range(10, 60))["report_gaps"]) == KEPT_GAPS


def test_a_first_report_and_a_clock_that_ran_backwards_have_no_gap():
    assert remember_gap(None, None, START) is None
    assert remember_gap("{}", None, START) is None
    assert remember_gap("{}", START + timedelta(seconds=5), START) is None


@pytest.mark.parametrize("stored", ["not json", "[]", "null", '{"report_gaps": "x"}', '{"report_gaps": [true, "30", -4, null]}'])
def test_an_unreadable_earlier_report_starts_over(stored):
    assert remember_gap(stored, START, START + timedelta(seconds=30)) == [30]


@pytest.mark.parametrize("report", [None, [], {}, {"report_gaps": None}, {"report_gaps": {"a": 1}}, {"report_gaps": ["1", "2", "3"]}])
def test_what_isnt_known_is_none(report):
    assert usual_gap(report) is None


@pytest.fixture
def agent(monkeypatch):
    """A connected cluster and its agent: `agent(after=30)` reports that many seconds after the report before."""
    prev = dict(app.dependency_overrides)
    response_cache.clear()
    org_id = _new_org()
    _sign_in_as(org_id, "operator")
    made = client.post("/api/v1/clusters", json={"name": "rhythm", "kubeconfig_content": "agent-push", "is_mock": False})
    assert made.status_code == 200, made.text
    cid, token = made.json()["cluster_id"], made.json()["agent_token"]
    events = []
    monkeypatch.setattr(tr, "_live_cluster_data", lambda *a, _real=tr._live_cluster_data: events.append(_real(*a)) or events[-1])

    def report(after=None, **more):
        if after is not None:  # the report before arrived that long ago
            with SessionLocal() as db:
                then = (datetime.now(timezone.utc) - timedelta(seconds=after)).isoformat()
                db.query(ClusterDB).filter(ClusterDB.id == cid).update({"last_telemetry_pushed_at": then})
                db.commit()
        body = {"cluster_id": cid, "cluster_name": "rhythm", "agent_version": "1.24.0", "total_pods": 3, "issues": [], **more}
        res = client.post("/api/v1/telemetry/push", json=body, headers={"X-Zelqora-Agent-Token": token})
        assert res.status_code == 200, res.text
        return events[-1] if events else None

    report.id, report.org_id = cid, org_id
    yield report
    with SessionLocal() as db:
        purge_clusters(db, cid)
    response_cache.clear()
    app.dependency_overrides.clear()
    app.dependency_overrides.update(prev)


def _shown(cid):
    response_cache.clear()
    [listed] = client.get("/api/v1/clusters").json()
    detail = client.get(f"/api/v1/clusters/{cid}").json()
    assert listed["report_every_seconds"] == detail["report_every_seconds"]
    return listed["report_every_seconds"]


def test_the_list_the_cluster_and_the_live_event_say_it_once_it_is_known(agent):
    assert _shown(agent.id) is None  # never reported
    agent()
    agent(after=30)
    assert agent(after=30)["report_every_seconds"] is None and _shown(agent.id) is None
    assert agent(after=30)["report_every_seconds"] in (30, 31)
    assert _shown(agent.id) in (30, 31)


def test_an_outage_doesnt_change_what_is_usual(agent):
    agent()
    for gap in (30, 30, 30, 7200):
        agent(after=gap)
    assert _shown(agent.id) in (30, 31)


def test_the_agent_cannot_claim_it(agent):
    agent(report_gaps=[5, 5, 5, 5])
    assert _shown(agent.id) is None
    for _ in range(3):
        agent(after=30, report_gaps=[5] * 9)
    assert _shown(agent.id) in (30, 31)


def test_a_demo_cluster_has_none(agent):
    for _ in range(4):
        agent(after=30)
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.id == agent.id).update({"is_mock": True})
        db.commit()
    assert _shown(agent.id) is None
