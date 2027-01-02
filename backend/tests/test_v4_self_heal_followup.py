"""Roadmap items 24 (part A) and 25: a verified fix whose error comes back is REGRESSED, a fix that regressed isn't
repeated automatically, and memory isn't raised a third time in a day."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.api import telemetry_routes
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB
from app.services.remediation_policy import evaluate_and_queue_remediation
from app.services.workload_owner import same_version
from tests.db_cleanup import purge_clusters
from tests.test_v4_fix_planner import POD, _ack_setup, _cleanup, _push, client

NEW_POD = "checkout-api-7b89f5d69-zzzzz"  # the restart's replacement, same Deployment


def _completed(db, cid, seconds_ago):
    act = db.query(RemediationActionDB).filter(RemediationActionDB.id == f"act-{cid}").first()
    act.status = "COMPLETED"
    act.completed_at = (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).isoformat()
    # The incidents the fix was for were recorded before it.
    db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).update(
        {"created_at": datetime.now(timezone.utc) - timedelta(seconds=seconds_ago + 120)}
    )
    act.verification_details = "[Before -> After: CrashLoopBackOff -> Running] 1 pod(s) running without the error."
    db.commit()


def _status(db, cid):
    db.expire_all()
    return db.query(RemediationActionDB).filter(RemediationActionDB.id == f"act-{cid}").first()


def _issue(pod, ns="prod", status="CrashLoopBackOff"):
    return {"pod_name": pod, "namespace": ns, "status": status, "restart_count": 2}


def test_the_error_coming_back_after_a_verified_fix_marks_it_regressed(monkeypatch):
    published = []
    monkeypatch.setattr(telemetry_routes.broadcaster, "publish_nowait", published.append)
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
        # An open cluster view hears about it at once, and only within the cluster's organisation.
        [live] = [e for e in published if e["event"] == "REMEDIATION_REGRESSED"]
        assert live["action_id"] == f"act-{cid}" and live["org_id"] == "org-default" and live["status"] == "REGRESSED"
        assert "Fixed, but the error came back" in live["verification_details"]
    finally:
        _cleanup(db, cid)
        db.close()


OWNER = ("Deployment", "checkout-api")
RELEASED_AGAIN = "The rollback worked, but the version with the error was released again"


@pytest.mark.parametrize(
    "action, pod, owner, again",
    [
        ("rollback", NEW_POD, OWNER, True),  # a new pod of the version that was rolled back
        ("rollback", "checkout-api-5d4f8c7b6-abcde", OWNER, False),  # the version it went back to fails too
        ("rollback", NEW_POD, None, False),  # an older agent doesn't say whose pod it is: not claimed
        ("restart", NEW_POD, OWNER, False),  # a restart keeps the version, so its pods say nothing
    ],
)
def test_a_version_released_again_after_a_rollback_is_called_that(action, pod, owner, again):
    db = SessionLocal()
    cid, raw = _ack_setup(db, action)
    try:
        _completed(db, cid, seconds_ago=90)
        act = _status(db, cid)
        act.owner_kind, act.owner_name = OWNER
        db.commit()
        issue = _issue(pod)
        if owner:
            issue["owner_kind"], issue["owner_name"] = owner
        assert _push(raw, cid, [issue]).status_code == 200
        act = _status(db, cid)
        assert act.status == "REGRESSED"  # either way the app has the error again
        assert (RELEASED_AGAIN in act.verification_details) is again
        assert ("Fixed, but the error came back" in act.verification_details) is not again
        assert f"pod {pod} shows CrashLoopBackOff 1 min after the fix." in act.verification_details
    finally:
        _cleanup(db, cid)
        db.close()


LONG = "a" * 50


@pytest.mark.parametrize(
    "pod_a, pod_b, owner_a, owner_b, expected",
    [
        ("payments-78f68bd56c-495bl", "payments-78f68bd56c-jtpx2", ("Deployment", "payments"), ("Deployment", "payments"), True),
        ("payments-78f68bd56c-495bl", "payments-78f68bd56c-495bl", ("Deployment", "payments"), ("Deployment", "payments"), False),
        ("payments-78f68bd56c-495bl", "payments-6b9f7d5c4d-jtpx2", ("Deployment", "payments"), ("Deployment", "payments"), False),
        ("payments-78f68bd56c-495bl", "payments-78f68bd56c-jtpx2", ("Deployment", "payments"), None, False),
        ("payments-78f68bd56c-495bl", None, ("Deployment", "payments"), ("Deployment", "payments"), False),
        ("logs-495bl", "logs-jtpx2", ("DaemonSet", "logs"), ("DaemonSet", "logs"), False),
        # Kubernetes cut the version off the end of these names, so two versions look the same.
        (f"{LONG}-78f68bd-495bl", f"{LONG}-78f68bd-jtpx2", ("Deployment", LONG), ("Deployment", LONG), False),
    ],
)
def test_two_pods_are_of_one_version_only_when_their_names_prove_it(pod_a, pod_b, owner_a, owner_b, expected):
    assert same_version(pod_a, pod_b, owner_a, owner_b) is expected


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
        _cleanup(db, cid)
        db.close()


@pytest.mark.parametrize(
    "env, expected",
    [
        (None, 60),  # production default
        ("", 60),
        ("20", 20),  # the KinD CI job
        ("1", 5),  # never shorter than a few agent pushes
        ("-30", 5),
        ("soon", 60),  # not a number: keep the default
    ],
)
def test_regression_grace_comes_from_the_environment_with_a_safe_default(monkeypatch, env, expected):
    if env is None:
        monkeypatch.delenv("REGRESSION_GRACE_SECONDS", raising=False)
    else:
        monkeypatch.setenv("REGRESSION_GRACE_SECONDS", env)
    assert telemetry_routes.regression_grace_seconds() == expected


@pytest.mark.parametrize("grace, regressed", [(None, False), ("20", True)])
def test_a_shorter_grace_lets_an_earlier_error_count(monkeypatch, grace, regressed):
    """A fix verified 30 s ago: inside the default 60 s grace it is left alone; with a 20 s grace the error counts."""
    if grace is None:
        monkeypatch.delenv("REGRESSION_GRACE_SECONDS", raising=False)
    else:
        monkeypatch.setenv("REGRESSION_GRACE_SECONDS", grace)
    db = SessionLocal()
    cid, raw = _ack_setup(db, "restart")
    try:
        _completed(db, cid, seconds_ago=30)
        assert _push(raw, cid, [_issue(NEW_POD)]).status_code == 200
        assert _status(db, cid).status == ("REGRESSED" if regressed else "COMPLETED")
    finally:
        _cleanup(db, cid)
        db.close()


@pytest.mark.parametrize(
    "status, regressed",
    [
        ("OOMKilled", True),  # still the app crashing, whatever the reason shown
        ("Error", True),
        ("ImagePullBackOff", False),  # a new deploy with a bad image: a new problem, not the fix failing
        ("CreateContainerConfigError", False),
        ("Pending", False),
    ],
)
def test_only_the_same_kind_of_error_counts_as_coming_back(status, regressed):
    db = SessionLocal()
    cid, raw = _ack_setup(db, "scale_memory")
    try:
        _completed(db, cid, seconds_ago=300)
        assert _push(raw, cid, [_issue(NEW_POD, status=status)]).status_code == 200
        assert _status(db, cid).status == ("REGRESSED" if regressed else "COMPLETED")
    finally:
        _cleanup(db, cid)
        db.close()


def test_an_incident_recorded_after_the_fix_does_not_change_what_it_was_for():
    db = SessionLocal()
    cid, raw = _ack_setup(db, "restart")
    try:
        _completed(db, cid, seconds_ago=300)
        db.add(IncidentDB(cluster_id=cid, org_id="org-default", cluster_name="FP", issue_type="ImagePullBackOff",
                          namespace="prod", pod_name=POD, status="ACTIVE"))
        db.commit()
        assert _push(raw, cid, [_issue(NEW_POD, status="ImagePullBackOff")]).status_code == 200
        assert _status(db, cid).status == "COMPLETED"
    finally:
        _cleanup(db, cid)
        db.close()


@pytest.mark.parametrize("pod, regressed", [(POD, True), (NEW_POD, False)])
def test_a_per_pod_fix_only_regresses_on_its_own_pod(pod, regressed):
    db = SessionLocal()
    cid, raw = _ack_setup(db, "clear_finalizers")
    try:
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).update({"issue_type": "Terminating"})
        _completed(db, cid, seconds_ago=300)
        # Another pod of the same workload stuck deleting is that pod's problem, not this fix failing.
        assert _push(raw, cid, [_issue(pod, status="Terminating")]).status_code == 200
        assert _status(db, cid).status == ("REGRESSED" if regressed else "COMPLETED")
    finally:
        _cleanup(db, cid)
        db.close()


def _ack(raw, cid):
    return client.post(
        "/api/v1/telemetry/remediation-ack",
        headers={"X-Zelqora-Agent-Token": raw},
        json={"action_id": f"act-{cid}", "cluster_id": cid, "cluster_name": "FP", "pod_name": POD, "namespace": "prod",
              "action_type": "restart", "status": "COMPLETED", "verified": True, "rolled_back": False,
              "executed_command": "kubectl rollout restart deployment/checkout-api -n prod"},
    )


def test_a_resent_result_report_is_recorded_once(monkeypatch):
    feedback = []
    monkeypatch.setattr(telemetry_routes, "record_healing_feedback", lambda *a, **k: feedback.append(k))
    db = SessionLocal()
    cid, raw = _ack_setup(db, "restart")
    try:
        assert _ack(raw, cid).json()["status"] == "ACK_RECORDED"
        first = _status(db, cid)
        completed_at, details = first.completed_at, first.verification_details
        again = _ack(raw, cid).json()
        assert again["status"] == "ACK_DUPLICATE" and again["action_status"] == "COMPLETED"
        assert len(feedback) == 1  # the outcome counts once
        act = _status(db, cid)
        assert (act.completed_at, act.verification_details) == (completed_at, details)
        # Nor does a late resend turn a fix whose error came back into a success again.
        act.status = "REGRESSED"
        db.commit()
        assert _ack(raw, cid).json()["status"] == "ACK_DUPLICATE"
        assert _status(db, cid).status == "REGRESSED"
    finally:
        _cleanup(db, cid)
        db.close()


def test_a_late_report_still_replaces_the_unconfirmed_timeout():
    db = SessionLocal()
    cid, raw = _ack_setup(db, "restart")
    try:
        act = _status(db, cid)
        act.status = "UNVERIFIED"
        act.verification_details = "The agent didn't report a result within 10 minutes, so the fix wasn't confirmed."
        db.commit()
        assert _ack(raw, cid).json()["status"] == "ACK_RECORDED"
        assert _status(db, cid).status == "COMPLETED"
    finally:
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
    purge_clusters(db, cid)


def test_a_fix_that_regressed_is_not_repeated_automatically():
    db = SessionLocal()
    cid = _cluster(db)
    try:
        _past_action(db, cid, "restart", "REGRESSED", hours_ago=1)
        ai = _queue(db, cid, "restart", "ai")
        assert ai["status"] == "BLOCKED_BY_POLICY" and "This fix (Restart) already ran on this workload and the error came back" in ai["reason"]
        # A person can still choose to run it, and the AI can still try a different fix.
        assert _queue(db, cid, "restart", "human")["queued"] is True
    finally:
        _drop(db, cid)
        db.close()


def test_a_per_pod_fix_that_regressed_is_only_held_back_for_that_pod():
    db = SessionLocal()
    cid = _cluster(db)
    try:
        _past_action(db, cid, "clear_finalizers", "REGRESSED", hours_ago=1)
        assert _queue(db, cid, "clear_finalizers", "ai", pod=NEW_POD)["status"] == "PENDING_APPROVAL"
        db.query(RemediationActionDB).filter(
            RemediationActionDB.cluster_id == cid, RemediationActionDB.status == "PENDING_APPROVAL"
        ).delete()
        db.commit()
        assert _queue(db, cid, "clear_finalizers", "ai", pod=POD)["status"] == "BLOCKED_BY_POLICY"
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
