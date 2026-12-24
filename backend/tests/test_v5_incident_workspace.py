"""Issue #163, item 3: the Incidents page. The incident list is filtered and paged on the server, its summary counts
what the filters leave, and an incident shows its own timeline and owner, not those of the pod's earlier incidents."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, IncidentDB, IncidentEventDB, OrganizationDB, RemediationActionDB, UserDB
from app.main import app
from app.services.analysis_worker import process_analysis_job, set_cached_diagnosis
from tests.db_cleanup import purge_clusters

client = TestClient(app)
NOW = datetime.now(timezone.utc).replace(microsecond=0)
LIST = "/api/v1/incidents"
SUMMARY = "/api/v1/incidents/summary"


class Workspace:
    """An organization of its own with one cluster, signed in as `role`."""

    def __init__(self, role="operator"):
        tag = uuid.uuid4().hex[:8]
        self.org, self.cluster = f"org-ws-{tag}", f"c-ws-{tag}"
        self.user = UserDB(id=f"u-{tag}", email=f"ana-{tag}@example.com", hashed_password="x", role=role, org_id=self.org)
        with SessionLocal() as db:
            db.add(OrganizationDB(id=self.org, name=self.org))
            db.flush()
            db.add(ClusterDB(id=self.cluster, name=f"ws-{tag}", org_id=self.org))
            db.commit()

    def add_cluster(self, name) -> str:
        cid = f"c-ws-{uuid.uuid4().hex[:8]}"
        with SessionLocal() as db:
            db.add(ClusterDB(id=cid, name=name, org_id=self.org))
            db.commit()
        return cid

    def incident(self, pod="web-0", ns="shop", opened=timedelta(hours=1), resolved=None, cluster=None, **extra) -> str:
        """An incident opened `opened` ago, and resolved `resolved` ago (None: still open)."""
        iid = f"inc-ws-{uuid.uuid4().hex[:8]}"
        values = {"issue_type": "CrashLoopBackOff", "severity": "CRITICAL", "message": "Back-off restarting"} | extra
        with SessionLocal() as db:
            db.add(
                IncidentDB(
                    id=iid,
                    cluster_id=cluster or self.cluster,
                    org_id=self.org,
                    cluster_name="ws",
                    pod_name=pod,
                    namespace=ns,
                    status="ACTIVE" if resolved is None else "RESOLVED",
                    created_at=NOW - opened,
                    resolved_at=None if resolved is None else NOW - resolved,
                    **values,
                )
            )
            db.commit()
        return iid

    def event(self, kind, ago, incident=None, pod="web-0", ns="shop", details="") -> None:
        with SessionLocal() as db:
            db.add(
                IncidentEventDB(
                    incident_id=incident,
                    cluster_id=self.cluster,
                    org_id=self.org,
                    pod_name=pod,
                    namespace=ns,
                    event_type=kind,
                    details=details or kind.lower(),
                    ts=NOW - ago,
                )
            )
            db.commit()

    def fix(self, ago, status="COMPLETED", pod="web-0", ns="shop") -> str:
        aid = f"act-ws-{uuid.uuid4().hex[:8]}"
        with SessionLocal() as db:
            db.add(
                RemediationActionDB(
                    id=aid, cluster_id=self.cluster, org_id=self.org, action_type="restart", pod_name=pod,
                    namespace=ns, status=status, queued_at=NOW - ago,
                )
            )
            db.commit()
        return aid

    def sign_in(self):
        app.dependency_overrides[require_current_user] = lambda: self.user

    def cleanup(self):
        with SessionLocal() as db:
            ids = [c.id for c in db.query(ClusterDB).filter(ClusterDB.org_id == self.org)]
            purge_clusters(db, *ids)
            # The audit log is append-only: an organization with entries in it stays.
            if db.query(AuditLogDB).filter(AuditLogDB.org_id == self.org).first() is None:
                db.query(OrganizationDB).filter(OrganizationDB.id == self.org).delete()
            db.commit()


@pytest.fixture
def ws():
    saved = app.dependency_overrides.get(require_current_user)
    made = []

    def make(role="operator"):
        made.append(Workspace(role))
        made[-1].sign_in()
        return made[-1]

    first = make()
    first.another = make
    first.sign_in()
    yield first
    if saved is None:
        app.dependency_overrides.pop(require_current_user, None)
    else:
        app.dependency_overrides[require_current_user] = saved
    for item in made:
        item.cleanup()


def _ids(**params) -> list:
    res = client.get(LIST, params=params)
    assert res.status_code == 200, res.text
    return [i["id"] for i in res.json()]


def _summary(**params) -> dict:
    res = client.get(SUMMARY, params=params)
    assert res.status_code == 200, res.text
    return res.json()


def _detail(incident_id) -> dict:
    res = client.get(f"{LIST}/{incident_id}")
    assert res.status_code == 200, res.text
    return res.json()


# --- One incident's own timeline and owner -----------------------------------------------------------------------


def test_a_pod_that_fails_again_does_not_show_its_earlier_incident(ws):
    old = ws.incident(opened=timedelta(days=9), resolved=timedelta(days=8))
    new = ws.incident(opened=timedelta(hours=2))
    ws.event("DETECTED", timedelta(days=9), old, details="first failure")
    ws.event("APPROVED", timedelta(days=9) - timedelta(minutes=5), details="old approval")  # fixes' events name only the pod
    ws.event("RESOLVED", timedelta(days=8), old, details="first recovery")
    ws.event("DETECTED", timedelta(hours=2), new, details="second failure")
    ws.event("APPROVED", timedelta(hours=1), details="new approval")
    old_fix, new_fix = ws.fix(timedelta(days=9) - timedelta(minutes=6)), ws.fix(timedelta(hours=1, minutes=30))

    detail = _detail(new)
    assert [e["details"] for e in detail["timeline"]] == ["second failure", "new approval"]
    assert new_fix in detail["postmortem_markdown"] and old_fix not in detail["postmortem_markdown"]

    earlier = _detail(old)
    assert [e["details"] for e in earlier["timeline"]] == ["first failure", "old approval", "first recovery"]
    assert old_fix in earlier["postmortem_markdown"] and new_fix not in earlier["postmortem_markdown"]


def test_a_new_incident_does_not_inherit_the_owner_of_the_pods_last_one(ws):
    old = ws.incident(opened=timedelta(days=2), resolved=timedelta(days=1))
    new = ws.incident(opened=timedelta(hours=1))
    ws.event("ASSIGNED", timedelta(days=2), old, details="assigned_to=bo@example.com (by bo@example.com)")

    assert _detail(old)["assigned_to"] == "bo@example.com"
    detail = _detail(new)
    assert detail["assigned_to"] == "unassigned"
    assert "bo@example.com" not in detail["postmortem_markdown"]


def test_the_timeline_keeps_what_led_to_the_incident_and_what_followed_its_end(ws):
    inc = ws.incident(opened=timedelta(hours=5), resolved=timedelta(hours=4))
    ws.event("CHANGE_TRACKED", timedelta(hours=5, minutes=10), details="image changed just before")
    ws.event("DETECTED", timedelta(hours=5), inc, details="failure")
    ws.event("REGRESSED", timedelta(hours=3, minutes=50), details="came back after the fix")
    ws.event("CHANGE_TRACKED", timedelta(days=3), details="unrelated, days before")
    ws.event("CHANGE_TRACKED", timedelta(minutes=5), details="unrelated, hours after")

    assert [e["details"] for e in _detail(inc)["timeline"]] == ["image changed just before", "failure", "came back after the fix"]


def test_the_fixes_of_a_pod_in_another_namespace_or_incident_do_not_limit_this_one(ws):
    """Only the same pod's incidents bound the window: another pod's, or another namespace's, change nothing."""
    inc = ws.incident(opened=timedelta(hours=3))
    ws.incident(pod="web-1", opened=timedelta(hours=2))
    ws.incident(ns="other", opened=timedelta(hours=2))
    ws.event("APPROVED", timedelta(hours=1), details="an hour ago")
    assert [e["details"] for e in _detail(inc)["timeline"]] == ["an hour ago"]


