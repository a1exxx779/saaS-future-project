"""Issue #75, item 17 part B: the audit chain at scale.

Appending an entry finds the newest one through indexes instead of loading the org's whole log. The chain check runs
from the org's signed checkpoint (its latest anchor) and re-hashes only the entries added since; it falls back to the
full check whenever something doesn't add up, `full=true` and the worker's daily check re-hash everything.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Query

from app.core.security import create_access_token, get_password_hash
from app.db.audit_guard import audit_maintenance_window, purge_audit_logs_for_orgs
from app.db.database import SessionLocal
from app.db.models import AuditChainCheckpointDB, AuditLogDB, UserDB
from app.main import app
from app.services import audit_anchor
from app.services.audit import compute_audit_entry_hash_v2, record_audit_event, verify_org_audit_chain
from app.services.audit_anchor import (
    build_audit_anchor,
    load_checkpoint,
    verify_all_audit_chains_full,
    verify_audit_chain,
)
from app.services.poller import ClusterPollerService
from tests.db_cleanup import ensure_orgs


@pytest.fixture
def org():
    org_id = f"org-17b-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        ensure_orgs(db, org_id)
    yield org_id
    with SessionLocal() as db:
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.query(UserDB).filter(UserDB.org_id == org_id).delete()
        db.commit()


def _record(db, org_id, n, start=0):
    rows = []
    for i in range(start, start + n):
        row = record_audit_event(db, action="TEST_EVENT", org_id=org_id, actor_id="tester", target=f"t-{i}")
        assert row is not None
        rows.append(row)
    return rows


def _tamper(db, sql, params):
    with audit_maintenance_window(db, reason="test: simulate owner-level tampering"):
        db.execute(text(sql), params)
    db.expire_all()


def _checkpoint_row(db, org_id):
    return db.query(AuditChainCheckpointDB).filter(AuditChainCheckpointDB.org_id == org_id).first()


# --------------------------------------------------------------------------- appending


def test_appending_doesnt_load_the_whole_log(org, monkeypatch):
    with SessionLocal() as db:
        _record(db, org, 5)

        def no_all(self):
            raise AssertionError("record_audit_event loaded a whole query result")

        monkeypatch.setattr(Query, "all", no_all)
        row = record_audit_event(db, action="TEST_EVENT", org_id=org, actor_id="tester", target="t-new")
        monkeypatch.undo()
        assert row is not None
        check = verify_org_audit_chain(db, org)
        assert check["valid"] is True and check["total_records"] == 6
        assert check["chain_head_hash"] == row.entry_hash


def test_appending_follows_the_chain_past_an_entry_with_an_earlier_time(org):
    """An entry written by a process whose clock is behind is the newest in the chain, not by time."""
    with SessionLocal() as db:
        (first,) = _record(db, org, 1)
        created_at = first.created_at - timedelta(minutes=2)
        entry_id = f"aud-{uuid.uuid4().hex[:10]}"
        skewed = AuditLogDB(
            id=entry_id,
            org_id=org,
            actor_id="tester",
            action="TEST_EVENT",
            target="skewed",
            result="SUCCESS",
            created_at=created_at,
            prev_hash=first.entry_hash,
            entry_hash=compute_audit_entry_hash_v2(
                entry_id=entry_id, org_id=org, actor_id="tester", actor_email=None, action="TEST_EVENT", target="skewed",
                result="SUCCESS", ip_address=None, details=None, created_at=created_at, prev_hash=first.entry_hash,
            ),
        )
        db.add(skewed)
        db.commit()
        nxt = record_audit_event(db, action="TEST_EVENT", org_id=org, actor_id="tester", target="after")
        assert nxt.prev_hash == skewed.entry_hash
        assert verify_org_audit_chain(db, org)["valid"] is True


# --------------------------------------------------------------------------- the check from the checkpoint


def test_without_a_checkpoint_the_check_is_full(org):
    with SessionLocal() as db:
        _record(db, org, 3)
        result = verify_audit_chain(db, org)
    assert (result["mode"], result["valid"], result["total_records"]) == ("full", True, 3)


def test_the_check_rehashes_only_what_was_added_since_the_checkpoint(org, monkeypatch):
    with SessionLocal() as db:
        _record(db, org, 20)
        anchor = build_audit_anchor(db, org)
        assert anchor["chain_valid"] and anchor["record_count"] == 20
        assert load_checkpoint(db, org)["head_hash"] == anchor["head_hash"]
        added = _record(db, org, 3, start=20)

        hashed = []
        real = audit_anchor.expected_hash_for_row
        monkeypatch.setattr(audit_anchor, "expected_hash_for_row", lambda row, org_id: hashed.append(row.id) or real(row, org_id))
        result = verify_audit_chain(db, org)
    assert result["mode"] == "incremental"
    assert result["valid"] is True
    assert (result["total_records"], result["verified_records"], result["checked_since_checkpoint"]) == (23, 23, 3)
    assert result["chain_head_hash"] == added[-1].entry_hash
    assert result["checkpoint"]["record_count"] == 20
    assert len(hashed) == 4  # the checkpoint's entry and the 3 added, not 23


def test_an_entry_added_since_the_checkpoint_and_edited_is_found(org):
    with SessionLocal() as db:
        _record(db, org, 4)
        build_audit_anchor(db, org)
        added = _record(db, org, 2, start=4)
        _tamper(db, "UPDATE audit_logs SET details = 'evil' WHERE id = :id", {"id": added[0].id})
        result = verify_audit_chain(db, org)
    assert result["valid"] is False
    assert (result["reason"], result["broken_at_id"]) == ("ENTRY_HASH_MISMATCH", added[0].id)


def test_an_old_entry_edited_without_rehashing_is_found_by_the_full_check(org):
    """The trade-off of checking from the checkpoint: an entry before it, edited without recomputing any hash, is found
    by the full check (`full=true`, the worker's daily check), not by the check from the checkpoint."""
    with SessionLocal() as db:
        rows = _record(db, org, 4)
        build_audit_anchor(db, org)
        _tamper(db, "UPDATE audit_logs SET details = 'evil' WHERE id = :id", {"id": rows[1].id})
        assert verify_audit_chain(db, org)["valid"] is True
        full = verify_audit_chain(db, org, full=True)
        assert (full["mode"], full["valid"], full["reason"]) == ("full", False, "ENTRY_HASH_MISMATCH")
        assert verify_all_audit_chains_full(db).count(org) == 1


def test_an_entry_deleted_before_the_checkpoint_is_found(org):
    with SessionLocal() as db:
        rows = _record(db, org, 5)
        build_audit_anchor(db, org)
        _tamper(db, "DELETE FROM audit_logs WHERE id = :id", {"id": rows[1].id})
        result = verify_audit_chain(db, org)
    assert result["valid"] is False
    assert result["reason"] == "CHAIN_LINK_BROKEN"


def test_an_entry_inserted_before_the_checkpoint_is_found(org):
    with SessionLocal() as db:
        rows = _record(db, org, 3)
        build_audit_anchor(db, org)
        # A forged entry, hashed correctly, dated before the checkpoint and linked to nothing in the chain (a link to an
        # entry already followed is refused by uq_audit_org_prev_hash): the org has one entry more than the checkpoint.
        created_at = rows[0].created_at
        entry_id = f"aud-{uuid.uuid4().hex[:10]}"
        dangling = "v2:" + "1" * 64
        forged_hash = compute_audit_entry_hash_v2(
            entry_id=entry_id, org_id=org, actor_id=None, actor_email=None, action="FORGED", target=None,
            result="SUCCESS", ip_address=None, details=None, created_at=created_at, prev_hash=dangling,
        )
        _tamper(
            db,
            "INSERT INTO audit_logs (id, org_id, action, result, prev_hash, entry_hash, created_at) "
            "VALUES (:i, :o, 'FORGED', 'SUCCESS', :p, :h, :c)",
            {"i": entry_id, "o": org, "p": dangling, "h": forged_hash, "c": created_at.isoformat()},
        )
        result = verify_audit_chain(db, org)
    assert result["valid"] is False
    assert (result["reason"], result["broken_at_id"]) == ("CHAIN_LINK_BROKEN", entry_id)


def test_the_newest_entries_cut_off_past_the_checkpoint_are_found(org):
    """A chain cut back before the checkpoint still links up, so the full check alone accepts it; the signed checkpoint
    shows its last entry is gone."""
    with SessionLocal() as db:
        ids = [r.id for r in _record(db, org, 4)]
        build_audit_anchor(db, org)
        _tamper(db, "DELETE FROM audit_logs WHERE id IN (:a, :b)", {"a": ids[2], "b": ids[3]})
        assert verify_org_audit_chain(db, org)["valid"] is True
        result = verify_audit_chain(db, org)
    assert result["valid"] is False
    assert (result["reason"], result["broken_at_id"]) == ("CHECKPOINT_HEAD_MISSING", ids[3])


def test_an_altered_checkpoint_is_ignored(org, caplog):
    with SessionLocal() as db:
        _record(db, org, 3)
        build_audit_anchor(db, org)
        row = _checkpoint_row(db, org)
        forged = json.loads(row.anchor_json)
        forged["record_count"] = 99
        row.anchor_json = json.dumps(forged)
        db.commit()
        with caplog.at_level("ERROR", logger="zelqora.audit.anchor"):
            assert load_checkpoint(db, org) is None
            result = verify_audit_chain(db, org)
    assert "AUDIT_CHECKPOINT_INVALID" in caplog.text
    assert (result["mode"], result["valid"]) == ("full", True)


def test_a_checkpoint_signed_with_another_key_is_ignored(org, monkeypatch):
    with SessionLocal() as db:
        _record(db, org, 3)
        monkeypatch.setenv("AUDIT_ANCHOR_KEY", "old-anchor-key-for-the-test")
        build_audit_anchor(db, org)
        monkeypatch.setenv("AUDIT_ANCHOR_KEY", "new-anchor-key-for-the-test")
        assert load_checkpoint(db, org) is None
        assert verify_audit_chain(db, org)["mode"] == "full"


def test_a_broken_chain_leaves_the_previous_checkpoint(org):
    with SessionLocal() as db:
        rows = _record(db, org, 3)
        first = build_audit_anchor(db, org)
        _tamper(db, "UPDATE audit_logs SET details = 'evil' WHERE id = :id", {"id": rows[0].id})
        broken = build_audit_anchor(db, org, full=True)
        assert broken["chain_valid"] is False
        assert load_checkpoint(db, org)["head_hash"] == first["head_hash"]


def test_the_maintenance_purge_removes_the_checkpoint(org):
    with SessionLocal() as db:
        _record(db, org, 2)
        build_audit_anchor(db, org)
        assert _checkpoint_row(db, org) is not None
        purge_audit_logs_for_orgs(db, [org], reason="test: purge")
        assert _checkpoint_row(db, org) is None


# --------------------------------------------------------------------------- the API and the worker


def _admin_token(org_id):
    with SessionLocal() as db:
        user_id = f"usr-{uuid.uuid4().hex[:8]}"
        db.add(UserDB(id=user_id, email=f"{user_id}@zelqora.test", hashed_password=get_password_hash("TestPass123!"), full_name="17b", org_id=org_id, role="admin"))
        db.commit()
    return create_access_token({"sub": user_id, "email": f"{user_id}@zelqora.test", "org_id": org_id, "role": "admin"})


def test_the_verify_endpoint_checks_from_the_checkpoint_unless_full(org):
    token = _admin_token(org)
    with SessionLocal() as db:
        _record(db, org, 3)
        build_audit_anchor(db, org)
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {token}"}
            quick = client.get("/api/v1/audit-logs/verify", headers=headers).json()
            full = client.get("/api/v1/audit-logs/verify?full=true", headers=headers).json()
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
    assert (quick["mode"], quick["valid"], quick["total_records"]) == ("incremental", True, 3)
    assert (full["mode"], full["valid"], full["total_records"]) == ("full", True, 3)
    assert quick["chain_head_hash"] == full["chain_head_hash"]


def test_the_worker_runs_the_full_check_daily(monkeypatch):
    monkeypatch.delenv("AUDIT_FULL_VERIFY_HOURS", raising=False)
    poller = ClusterPollerService(poll_interval_seconds=60)

    async def scheduled():
        poller.start()
        try:
            return poller.scheduler.get_job("audit_full_verify").trigger.interval.total_seconds()
        finally:
            poller.stop()

    assert asyncio.run(scheduled()) == 24 * 3600


def test_the_worker_counts_broken_chains(org, monkeypatch):
    from app.core.observability import metrics_registry

    monkeypatch.setattr("app.services.poller.verify_all_audit_chains_full", lambda db: [org])
    before = metrics_registry._background_errors["audit_chain_broken"]
    assert asyncio.run(ClusterPollerService(poll_interval_seconds=60).audit_full_verify_job()) == [org]
    assert metrics_registry._background_errors["audit_chain_broken"] == before + 1


@pytest.mark.parametrize(("raw", "expected"), [("", 24), ("6", 6), ("0", 24), ("soon", 24)])
def test_the_full_check_interval_setting(monkeypatch, raw, expected):
    monkeypatch.setenv("AUDIT_FULL_VERIFY_HOURS", raw)
    assert audit_anchor.audit_full_verify_hours() == expected
