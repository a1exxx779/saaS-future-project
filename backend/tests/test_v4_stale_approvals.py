"""Issue #75, item 26 part B: a waiting fix whose error went away, whose Deployment moved on, or that waited too long
is EXPIRED and never handed to the agent."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB
from app.main import app
from app.services import remediation_policy
from app.services.stale_fixes import target_revision_for

client = TestClient(app)

POD = "web-7d9f8b6c5d-abcde"
OTHER_POD = "web-7d9f8b6c5d-fghij"
NS = "shop"


def _ago(**delta) -> datetime:
    return datetime.now(timezone.utc) - timedelta(**delta)


@pytest.fixture
def cluster():
    reg = client.post("/api/v1/clusters", json={"name": f"stale-{uuid.uuid4().hex[:6]}", "is_mock": True})
    assert reg.status_code == 200
    data = reg.json()
    with SessionLocal() as db:
        org_id = db.query(ClusterDB).filter(ClusterDB.id == data["cluster_id"]).first().org_id
    return {"id": data["cluster_id"], "token": data["agent_token"], "org": org_id}


def _action(cluster, status, action="restart", pod=POD, queued=None, revision=None, approved_at=None) -> str:
    act_id = f"act-test-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(
            RemediationActionDB(
                id=act_id,
                cluster_id=cluster["id"],
                org_id=cluster["org"],
                action_type=action,
                pod_name=pod,
                namespace=NS,
                status=status,
                target_revision=revision,
                queued_at=queued or _ago(minutes=5),
                approved_at=approved_at,
            )
        )
        db.commit()
    return act_id


def _incident(cluster, pod=POD, created=None):
    with SessionLocal() as db:
        db.add(
            IncidentDB(
                cluster_id=cluster["id"],
                org_id=cluster["org"],
                cluster_name="stale",
                issue_type="CrashLoopBackOff",
                namespace=NS,
                pod_name=pod,
                severity="CRITICAL",
                message="boom",
                status="ACTIVE",
                created_at=created or _ago(minutes=6),
            )
        )
        db.commit()


def _issue(pod=POD, revision="3"):
    return {"pod_name": pod, "namespace": NS, "status": "CrashLoopBackOff", "message": "boom", "restart_count": 4, "deployment_revision": revision}


def _push(cluster, issues, deployments=None) -> dict:
    payload = {"cluster_id": cluster["id"], "cluster_name": "stale", "problematic_pods_count": len(issues), "issues": issues}
    if deployments is not None:
        payload["deployments"] = deployments
    res = client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": cluster["token"]})
    assert res.status_code == 200, res.text
    return res.json()


def _status(act_id) -> tuple[str, str]:
    with SessionLocal() as db:
        act = db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).first()
        return act.status, act.verification_details or ""


def _dispatched(result, act_id) -> bool:
    return any(a["action_id"] == act_id for a in result["pending_actions"])


# --- The error went away ------------------------------------------------------------------------------------


def test_an_approval_expires_when_its_error_goes_away(cluster):
    _incident(cluster)
    act_id = _action(cluster, "PENDING_APPROVAL")
    _push(cluster, [])  # the pod is healthy again: its incident resolves
    status, details = _status(act_id)
    assert status == "EXPIRED"
    assert "went away" in details
    with SessionLocal() as db:
        events = db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster["id"], IncidentEventDB.event_type == "EXPIRED").all()
        assert len(events) == 1 and act_id in events[0].details


def test_an_approved_fix_is_not_dispatched_once_its_error_went_away(cluster):
    _incident(cluster)
    act_id = _action(cluster, "PENDING", approved_at=_ago(minutes=1))
    result = _push(cluster, [])
    assert not _dispatched(result, act_id)
    assert _status(act_id)[0] == "EXPIRED"


def test_a_fix_stays_while_its_error_is_there(cluster):
    _incident(cluster)
    act_id = _action(cluster, "PENDING_APPROVAL")
    _push(cluster, [_issue()])
    assert _status(act_id)[0] == "PENDING_APPROVAL"


def test_a_workload_fix_stays_while_another_pod_of_the_workload_fails(cluster):
    _incident(cluster)
    act_id = _action(cluster, "PENDING_APPROVAL")
    _push(cluster, [_issue(pod=OTHER_POD)])  # the first pod was replaced; its replacement fails too
    assert _status(act_id)[0] == "PENDING_APPROVAL"


def test_a_per_pod_fix_expires_when_that_pod_recovers_even_if_another_fails(cluster):
    _incident(cluster)
    act_id = _action(cluster, "PENDING_APPROVAL", action="clear_finalizers")
    _push(cluster, [_issue(pod=OTHER_POD)])
    assert _status(act_id)[0] == "EXPIRED"


def test_a_fix_someone_asked_for_without_an_incident_is_dispatched(cluster):
    act_id = _action(cluster, "PENDING")  # a person asked to restart a healthy workload
    result = _push(cluster, [])
    assert _dispatched(result, act_id)
    assert _status(act_id)[0] == "DISPATCHED"


# --- The Deployment moved on ----------------------------------------------------------------------------------


def _deployments(revision):
    return [{"name": "web", "namespace": NS, "revision": revision}, {"name": "api", "namespace": NS, "revision": "9"}]


def test_a_rollback_is_not_run_on_a_newer_release(cluster):
    _incident(cluster)
    act_id = _action(cluster, "PENDING", action="rollback", revision="3", approved_at=_ago(minutes=1))
    result = _push(cluster, [_issue(revision="4")], deployments=_deployments("4"))
    assert not _dispatched(result, act_id)
    status, details = _status(act_id)
    assert status == "EXPIRED"
    assert "revision 3 to 4" in details and "undone the newer release" in details


def test_a_fix_on_the_same_revision_is_dispatched(cluster):
    _incident(cluster)
    act_id = _action(cluster, "PENDING", action="rollback", revision="3", approved_at=_ago(minutes=1))
    result = _push(cluster, [_issue()], deployments=_deployments("3"))
    assert _dispatched(result, act_id)


def test_without_reported_deployments_the_revision_is_not_judged(cluster):
    _incident(cluster)
    act_id = _action(cluster, "PENDING", action="rollback", revision="3", approved_at=_ago(minutes=1))
    assert _dispatched(_push(cluster, [_issue()]), act_id)  # an older agent, or kubectl couldn't list them


def test_per_pod_fixes_are_not_bound_to_a_revision(cluster):
    _incident(cluster)
    act_id = _action(cluster, "PENDING", action="delete", revision="3", approved_at=_ago(minutes=1))
    assert _dispatched(_push(cluster, [_issue()], deployments=_deployments("4")), act_id)


# --- It waited too long ----------------------------------------------------------------------------------------


def test_an_approval_expires_after_24_hours(cluster):
    _incident(cluster, created=_ago(hours=26))
    act_id = _action(cluster, "PENDING_APPROVAL", queued=_ago(hours=25))
    _push(cluster, [_issue()])
    status, details = _status(act_id)
    assert status == "EXPIRED" and "more than 24 hours for approval" in details


def test_the_expiry_is_configurable(cluster, monkeypatch):
    monkeypatch.setenv("APPROVAL_EXPIRY_HOURS", "48")
    _incident(cluster, created=_ago(hours=26))
    act_id = _action(cluster, "PENDING_APPROVAL", queued=_ago(hours=25))
    _push(cluster, [_issue()])
    assert _status(act_id)[0] == "PENDING_APPROVAL"


def test_an_approval_restarts_the_clock(cluster):
    _incident(cluster, created=_ago(hours=31))
    act_id = _action(cluster, "PENDING", queued=_ago(hours=30), approved_at=_ago(minutes=2))
    assert _dispatched(_push(cluster, [_issue()]), act_id)


# --- Approving --------------------------------------------------------------------------------------------------


def test_approving_a_stale_fix_says_why_and_expires_it(cluster):
    _incident(cluster, created=_ago(hours=26))
    act_id = _action(cluster, "PENDING_APPROVAL", queued=_ago(hours=25))
    res = client.post(f"/api/v1/remediations/{act_id}/approve")
    assert res.status_code == 409
    assert "more than 24 hours" in res.json()["detail"]
    assert _status(act_id)[0] == "EXPIRED"
    with SessionLocal() as db:
        audit = db.query(AuditLogDB).filter(AuditLogDB.action == "REMEDIATION_APPROVE", AuditLogDB.details.contains(act_id)).all()
        assert [a.result for a in audit] == ["EXPIRED"]
    # Filtered by status: the unfiltered list is the organization's latest 50 fixes, and this one was queued 25 hours
    # ago in an organization the whole suite shares.
    listed = client.get("/api/v1/remediations/approvals", params={"status": "EXPIRED"}).json()["approvals"]
    assert any(a["action_id"] == act_id and a["status"] == "EXPIRED" for a in listed)


def test_approving_a_fix_whose_deployment_moved_on_is_refused(cluster):
    _incident(cluster)
    _push(cluster, [_issue(revision="4")], deployments=_deployments("4"))  # stored telemetry: revision 4
    act_id = _action(cluster, "PENDING_APPROVAL", action="rollback", revision="3")
    res = client.post(f"/api/v1/remediations/{act_id}/approve")
    assert res.status_code == 409 and "revision 3 to 4" in res.json()["detail"]


def test_approving_a_current_fix_works(cluster):
    _incident(cluster)
    _push(cluster, [_issue()], deployments=_deployments("3"))  # an agent reports this cluster: it runs the fix
    act_id = _action(cluster, "PENDING_APPROVAL", action="rollback", revision="3")
    assert client.post(f"/api/v1/remediations/{act_id}/approve").status_code == 200
    assert _status(act_id)[0] == "PENDING"


# --- The revision is recorded when a fix is proposed -------------------------------------------------------------


def test_a_proposed_fix_records_the_failing_revision(cluster, monkeypatch):
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda org_id: {"enabled": True, "auto_heal": True})
    issue = {**_issue(revision="7"), "status": "ImagePullBackOff", "message": "Back-off pulling image web:bad"}
    _push(cluster, [issue], deployments=_deployments("7"))
    with SessionLocal() as db:
        acts = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster["id"]).all()
    assert [(a.action_type, a.target_revision) for a in acts] == [("rollback", "7")]


def test_target_revision_for():
    deployments = _deployments("5")
    assert target_revision_for("rollback", NS, POD, "6", deployments) == "6"  # the issue's own revision wins
    assert target_revision_for("restart", NS, POD, None, deployments) == "5"
    assert target_revision_for("rolling_restart", NS, POD, None, deployments) == "5"  # an alias of restart
    assert target_revision_for("restart", NS, "lonely-pod", None, deployments) is None
    assert target_revision_for("restart", NS, POD, None, None) is None
    assert target_revision_for("delete", NS, POD, "6", deployments) is None
    assert target_revision_for("clear_finalizers", NS, POD, "6", deployments) is None


@pytest.mark.parametrize("hours, configured", [(24, None), (6, "6"), (24, "soon")])
def test_a_waiting_fix_says_until_when_it_can_run(monkeypatch, hours, configured):
    """Issue #243, item 6: the page says what happens if nobody decides."""
    if configured:
        monkeypatch.setenv("APPROVAL_EXPIRY_HOURS", configured)
    else:
        monkeypatch.delenv("APPROVAL_EXPIRY_HOURS", raising=False)
    # An organization of its own: the list holds 50 fixes, and other tests leave theirs in the shared one.
    monkeypatch.setattr(app, "dependency_overrides", {})
    email = f"expiry-{uuid.uuid4().hex[:8]}@example.com"
    signed_up = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "SecurePass123!", "full_name": "A", "organization_name": email}
    )
    assert signed_up.status_code == 200, signed_up.text
    headers = {"Authorization": f"Bearer {signed_up.json()['access_token']}"}
    reg = client.post("/api/v1/clusters", json={"name": "expiry", "is_mock": True}, headers=headers).json()
    cluster = {"id": reg["cluster_id"], "org": signed_up.json()["user"]["org_id"]}
    queued = _ago(hours=2).replace(microsecond=0)
    waiting = _action(cluster, "PENDING_APPROVAL", queued=queued)
    others = [_action(cluster, status, pod=OTHER_POD, queued=queued) for status in ("REJECTED", "COMPLETED", "PULL_REQUEST")]
    listed = {fix["action_id"]: fix for fix in client.get("/api/v1/remediations/approvals", headers=headers).json()["approvals"]}
    assert set(listed) == {waiting, *others}
    assert datetime.fromisoformat(listed[waiting]["expires_at"].replace("Z", "+00:00")) == queued + timedelta(hours=hours)
    assert [listed[other]["expires_at"] for other in others] == [None] * 3