# --- Filters ------------------------------------------------------------------------------------------------------


def test_the_list_filters_by_state_time_cluster_namespace_and_severity(ws):
    other = ws.add_cluster("other-cluster")
    old = ws.incident(pod="old-0", opened=timedelta(days=20), resolved=timedelta(days=19))
    long_open = ws.incident(pod="stuck-0", opened=timedelta(days=30), severity="WARNING")
    recent = ws.incident(pod="web-0", ns="team-a", opened=timedelta(days=3), resolved=timedelta(hours=2))
    elsewhere = ws.incident(pod="db-0", ns=None, opened=timedelta(minutes=5), cluster=other)

    assert _ids() == [elsewhere, recent, old, long_open]
    assert _ids(status="ACTIVE") == [elsewhere, long_open]
    assert _ids(status="RESOLVED") == [recent, old]
    # Open at some point in the last day: one that opened a month ago and is still open counts.
    assert _ids(since_hours=24) == [elsewhere, recent, long_open]
    assert _ids(cluster_id=other) == [elsewhere]
    assert _ids(namespace="team-a") == [recent]
    assert _ids(namespace="default") == [elsewhere]  # recorded without a namespace
    assert _ids(severity="WARNING") == [long_open]
    assert _ids(status="ACTIVE", since_hours=24, namespace="shop") == [long_open]


