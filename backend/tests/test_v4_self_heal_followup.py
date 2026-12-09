"""Roadmap item 24, part A: a verified fix whose error comes back is REGRESSED, a fix that regressed isn't repeated
automatically, and memory isn't raised a third time in a day."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentEventDB, RemediationActionDB
from app.services.remediation_policy import evaluate_and_queue_remediation
from tests.test_v4_fix_planner import POD, _ack_setup, _cleanup, _push

NEW_POD = "checkout-api-7b89f5d69-zzzzz"  # the restart's replacement, same Deployment


def _completed(db, cid, seconds_ago):
    act = db.query(RemediationActionDB).filter(RemediationActionDB.id == f"act-{cid}").first()
    act.status = "COMPLETED"
    act.completed_at = (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).isoformat()
    act.verification_details = "[Before -> After: CrashLoopBackOff -> Running] 1 pod(s) running without the error."
    db.commit()


def _status(db, cid):
    db.expire_all()
    return db.query(RemediationActionDB).filter(RemediationActionDB.id == f"act-{cid}").first()


def _issue(pod, ns="prod", status="CrashLoopBackOff"):
    return {"pod_name": pod, "namespace": ns, "status": status, "restart_count": 2}


def test_the_error_coming_back_after_a_verified_fix_marks_it_regressed():
    db = SessionLocal()
    cid, raw = _ack_setup(db, "restart")
    try:
        _completed(db, cid, seconds_ago=300)
        assert _push(raw, cid, [_issue(NEW_POD)]).status_code == 200
        act = _status(db, cid)
        assert act.status == "REGRESSED"
        assert "Fixed, but the error came back" in act.verification_details
        assert f"pod {NEW_POD} shows CrashLoopBackOff 5 min after the fix" in act.verification_details
        assert act.verification_details.startswith("[Before -> After")  # the agent's report is kept
        event = db.query(IncidentEventDB).filter(
            IncidentEventDB.cluster_id == cid, IncidentEventDB.event_type == "REGRESSED"
        ).first()
        assert event is not None and event.pod_name == NEW_POD
    finally:
        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cid).delete()
        _cleanup(db, cid)
        db.close()


@pytest.mark.parametrize(
    "seconds_ago, issue",
    [
        (20, _issue(NEW_POD)),  # too soon: the push may have been gathered before the fix finished
        (20 * 60, _issue(NEW_POD)),  # past the watch window: a new failure, not this fix's
        (300, _issue(NEW_POD, ns="staging")),  # same name, another namespace
        (300, _issue("checkout-api-gateway-6c9d8f7b5-ab12c")),  # another app whose name starts the same way
    ],
)
def test_only_the_same_workload_within_the_watch_window_counts(seconds_ago, issue):
    db = SessionLocal()
    cid, raw = _ack_setup(db, "restart")
    try:
        _completed(db, cid, seconds_ago=seconds_ago)
        assert _push(raw, cid, [issue]).status_code == 200
        assert _status(db, cid).status == "COMPLETED"
    finally:
        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cid).delete()
        _cleanup(db, cid)
        db.close()


def _cluster(db):
    cid = f"c-fu-{uuid.uuid4().hex[:8]}"
    db.add(ClusterDB(id=cid, name="FU", org_id="org-default", connection_mode="agent-push"))
    db.commit()
    return cid


def _past_action(db, cid, action, status, hours_ago, pod=POD):
    db.add(RemediationActionDB(
        id=f"act-{uuid.uuid4().hex[:8]}", cluster_id=cid, org_id="org-default", action_type=action, pod_name=pod,
        namespace="prod", status=status, queued_at=(datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat(),
    ))
    db.commit()


def _queue(db, cid, action, initiated_by, pod=NEW_POD):
    return evaluate_and_queue_remediation(
        db=db, cluster_id=cid, org_id="org-default", pod_name=pod, namespace="prod", action_type=action,
        initiated_by=initiated_by, respect_ai_toggle=False,
    )


def _drop(db, cid):
    db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cid).delete()
    db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).delete()
    db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
    db.commit()


def test_a_fix_that_regressed_is_not_repeated_automatically():
    db = SessionLocal()
    cid = _cluster(db)
    try:
        _past_action(db, cid, "restart", "REGRESSED", hours_ago=1)
        ai = _queue(db, cid, "restart", "ai")
        assert ai["status"] == "BLOCKED_BY_POLICY" and "error came back" in ai["reason"]
        # A person can still choose to run it, and the AI can still try a different fix.
        assert _queue(db, cid, "restart", "human")["queued"] is True
    finally:
        _drop(db, cid)
        db.close()


def test_a_different_fix_after_a_regression_is_still_allowed():
    db = SessionLocal()
    cid = _cluster(db)
    try:
        _past_action(db, cid, "restart", "REGRESSED", hours_ago=1)
        assert _queue(db, cid, "rollback", "ai")["status"] == "PENDING_APPROVAL"
    finally:
        _drop(db, cid)
        db.close()


def test_a_third_memory_raise_in_a_day_is_blocked_as_a_likely_leak():
    db = SessionLocal()
    cid = _cluster(db)
    try:
        _past_action(db, cid, "scale_memory", "COMPLETED", hours_ago=30)  # older than a day: not counted
        _past_action(db, cid, "scale_memory", "COMPLETED", hours_ago=5)
        _past_action(db, cid, "scale_memory", "FAILED", hours_ago=4)  # nothing was raised: not counted
        _past_action(db, cid, "scale_memory", "COMPLETED", hours_ago=2, pod="other-app-6c9d8f7b5-ab12c")
        assert _queue(db, cid, "scale_memory", "human")["queued"] is True  # second raise
        db.query(RemediationActionDB).filter(
            RemediationActionDB.cluster_id == cid, RemediationActionDB.status == "PENDING"
        ).update({"status": "UNVERIFIED"})
        db.commit()
        third = _queue(db, cid, "scale_memory", "human")
        assert third["status"] == "BLOCKED_BY_POLICY" and "memory leak" in third["reason"]
        # Other fixes on the workload, and memory of other workloads, are not affected.
        assert _queue(db, cid, "restart", "human")["queued"] is True
        assert _queue(db, cid, "scale_memory", "human", pod="other-app-6c9d8f7b5-ab12c")["queued"] is True
    finally:
        _drop(db, cid)
        db.close()
