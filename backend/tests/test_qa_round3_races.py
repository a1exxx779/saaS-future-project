"""QA round 3: the remaining read-then-insert paths.

- Opening an incident: a push, the analysis worker and alert webhooks read a pod's active incident, then open one if
  there is none. Two at once opened two incidents for one pod, and each sent an alert.
- Linking a runbook to an error type: "one runbook per error type" was checked, then saved.
- Editing a runbook: two edits saved at once were both recorded as the same new version, the second replacing the
  first without a trace.

The insert races are serialized with a PostgreSQL advisory lock, so their tests use two threads and run on PostgreSQL
only; the edit is a conditional write on the version and is replayed deterministically on any database.
"""

import hashlib
import threading
import uuid

import pytest
from fastapi import HTTPException

from app.api import telemetry_routes as tr
from app.db.database import SessionLocal, engine
from app.db.models import AuditLogDB, IncidentDB, RunbookDB, UserDB
from app.services import runbooks
from app.services import webhook_integration_service as webhooks
from tests import test_v4_item19a_dry_run as dry_run_tests
from tests.db_cleanup import ensure_orgs, purge_clusters

ORG = "org-qa-round3"
NS = "shop"
POD = "web-7d9f8b6c5d-abcde"
STEPS = [{"type": "restart"}, {"type": "wait", "seconds": 5}, {"type": "check_healthy"}]
postgres_only = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="Serialized with a PostgreSQL advisory lock; SQLite (development) is not.",
)
_registered: list[str] = []


@pytest.fixture(autouse=True)
def _cleanup():
    with SessionLocal() as db:
        ensure_orgs(db, ORG)
    yield
    with SessionLocal() as db:
        purge_clusters(db, *_registered)
        db.query(RunbookDB).filter(RunbookDB.org_id == ORG).delete()
        db.commit()
    _registered.clear()


def _admin() -> UserDB:
    return UserDB(id=f"usr-r3-{uuid.uuid4().hex[:6]}", email=f"r3-{uuid.uuid4().hex[:6]}@zelqora.io", org_id=ORG,
                  role="admin")


def _register_cluster() -> dict:
    cluster = dry_run_tests._register_cluster(agent_version="1.11.0")
    _registered.append(cluster["id"])
    return cluster


def _both_at_once(monkeypatch, module, name: str, calls) -> tuple[list, list]:
    """Runs `calls` in two threads that both pause in `module.name` until the other gets there too (or 3 s pass).

    Unserialized, both get there having read nothing, and both insert. Serialized, the second waits for the first one's
    commit before its read: the first waits alone until the timeout, and the second then finds what it inserted.
    """
    both_read = threading.Barrier(2, timeout=3)
    original = getattr(module, name)

    def paused(*args, **kwargs):
        result = original(*args, **kwargs)
        try:
            both_read.wait()
        except threading.BrokenBarrierError:
            pass
        return result

    monkeypatch.setattr(module, name, paused)
    results, errors = [], []

    def run(call):
        try:
            results.append(call())
        except Exception as exc:  # collected: a thread's exception would otherwise be lost
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(call,)) for call in calls]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return results, errors


# --- Incidents -----------------------------------------------------------------------------------------------------


@postgres_only
def test_two_pushes_reporting_a_new_failing_pod_at_once_open_one_incident(monkeypatch):
    cluster = _register_cluster()
    token_hash = hashlib.sha256(cluster["token"].encode()).hexdigest()
    payload = tr.TelemetryPushPayload(
        cluster_id=cluster["id"], cluster_name="r3", agent_version="1.11.0", problematic_pods_count=1,
        issues=[{"pod_name": POD, "namespace": NS, "status": "CrashLoopBackOff", "restart_count": 4}],
    )

    def push():
        with SessionLocal() as db:
            return tr._ingest_telemetry_db_sync(db, payload, cluster["id"], token_hash, False)

    results, errors = _both_at_once(monkeypatch, tr, "alert_for_incident", [push, push])

    assert not errors, errors
    assert len(results) == 2
    with SessionLocal() as db:
        active = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster["id"], IncidentDB.pod_name == POD,
                                             IncidentDB.status == "ACTIVE").count()
    assert active == 1
    assert sum(len(r[5]) for r in results) == 1  # one alert sent, not one per push


