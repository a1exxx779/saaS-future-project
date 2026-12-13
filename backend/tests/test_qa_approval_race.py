"""QA: two decisions on one fix at once. Approve and reject read the fix, check it still waits for approval and then
write. A decision that read the fix before another one committed must not overwrite it: otherwise a fix already
approved, and possibly sent to the agent, is recorded as rejected while it runs, and the audit log shows both
decisions succeeding."""

import uuid

import pytest
from fastapi import HTTPException

from app.db.database import SessionLocal
from app.db.models import AuditLogDB, RemediationActionDB, UserDB
from app.services.remediation_policy import evaluate_and_queue_remediation
from app.services.remediation_service import approve_remediation_action_service, reject_remediation_action_service
from tests.test_v4_item19a_dry_run import NS, POD, _register_cluster


def _admin(org_id: str) -> UserDB:
    return UserDB(id=f"usr-race-{uuid.uuid4().hex[:6]}", email=f"race-{uuid.uuid4().hex[:6]}@zelqora.io",
                  org_id=org_id, role="admin")


def _waiting_fix() -> tuple[dict, str]:
    cluster = _register_cluster(agent_version="1.11.0")
    with SessionLocal() as db:
        res = evaluate_and_queue_remediation(db, cluster["id"], cluster["org"], POD, NS, "restart", reason="race",
                                             respect_ai_toggle=False)
        db.commit()
    assert res["status"] == "PENDING_APPROVAL", res
    return cluster, res["action_id"]


def _status(act_id: str) -> str:
    with SessionLocal() as db:
        return db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).one().status


def _read_first(act_id: str):
    """A session that has read the fix, as a request does before it decides. The row is returned with the session:
    the session holds what it loaded only while something references it."""
    db = SessionLocal()
    act = db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).one()
    assert act.status == "PENDING_APPROVAL"
    return db, act


@pytest.mark.parametrize(
    ("first", "second", "final"),
    [
        (approve_remediation_action_service, reject_remediation_action_service, "PENDING"),
        (reject_remediation_action_service, approve_remediation_action_service, "REJECTED"),
        (approve_remediation_action_service, approve_remediation_action_service, "PENDING"),
    ],
)
def test_of_two_decisions_at_once_the_first_to_commit_wins(first, second, final):
    cluster, act_id = _waiting_fix()
    late, _seen = _read_first(act_id)  # the second request has read the fix...
    try:
        with SessionLocal() as db:  # ...when the first one decides and commits
            first(db, action_id=act_id, user=_admin(cluster["org"]))
        with pytest.raises(HTTPException) as exc:
            second(late, action_id=act_id, user=_admin(cluster["org"]))
        assert exc.value.status_code == 409
    finally:
        late.close()
    assert _status(act_id) == final
    with SessionLocal() as db:
        decisions = db.query(AuditLogDB).filter(AuditLogDB.action.in_(("REMEDIATION_APPROVE", "REMEDIATION_REJECT")),
                                                AuditLogDB.details.contains(act_id)).all()
    assert len(decisions) == 1  # only the decision that took effect is recorded


def test_a_fix_already_sent_to_the_agent_is_never_marked_rejected():
    cluster, act_id = _waiting_fix()
    late, _seen = _read_first(act_id)
    try:
        with SessionLocal() as db:
            approve_remediation_action_service(db, action_id=act_id, user=_admin(cluster["org"]))
            db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).update({"status": "DISPATCHED"})
            db.commit()
        with pytest.raises(HTTPException) as exc:
            reject_remediation_action_service(late, action_id=act_id, user=_admin(cluster["org"]))
        assert exc.value.status_code == 409
    finally:
        late.close()
    assert _status(act_id) == "DISPATCHED"
