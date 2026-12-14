"""QA round 4 (QA-020): an editor that stays open while someone else saves the runbook must not silently overwrite
that save. The editor sends the version it opened; a save based on an older version is refused with 409. The field
is optional, so clients that don't send it keep saving as before."""

from app.db.database import SessionLocal
from app.db.models import RunbookDB
from tests.test_v4_item20a_runbooks import RESTART_CHECK, _runbook, client


def _put(rb: dict, steps, **extra):
    return client.put(f"/api/v1/runbooks/{rb['id']}", json={"name": rb["name"], "steps": steps, **extra})


def _stored(rb: dict) -> RunbookDB:
    with SessionLocal() as db:
        return db.get(RunbookDB, rb["id"])


def test_a_save_based_on_an_older_version_is_refused_and_changes_nothing():
    rb = _runbook()
    assert _put(rb, [{"type": "rollback"}], version=1).json()["version"] == 2  # someone else's save

    stale = _put(rb, [{"type": "delete_pod"}], version=1)  # this editor still shows version 1

    assert stale.status_code == 409
    assert "since you opened it (it is now version 2)" in stale.json()["detail"]
    stored = _stored(rb)
    assert stored.version == 2 and '"rollback"' in stored.steps_json


def test_a_save_based_on_the_current_version_is_kept():
    rb = _runbook()
    saved = _put(rb, [{"type": "rollback"}], version=1)
    assert saved.status_code == 200 and saved.json()["version"] == 2
    assert _put(rb, RESTART_CHECK, version=2).json()["version"] == 3


def test_a_client_that_sends_no_version_still_saves():
    rb = _runbook()
    assert _put(rb, [{"type": "rollback"}]).json()["version"] == 2


def test_a_version_below_one_is_refused():
    rb = _runbook()
    assert _put(rb, [{"type": "rollback"}], version=0).status_code == 422
    assert _stored(rb).version == 1
