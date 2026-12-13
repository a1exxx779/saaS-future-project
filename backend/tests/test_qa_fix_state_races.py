"""QA round 2: two writers moving the same fix at once.

Pushes from one cluster can overlap (a slow push, an agent restarted mid-push, two replicas), the poller expires fixes
on its own schedule, agents resend a result they got no answer for, and two people can decide one fix (on the page or
in Slack). Each of these read a fix, then wrote it. When another writer committed in between, the second write went
through anyway: the same fix was sent to the agent twice, an expired fix was sent, a result was counted twice, a
decision overwrote another one.

Each test pauses the first writer right after its read (by wrapping a function it calls next), lets the second one
commit, then lets the first one go on: the interleaving that produced the duplicates, made deterministic.
"""

import hashlib
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.api import telemetry_routes as tr
from app.db.database import SessionLocal, engine
from app.db.models import AuditLogDB, IncidentEventDB, RemediationActionDB, UserDB
from app.services import remediation_policy, stale_fixes
from app.services.remediation_policy import evaluate_and_queue_remediation
from app.services.remediation_service import approve_remediation_action_service
from app.services.webhook_integration_service import apply_slack_action_decision
from tests import test_v4_item19a_dry_run as dry_run_tests
from tests.db_cleanup import purge_clusters
from tests.test_v4_item19a_dry_run import NS, POD

AGENT_VERSION = "1.11.0"
_registered: list[str] = []


def _register_cluster(agent_version: str) -> dict:
    cluster = dry_run_tests._register_cluster(agent_version=agent_version)
    _registered.append(cluster["id"])
    return cluster


@pytest.fixture(autouse=True)
def _purge_registered_clusters():
    """The clusters (and fixes) of each test are removed after it: the organization is shared by the whole suite, and
    its lists (the Approvals page shows the latest 50 fixes) must not fill up with these."""
    yield
    with SessionLocal() as db:
        purge_clusters(db, *_registered)
    _registered.clear()


def _admin(org_id: str) -> UserDB:
    return UserDB(id=f"usr-r2-{uuid.uuid4().hex[:6]}", email=f"r2-{uuid.uuid4().hex[:6]}@zelqora.io",
                  org_id=org_id, role="admin")


def _hash(cluster: dict) -> str:
    return hashlib.sha256(cluster["token"].encode()).hexdigest()


def _waiting_fix() -> tuple[dict, str]:
    cluster = _register_cluster(agent_version=AGENT_VERSION)
    with SessionLocal() as db:
        res = evaluate_and_queue_remediation(db, cluster["id"], cluster["org"], POD, NS, "restart", reason="race",
                                             respect_ai_toggle=False)
        db.commit()
    assert res["status"] == "PENDING_APPROVAL", res
    return cluster, res["action_id"]


def _approved_fix() -> tuple[dict, str]:
    cluster, act_id = _waiting_fix()
    with SessionLocal() as db:
        approve_remediation_action_service(db, action_id=act_id, user=_admin(cluster["org"]))
    assert _row(act_id).status == "PENDING"
    return cluster, act_id


def _set(act_id: str, **values) -> None:
    with SessionLocal() as db:
        db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).update(values)
        db.commit()


def _row(act_id: str) -> RemediationActionDB:
    with SessionLocal() as db:
        row = db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).one()
        db.expunge(row)
        return row


def _dispatch(cluster: dict) -> list[dict]:
    with SessionLocal() as db:
        return tr._dispatch_pending_actions_sync(db, cluster["id"], cluster["org"], _hash(cluster), AGENT_VERSION)


def _ack(cluster: dict, act_id: str):
    payload = tr.RemediationAckPayload(action_id=act_id, cluster_id=cluster["id"], pod_name=POD, namespace=NS,
                                       action_type="restart", status="COMPLETED", verified=True)
    with SessionLocal() as db:
        return tr._acknowledge_remediation_db_sync(db, payload, cluster["id"], _hash(cluster), "127.0.0.1")


def _pause_after_read(monkeypatch, module, name: str, other_writer) -> None:
    """Runs `other_writer` (in its own session, committed) the first time `module.name` is called, then the call."""
    original = getattr(module, name)
    state = {"done": False}

    def wrapper(*args, **kwargs):
        if not state["done"]:
            state["done"] = True
            other_writer()
        return original(*args, **kwargs)

    monkeypatch.setattr(module, name, wrapper)


# --- Sending fixes to the agent ------------------------------------------------------------------------------------