def test_a_resolved_incident_without_an_end_is_dated_by_its_start(ws):
    inc = ws.incident(opened=timedelta(days=5), resolved=timedelta(days=4))
    with SessionLocal() as db:
        db.query(IncidentDB).filter(IncidentDB.id == inc).update({"resolved_at": None})
        db.commit()
    assert _ids(since_hours=24) == []
    assert _ids(since_hours=24 * 7) == [inc]
    assert _detail(inc)["status"] == "RESOLVED"


def test_the_list_filters_by_the_current_owner(ws):
    mine, taken, released, never = (ws.incident(pod=f"p-{n}", opened=timedelta(hours=n)) for n in (1, 2, 3, 4))
    for inc, owners in ((mine, ["bo@example.com", ws.user.email]), (taken, [ws.user.email, "bo@example.com"]),
                        (released, ["bo@example.com", "unassigned"])):
        for owner in owners:
            assert client.patch(f"{LIST}/{inc}/assign", json={"assigned_to": owner}).status_code == 200

    assert _ids(owner="me") == [mine]
    assert _ids(owner=ws.user.email) == [mine]
    assert _ids(owner="bo@example.com") == [taken]
    assert _ids(owner="unassigned") == [released, never]
    assert _ids(owner="bo") == [] and _ids(owner="bo@example%") == []
    owners = {i["id"]: i["assigned_to"] for i in client.get(LIST).json()}
    assert owners == {mine: ws.user.email, taken: "bo@example.com", released: "unassigned", never: "unassigned"}
    assert _summary()["owners"] == sorted([ws.user.email, "bo@example.com"])


def test_the_search_is_plain_text_in_any_case(ws):
    a = ws.incident(pod="checkout-api-0", message="OOM at 100% memory")
    b = ws.incident(pod="cart_worker-0", opened=timedelta(hours=2), issue_type="ImagePullBackOff", message="no such tag")
    assert _ids(q="CHECKOUT") == [a]
    assert _ids(q="imagepull") == [b]
    assert _ids(q="100%") == [a]
    assert _ids(q="t_w") == [b]  # "_" and "%" are characters, not wildcards
    assert _ids(q="%") == [a]
    assert _ids(q="  ") == [a, b]


def test_the_list_is_paged_and_its_summary_counts_the_whole_result(ws):
    made = [ws.incident(pod=f"p-{n}", opened=timedelta(hours=n), resolved=None if n % 2 else timedelta(minutes=1)) for n in range(1, 8)]
    assert _ids(limit=3) + _ids(limit=3, offset=3) + _ids(limit=3, offset=6) == made
    assert _ids(limit=3, offset=7) == []
    summary = _summary()
    assert (summary["open"], summary["resolved"]) == (4, 3)
    # The counts are of both states, whichever one is shown.
    assert (_summary(status="RESOLVED")["open"], _summary(q="p-2")["open"], _summary(q="p-2")["resolved"]) == (4, 0, 1)


