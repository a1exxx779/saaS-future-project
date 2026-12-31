"""Issue #243, item 3: the incident list says what is done about each incident, by the rules of the open incident."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event

from app.db.database import SessionLocal, engine
from app.db.models import ClusterDB, IncidentDB, RemediationActionDB
from app.services.incident_list import incident_window, incident_windows
from tests.test_v5_incident_workspace import LIST, OOM, POD, SUMMARY, WEB, _detail, _ids, _report, client, ws  # noqa: F401

HOUR = timedelta(hours=1)


def _rows(**params) -> dict:
    res = client.get(LIST, params={"fixes": True, **params})
    assert res.status_code == 200, res.text
    return {row["id"]: row for row in res.json()}


def _change_fix(fix_id, **values) -> None:
    with SessionLocal() as db:
        db.query(RemediationActionDB).filter(RemediationActionDB.id == fix_id).update(values)
        db.commit()


def test_only_who_asks_gets_the_fixes(ws):  # noqa: F811
    ws.incident(pod=POD)
    row = client.get(LIST).json()[0]
    assert "latest_fix" not in row and "planned_fix" not in row


def test_an_open_incident_shows_the_fix_its_own_page_suggests(ws):  # noqa: F811
    inc = ws.incident(pod=POD, issue_type="OOMKilled")
    _report(ws, OOM, deployments=[WEB])
    plan = _detail(inc)["pod_report"]["issue"]["fix_plan"]
    row = _rows()[inc]
    assert row["latest_fix"] is None
    assert row["planned_fix"] == {"action_type": plan["action"], "measuring": False, "out_of_date": False}
    assert plan["automatic"] and plan["action"]


@pytest.mark.parametrize("status", ["PENDING_APPROVAL", "PENDING", "DISPATCHED", "PULL_REQUEST"])
def test_nothing_is_suggested_next_to_a_fix_on_its_way(ws, status):  # noqa: F811
    inc = ws.incident(pod=POD, issue_type="OOMKilled")
    _report(ws, OOM, deployments=[WEB])
    ws.fix(timedelta(minutes=10), status=status, pod=POD)
    row = _rows()[inc]
    assert row["latest_fix"] == {"action_type": "restart", "runbook_name": None, "status": status}
    assert row["planned_fix"] is None


def test_a_failed_fix_stays_next_to_the_suggestion_once_a_newer_report_came(ws):  # noqa: F811
    inc = ws.incident(pod=POD, issue_type="OOMKilled")
    _report(ws, OOM, deployments=[WEB])
    fix = ws.fix(timedelta(minutes=30), status="FAILED", pod=POD)
    _change_fix(fix, completed_at=datetime.now(timezone.utc) + timedelta(minutes=1))
    assert _rows()[inc]["planned_fix"] is None  # the report is from before the fix
    _change_fix(fix, completed_at=datetime.now(timezone.utc) - timedelta(minutes=20))
    row = _rows()[inc]
    assert row["latest_fix"]["status"] == "FAILED" and row["planned_fix"]["action_type"]


def test_a_fix_by_hand_and_an_old_report_are_told_apart(ws):  # noqa: F811
    inc = ws.incident(pod=POD, issue_type="CreateContainerConfigError")
    _report(ws, {**OOM, "status": "CreateContainerConfigError", "last_reason": None, "message": 'secret "db" not found'}, deployments=[WEB])
    assert _rows()[inc]["planned_fix"] == {"action_type": None, "measuring": False, "out_of_date": False}
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.id == ws.cluster).update({"last_telemetry_pushed_at": datetime.now(timezone.utc) - timedelta(days=1)})
        db.commit()
    assert _detail(inc)["pod_report"]["out_of_date"] is True
    assert _rows()[inc]["planned_fix"] == {"action_type": None, "measuring": False, "out_of_date": True}


def test_still_measuring_is_no_fix_yet(ws):  # noqa: F811
    inc = ws.incident(pod=POD, issue_type="Pending")
    requests = {"why": "measuring", "asked": {"cpu": 64}, "largest_node": {"cpu": 4}, "container": "web"}
    _report(ws, {**OOM, "status": "Pending", "last_reason": None, "requests": requests}, deployments=[WEB])
    assert _detail(inc)["pod_report"]["issue"]["fix_plan"]["measuring"] is True
    assert _rows()[inc]["planned_fix"] == {"action_type": None, "measuring": True, "out_of_date": False}


def test_a_resolved_incident_keeps_its_own_fix_and_gets_no_suggestion(ws):  # noqa: F811
    old = ws.incident(opened=timedelta(days=3), resolved=timedelta(days=2))
    new = ws.incident(opened=HOUR)
    ws.fix(timedelta(days=2, hours=12), status="COMPLETED")
    ws.fix(timedelta(minutes=20), status="REJECTED")
    rows = _rows()
    assert (rows[old]["latest_fix"]["status"], rows[new]["latest_fix"]["status"]) == ("COMPLETED", "REJECTED")
    assert rows[old]["planned_fix"] is None


def test_a_resolved_incident_gets_no_suggestion_while_its_pod_is_still_in_the_report(ws):  # noqa: F811
    over, still = ws.incident(pod=POD, opened=3 * HOUR, resolved=2 * HOUR), ws.incident(pod=POD, opened=HOUR)
    _report(ws, OOM, deployments=[WEB])
    rows = _rows()
    assert rows[still]["planned_fix"] is not None and rows[over]["planned_fix"] is None


def test_only_fixes_of_the_same_workload_in_its_namespace_and_cluster_count(ws):  # noqa: F811
    inc = ws.incident(pod="web-0")
    ws.fix(timedelta(minutes=5), pod="api-0")
    ws.fix(timedelta(minutes=5), ns="other")
    elsewhere = ws.incident(pod="web-0", cluster=ws.add_cluster("second"))
    ws.fix(timedelta(minutes=15), status="FAILED")
    rows = _rows()
    assert rows[inc]["latest_fix"]["status"] == "FAILED"
    assert rows[elsewhere]["latest_fix"] is None
    ws.fix(timedelta(minutes=2), pod="web-1", status="REJECTED")  # a restart is of the whole workload
    assert _rows()[inc]["latest_fix"]["status"] == "REJECTED" == _detail(inc)["fixes"][0]["status"]


def test_the_fixes_and_reports_of_another_organization_stay_there(ws):  # noqa: F811
    theirs = ws.another()
    inc_theirs = theirs.incident(pod=POD, issue_type="OOMKilled")
    _report(theirs, OOM, deployments=[WEB])
    theirs.fix(timedelta(minutes=5), pod=POD, status="FAILED")
    ws.sign_in()
    # Even an incident that names the other organization's cluster gets nothing of it.
    mine = ws.incident(pod=POD, issue_type="OOMKilled", cluster=theirs.cluster)
    rows = _rows()
    assert inc_theirs not in rows
    with SessionLocal() as db:
        db.query(IncidentDB).filter(IncidentDB.id == mine).delete()
        db.commit()
    assert rows[mine]["latest_fix"] is None and rows[mine]["planned_fix"] is None


def test_the_number_of_queries_does_not_grow_with_the_list(ws):  # noqa: F811
    def queries() -> int:
        seen = []

        def note(_conn, _cursor, statement, *_):
            seen.append(statement)

        event.listen(engine, "before_cursor_execute", note)
        try:
            _rows()
        finally:
            event.remove(engine, "before_cursor_execute", note)
        return len(seen)

    ws.incident(pod="web-0")
    _report(ws, OOM, deployments=[WEB])
    few = queries()
    for n in range(1, 25):
        ws.incident(pod=f"web-{n}")
        ws.fix(timedelta(minutes=5), pod=f"web-{n}")
    assert queries() <= few + 1


def test_windows_together_are_the_windows_one_by_one(ws):  # noqa: F811
    for opened, resolved in ((9, 8), (7, None), (5, 4), (1, None)):
        ws.incident(opened=timedelta(days=opened), resolved=None if resolved is None else timedelta(days=resolved))
    ws.incident(pod=None, opened=timedelta(days=6))
    ws.incident(pod=None, opened=timedelta(days=2))
    ws.incident(ns="", opened=timedelta(days=3))
    ws.incident(ns="default", opened=timedelta(days=2))
    with SessionLocal() as db:
        incidents = db.query(IncidentDB).filter(IncidentDB.org_id == ws.org).all()
        together = incident_windows(db, incidents)
        assert together == {inc.id: incident_window(db, inc) for inc in incidents}
        of = {(inc.pod_name, inc.namespace, inc.created_at.day): together[inc.id] for inc in incidents}
    nameless = sorted((w for (pod, _, _), w in of.items() if pod is None), key=lambda w: w[0])
    assert nameless[0][1] is not None and nameless[1][1] is None  # the next one of the whole cluster ends the first
    assert len([w for (_, ns, _), w in of.items() if ns in ("", "default") and w[1] is not None]) == 1  # the same namespace


def test_critical_ones_come_first_only_when_asked(ws):  # noqa: F811
    warning = ws.incident(pod="a", severity="WARNING", opened=timedelta(minutes=5))
    old, new = ws.incident(pod="b", opened=5 * HOUR), ws.incident(pod="c", opened=2 * HOUR)
    assert _ids() == [warning, new, old]
    assert _ids(critical_first=True) == [new, old, warning]
    assert _ids(critical_first=True, limit=1, offset=2) == [warning]


def test_a_search_also_finds_the_named_error_types(ws):  # noqa: F811
    oom = ws.incident(pod="a", issue_type="OOMKilled", message="x")
    crash = ws.incident(pod="memory-hog", message="x")
    ws.incident(pod="b", message="x")
    assert _ids(q="memory") == [crash]
    assert set(_ids(q="memory", q_types=["OOMKilled"])) == {oom, crash}
    assert client.get(SUMMARY, params={"q": "memory", "q_types": ["OOMKilled"]}).json()["open"] == 2
    assert len(_ids(q_types=["OOMKilled"])) == 3  # without a search they mean nothing