def test_two_overlapping_pushes_send_a_fix_once(monkeypatch):
    cluster, act_id = _approved_fix()
    sent_by_other = []
    _pause_after_read(monkeypatch, tr, "version_at_least", lambda: sent_by_other.extend(_dispatch(cluster)))

    sent = _dispatch(cluster)  # read the fix as PENDING; the other push sent it before this one wrote

    assert [a["action_id"] for a in sent_by_other] == [act_id]
    assert sent == []  # not handed to the agent a second time
    with SessionLocal() as db:
        events = db.query(IncidentEventDB).filter(IncidentEventDB.event_type == "DISPATCHED",
                                                  IncidentEventDB.details.contains(act_id)).count()
    assert events == 1
    assert _row(act_id).status == "DISPATCHED"


def test_a_fix_expired_while_a_push_read_it_is_not_sent(monkeypatch):
    cluster, act_id = _approved_fix()

    def expire_it():
        with SessionLocal() as db:
            act = db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).one()
            assert stale_fixes.expire(db, act, "Not run: test.", datetime.now(timezone.utc).isoformat())
            db.commit()

    _pause_after_read(monkeypatch, tr, "version_at_least", expire_it)

    assert _dispatch(cluster) == []
    assert _row(act_id).status == "EXPIRED"


def test_a_fix_sent_while_expiry_read_it_is_not_marked_expired(monkeypatch):
    cluster, act_id = _approved_fix()
    sent = []
    _pause_after_read(monkeypatch, stale_fixes, "stale_reason", lambda: sent.extend(_dispatch(cluster)))
    monkeypatch.setattr(stale_fixes, "stale_reason", _always_stale(stale_fixes.stale_reason))

    with SessionLocal() as db:
        expired = stale_fixes.expire_stale_fixes(db, cluster["id"], None, datetime.now(timezone.utc).isoformat())
        db.commit()

    assert [a["action_id"] for a in sent] == [act_id]
    assert expired == []  # the agent runs it: it must not show as expired (nor be announced as such)
    assert _row(act_id).status == "DISPATCHED"


def _always_stale(paused):
    """`paused` (which lets the other writer in first), then a reason to expire whatever was read."""

    def reason(*args, **kwargs):
        paused(*args, **kwargs)
        return "Not run: test."

    return reason


# --- Results from the agent ----------------------------------------------------------------------------------------


def test_a_result_resent_while_the_first_copy_is_recorded_counts_once(monkeypatch):
    cluster, act_id = _approved_fix()
    assert [a["action_id"] for a in _dispatch(cluster)] == [act_id]
    first = []
    _pause_after_read(monkeypatch, tr, "classify_agent_result", lambda: first.append(_ack(cluster, act_id)))

    _c, status, _now, event = _ack(cluster, act_id)

    assert first and first[0][3] is not None  # the first copy was recorded and announced
    assert event is None and status == "COMPLETED"  # the resend is recognised, nothing recorded twice
    with SessionLocal() as db:
        acks = db.query(AuditLogDB).filter(AuditLogDB.action == "REMEDIATION_ACK",
                                           AuditLogDB.target == f"{cluster['id']}/{POD}").count()
        verified = db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster["id"],
                                                    IncidentEventDB.event_type == "VERIFIED").count()
    assert acks == 1
    assert verified == 1


def test_a_result_that_arrives_while_the_fix_times_out_is_kept(monkeypatch):
    cluster, act_id = _approved_fix()
    _dispatch(cluster)
    long_ago = datetime.now(timezone.utc) - timedelta(seconds=tr.UNREPORTED_ACTION_TIMEOUT_SECONDS + 60)
    _set(act_id, dispatched_at=long_ago)
    _pause_after_read(monkeypatch, tr, "pod_key", lambda: _ack(cluster, act_id))

    with SessionLocal() as db:
        tr._expire_unreported_actions(db, cluster["id"], set(), datetime.now(timezone.utc).isoformat())
        db.commit()

    row = _row(act_id)
    assert row.status == "COMPLETED"  # the agent's result, not "no result came in time"
    assert (row.verification_details or "").startswith(tr._REPORT_PREFIX)


def test_a_late_result_still_replaces_the_timeout():
    cluster, act_id = _approved_fix()
    _dispatch(cluster)
    _set(act_id, dispatched_at=datetime.now(timezone.utc) - timedelta(seconds=tr.UNREPORTED_ACTION_TIMEOUT_SECONDS + 60))
    with SessionLocal() as db:
        tr._expire_unreported_actions(db, cluster["id"], None, datetime.now(timezone.utc).isoformat())
        db.commit()
    assert _row(act_id).status == "UNVERIFIED"

    _c, status, _now, event = _ack(cluster, act_id)

    assert status == "COMPLETED" and event is not None
    assert _row(act_id).status == "COMPLETED"