def test_the_summary_offers_what_there_is_to_filter_by(ws):
    other = ws.add_cluster("other-cluster")
    ws.incident(ns="team-b")
    ws.incident(ns=None, cluster=other)
    summary = _summary(namespace="team-b")
    assert summary["namespaces"] == ["default", "team-b"]  # every choice, not only the one chosen
    assert {c["id"] for c in summary["clusters"]} == {ws.cluster, other}
    assert summary["owners"] == []


@pytest.mark.parametrize(
    "params",
    [{"status": "OPEN"}, {"severity": "critical"}, {"since_hours": 0}, {"since_hours": 10**9}, {"limit": 0}, {"limit": 201},
     {"offset": -1}, {"q": "x" * 201}],
)
def test_a_filter_the_server_does_not_know_is_refused_not_ignored(ws, params):
    assert client.get(LIST, params=params).status_code == 422


# --- Who sees what -------------------------------------------------------------------------------------------------


def test_another_organizations_incidents_are_never_listed_counted_or_offered(ws):
    theirs = ws.another()
    hidden = theirs.incident(pod="secret-0", ns="secret-ns")
    theirs.event("ASSIGNED", timedelta(minutes=1), hidden, details="assigned_to=eve@example.com (by eve@example.com)")
    ws.sign_in()
    own = ws.incident()

    assert _ids() == [own]
    assert _ids(cluster_id=theirs.cluster) == [] and _ids(namespace="secret-ns") == [] and _ids(owner="eve@example.com") == []
    summary = _summary()
    assert (summary["open"], summary["namespaces"], summary["owners"]) == (1, ["shop"], [])
    assert [c["id"] for c in summary["clusters"]] == [ws.cluster]
    assert client.get(f"{LIST}/{hidden}").status_code == 404
    assert client.patch(f"{LIST}/{hidden}/assign", json={"assigned_to": "me@example.com"}).status_code == 404


def test_a_viewer_reads_incidents_but_cannot_take_one(ws):
    viewer = ws.another("viewer")
    inc = viewer.incident()
    assert _ids() == [inc] and _summary()["open"] == 1 and _detail(inc)["id"] == inc
    assert client.patch(f"{LIST}/{inc}/assign", json={"assigned_to": viewer.user.email}).status_code == 403


def test_the_incidents_need_a_signed_in_user(ws):
    app.dependency_overrides.pop(require_current_user, None)
    assert client.get(LIST).status_code == 401
    assert client.get(SUMMARY).status_code == 401


# --- Repeated diagnoses --------------------------------------------------------------------------------------------


def test_a_diagnosis_is_recorded_once_until_it_changes(ws):
    def diagnose(cause):
        job = {"cluster_id": ws.cluster, "cluster_name": "ws", "org_id": ws.org, "deployments": [],
               "issues": [{"pod_name": "web-0", "namespace": "shop", "status": "CrashLoopBackOff", "message": "boom", "restart_count": 4}]}
        set_cached_diagnosis(ws.cluster, "web-0", "CrashLoopBackOff", 4, {"root_cause": cause, "ai_provider": "test"}, "shop")
        asyncio.run(process_analysis_job(job))

    for cause in ("bad config", "bad config", "bad config", "database down", "bad config"):
        diagnose(cause)
    [inc] = _ids()
    with SessionLocal() as db:
        stored = db.query(IncidentEventDB).filter(IncidentEventDB.incident_id == inc, IncidentEventDB.event_type == "DIAGNOSED")
        causes = [e.details.split("root_cause=")[1] for e in stored.order_by(IncidentEventDB.ts)]
    assert causes == ["bad config", "database down", "bad config"]


def test_repeats_recorded_earlier_are_shown_once(ws):
    inc = ws.incident(opened=timedelta(hours=3))
    for minutes, cause in ((100, "a"), (90, "a"), (80, "a"), (70, "b"), (60, "b"), (50, "a")):
        ws.event("DIAGNOSED", timedelta(minutes=minutes), inc, details=cause)
    ws.event("APPROVED", timedelta(minutes=85), details="approval")
    detail = _detail(inc)
    assert [e["details"] for e in detail["timeline"]] == ["a", "approval", "b", "a"]
    assert detail["postmortem_markdown"].count("[DIAGNOSED]") == 3