@postgres_only
def test_two_alert_webhooks_for_a_new_failing_pod_at_once_open_one_incident(monkeypatch):
    cluster = _register_cluster()
    user = UserDB(id="usr-r3-alerts", email="r3-alerts@zelqora.io", org_id=cluster["org"], role="operator")

    def alert():
        with SessionLocal() as db:
            created, _resolved, _acked = webhooks.sync_external_alert_incident(
                db, user=user, source_name="Alertmanager", cluster_id=cluster["id"], pod_name=POD, namespace=NS,
                issue_type="KubePodCrashLooping", severity="CRITICAL", summary="crash looping", action="firing",
                now_iso=tr.datetime.now(tr.timezone.utc).isoformat(),
            )
            db.commit()
            return created

    # Paused between the read and the insert (the new incident's timestamp is taken there).
    results, errors = _both_at_once(monkeypatch, webhooks, "utc_now_str", [alert, alert])

    assert not errors, errors
    assert sorted(len(created) for created in results) == [0, 1]
    with SessionLocal() as db:
        active = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster["id"], IncidentDB.pod_name == POD,
                                             IncidentDB.status == "ACTIVE").count()
    assert active == 1


# --- Runbooks ------------------------------------------------------------------------------------------------------


def _create(name: str, triggers=None) -> dict:
    with SessionLocal() as db:
        return runbooks.create_runbook_service(db, user=_admin(), name=name, description=None, steps=STEPS,
                                               triggers=triggers or [])


@postgres_only
def test_two_admins_linking_one_error_type_at_once_link_one_runbook(monkeypatch):
    names = [f"rb-{uuid.uuid4().hex[:6]}", f"rb-{uuid.uuid4().hex[:6]}"]
    results, errors = _both_at_once(
        monkeypatch, runbooks, "_check_triggers_free", [lambda n=n: _create(n, ["oom_killed"]) for n in names]
    )

    assert len(results) == 1, (results, errors)
    assert [getattr(e, "status_code", e) for e in errors] == [409]
    with SessionLocal() as db:
        linked = [rb for rb in db.query(RunbookDB).filter(RunbookDB.org_id == ORG)
                  if "oom_killed" in runbooks.parse_triggers(rb.triggers_json)]
    assert len(linked) == 1


def test_of_two_edits_of_a_runbook_saved_at_once_the_second_is_refused():
    rb = _create(f"rb-{uuid.uuid4().hex[:6]}")
    late = SessionLocal()
    try:
        seen = late.query(RunbookDB).filter(RunbookDB.id == rb["id"]).one()  # the second edit has read version 1...
        assert seen.version == 1
        with SessionLocal() as db:  # ...when the first one is saved
            runbooks.update_runbook_service(db, runbook_id=rb["id"], user=_admin(), name=rb["name"],
                                            description="first edit", steps=STEPS)
        with pytest.raises(HTTPException) as exc:
            runbooks.update_runbook_service(late, runbook_id=rb["id"], user=_admin(), name=rb["name"],
                                            description="second edit", steps=STEPS)
        assert exc.value.status_code == 409
        assert "changed by someone else" in exc.value.detail
    finally:
        late.close()
    with SessionLocal() as db:
        row = db.query(RunbookDB).filter(RunbookDB.id == rb["id"]).one()
        assert (row.version, row.description) == (2, "first edit")
        updates = db.query(AuditLogDB).filter(AuditLogDB.action == "RUNBOOK_UPDATE", AuditLogDB.target == rb["id"]).count()
    assert updates == 1  # only the edit that was saved is recorded


def test_an_edit_still_refuses_a_name_another_runbook_has():
    taken = _create(f"rb-{uuid.uuid4().hex[:6]}")
    rb = _create(f"rb-{uuid.uuid4().hex[:6]}")
    with SessionLocal() as db, pytest.raises(HTTPException) as exc:
        runbooks.update_runbook_service(db, runbook_id=rb["id"], user=_admin(), name=taken["name"], description=None,
                                        steps=STEPS)
    assert exc.value.status_code == 409 and "already exists" in exc.value.detail
    with SessionLocal() as db:
        assert db.query(RunbookDB).filter(RunbookDB.id == rb["id"]).one().version == 1