def test_a_regression_seen_by_two_overlapping_pushes_counts_once(monkeypatch):
    cluster, act_id = _approved_fix()
    _dispatch(cluster)
    _ack(cluster, act_id)
    done = datetime.now(timezone.utc) - timedelta(seconds=tr.regression_grace_seconds() + 30)
    _set(act_id, completed_at=done)
    issues = [{"pod_name": "web-7d9f8b6c5d-zzzzz", "namespace": NS, "status": "CrashLoopBackOff"}]

    def watch():
        with SessionLocal() as db:
            found = tr._watch_for_regressions(db, cluster["id"], cluster["org"], issues,
                                              datetime.now(timezone.utc).isoformat())
            db.commit()
            return found

    other = []
    _pause_after_read(monkeypatch, tr, "same_target", lambda: other.extend(watch()))

    found = watch()

    assert len(other) == 1 and found == []  # its negative feedback is recorded by one push only
    with SessionLocal() as db:
        regressed = db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster["id"],
                                                     IncidentEventDB.event_type == "REGRESSED").count()
    assert regressed == 1
    assert _row(act_id).status == "REGRESSED"


# --- Decisions in Slack --------------------------------------------------------------------------------------------


def _request() -> Request:
    return Request({"type": "http", "method": "POST", "path": "/", "headers": [], "client": ("127.0.0.1", 1)})


@pytest.mark.parametrize(("first", "second", "final"),
                         [("approve", "reject", "PENDING"), ("reject", "approve", "REJECTED")])
def test_of_two_slack_decisions_at_once_the_first_to_commit_wins(first, second, final):
    cluster, act_id = _waiting_fix()
    user = _admin(cluster["org"])
    late = SessionLocal()
    try:
        seen = late.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).one()  # read, still waiting
        assert seen.status == "PENDING_APPROVAL"
        with SessionLocal() as db:
            apply_slack_action_decision(action_id=act_id, decision_raw=first, slack_user="u1", request=_request(),
                                        db=db, user=user)
        with pytest.raises(HTTPException) as exc:
            apply_slack_action_decision(action_id=act_id, decision_raw=second, slack_user="u2", request=_request(),
                                        db=late, user=user)
        assert exc.value.status_code == 409
    finally:
        late.close()
    assert _row(act_id).status == final
    with SessionLocal() as db:
        decisions = db.query(AuditLogDB).filter(AuditLogDB.action.like("SLACK_REMEDIATION_%"),
                                                AuditLogDB.details.contains(act_id)).count()
    assert decisions == 1


# --- Queueing (PostgreSQL) -----------------------------------------------------------------------------------------


@pytest.mark.skipif(engine.dialect.name != "postgresql",
                    reason="The queue is serialized with a PostgreSQL advisory lock; SQLite (development) is not.")
def test_two_requests_queueing_on_one_workload_at_once_open_one_fix(monkeypatch):
    cluster = _register_cluster(agent_version=AGENT_VERSION)
    both_read = threading.Barrier(2, timeout=3)
    original = remediation_policy._repeat_block_reason

    def after_read(*args, **kwargs):
        # Unserialized, both requests get here having read no open fix, and both insert one. Serialized, the second
        # waits for the first one's commit and finds its fix: the first one waits here alone until the timeout.
        try:
            both_read.wait()
        except threading.BrokenBarrierError:
            pass
        return original(*args, **kwargs)

    monkeypatch.setattr(remediation_policy, "_repeat_block_reason", after_read)
    results, errors = [], []

    def queue():
        try:
            with SessionLocal() as db:
                results.append(evaluate_and_queue_remediation(db, cluster["id"], cluster["org"], POD, NS, "restart",
                                                              reason="race", respect_ai_toggle=False))
                db.commit()
        except Exception as exc:  # reported below: a thread's exception would otherwise be lost
            errors.append(exc)

    threads = [threading.Thread(target=queue) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert not errors, errors
    assert sorted(bool(r.get("deduplicated")) for r in results) == [False, True], results
    with SessionLocal() as db:
        open_fixes = db.query(RemediationActionDB).filter(
            RemediationActionDB.cluster_id == cluster["id"],
            RemediationActionDB.status.in_(("PENDING", "PENDING_APPROVAL", "DISPATCHED")),
        ).count()
    assert open_fixes == 1
