"""Export of the audit log to Splunk or a signed webhook (roadmap item 22, part A).

Requests go to an in-process receiver (httpx.MockTransport) through the code that builds and sends the real ones; only
the egress client, which refuses anything that isn't a public address, is replaced.
"""

import asyncio
import hashlib
import hmac
import json
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.time_utils import parse_utc_datetime, utc_now
from app.db.audit_guard import audit_maintenance_window
from app.db.database import SessionLocal
from app.db.models import AuditExportDB, AuditLogDB, UserDB
from app.main import app
from app.services import audit_export
from app.services.audit import record_audit_event
from app.services.poller import ClusterPollerService
from tests.db_cleanup import ensure_orgs

client = TestClient(app)
BASE = "/api/v1/audit-logs/exports"
TOKEN = "11111111-2222-3333-4444-SECRETTOKEN"
WEBHOOK = "https://siem.example.com/ingest/path-secret-9876"


class FakeReceiver:
    """What the customer runs: keeps every request and answers as told."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.answers: list = []  # one per request, then 200s

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0) if self.answers else httpx.Response(200, json={"text": "Success", "code": 0})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def events(self) -> list[dict]:
        """Every event received, in order, whatever the kind of receiver."""
        out = []
        for request in self.requests:
            if "Authorization" in request.headers:
                out += [json.loads(line)["event"] for line in request.content.decode().splitlines()]
            else:
                out += json.loads(request.content)["events"]
        return out


@pytest.fixture
def receiver(monkeypatch):
    fake = FakeReceiver()

    @asynccontextmanager
    async def _client(url, *, timeout):
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake), timeout=timeout) as http:
            yield http

    monkeypatch.setattr(audit_export, "safe_async_http_client", _client)
    return fake


@pytest.fixture
def org():
    """A new organization per test: audit entries can't be deleted, so a shared one would carry others' entries."""
    org_id = f"org-exp-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        ensure_orgs(db, org_id)
    yield org_id
    with SessionLocal() as db:
        db.query(AuditExportDB).delete(synchronize_session=False)
        db.commit()


@pytest.fixture
def as_user():
    previous = dict(app.dependency_overrides)

    def _set(org_id, role="admin"):
        app.dependency_overrides[require_current_user] = lambda: UserDB(
            id=f"usr-{role}", email=f"{role}@example.com", hashed_password="x", role=role, org_id=org_id
        )

    yield _set
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)


def _create(expect=201, **body):
    defaults = {"name": "SIEM", "kind": "webhook", "url": WEBHOOK}
    if body.get("kind") == "splunk":
        defaults |= {"url": "https://splunk.example.com:8088", "splunk_token": TOKEN}
    res = client.post(BASE, json=defaults | body)
    assert res.status_code == expect, res.text
    return res.json()


def _log(org_id, *actions, details=None):
    with SessionLocal() as db:
        for action in actions:
            assert record_audit_event(db, action=action, org_id=org_id, actor_email="a@example.com", details=details)


def _row(export_id) -> AuditExportDB:
    with SessionLocal() as db:
        return db.get(AuditExportDB, export_id)


def _change(export_id, **values):
    with SessionLocal() as db:
        db.query(AuditExportDB).filter(AuditExportDB.id == export_id).update(values)
        db.commit()


def _pass():
    return asyncio.run(audit_export.export_pending_audit_events())


def _actions(receiver):
    return [e["action"] for e in receiver.events()]


# --- settings ----------------------------------------------------------------------------------------------------


def test_secrets_are_encrypted_and_never_returned_or_audited(org, as_user):
    as_user(org)
    splunk = _create(kind="splunk", splunk_index="security")
    hook = _create(name="hook")
    assert splunk["url_hint"] == "splunk.example.com:8088" and splunk["splunk_index"] == "security"
    assert "signing_secret" not in splunk
    secret = hook.pop("signing_secret")
    shown = json.dumps([splunk, hook, client.get(BASE).json()])
    with SessionLocal() as db:
        shown += json.dumps([a.details for a in db.query(AuditLogDB).filter(AuditLogDB.org_id == org).all()])
    for private in (TOKEN, secret, "path-secret"):
        assert private not in shown
    row = _row(splunk["id"])
    assert TOKEN not in row.secret_enc and decrypt_secret(row.secret_enc) == TOKEN
    assert decrypt_secret(row.url_enc) == "https://splunk.example.com:8088/services/collector/event"


@pytest.mark.parametrize("role", ["viewer", "operator"])
def test_only_admins_see_or_change_exports(org, as_user, role):
    as_user(org)
    export_id = _create()["id"]
    as_user(org, role)
    for res in (
        client.get(BASE),
        client.post(BASE, json={"name": "x", "kind": "webhook", "url": WEBHOOK}),
        client.put(f"{BASE}/{export_id}", json={"name": "x"}),
        client.delete(f"{BASE}/{export_id}"),
        client.post(f"{BASE}/{export_id}/test"),
    ):
        assert res.status_code == 403


def test_another_organization_cannot_see_or_touch_an_export(org, as_user, receiver):
    as_user(org)
    export_id = _create()["id"]
    as_user("org-beta")
    assert client.get(BASE).json() == {"exports": []}
    for res in (
        client.put(f"{BASE}/{export_id}", json={"name": "taken"}),
        client.delete(f"{BASE}/{export_id}"),
        client.post(f"{BASE}/{export_id}/test"),
    ):
        assert res.status_code == 404
    assert receiver.requests == [] and _row(export_id).name == "SIEM"


@pytest.mark.parametrize(
    "body,fragment",
    [
        ({"url": ""}, "required"),
        ({"url": "http://siem.example.com/x"}, "https"),
        ({"url": "https://127.0.0.1/x"}, "blocked"),
        ({"url": "https://169.254.169.254/latest/meta-data"}, "blocked"),
        ({"url": "https://user:pw@siem.example.com/x"}, "user name"),
        ({"kind": "splunk", "splunk_token": ""}, "token"),
        ({"kind": "splunk", "url": "https://splunk.example.com/en-US/app"}, "Event Collector"),
        ({"kind": "splunk", "url": "https://splunk.example.com/?token=x"}, "Event Collector"),
    ],
)
def test_settings_are_checked_when_saved(org, as_user, body, fragment):
    as_user(org)
    assert fragment in _create(expect=400, **body)["detail"]


@pytest.mark.parametrize("body", [{"name": "  "}, {"kind": "syslog"}, {"splunk_token": "a\r\nX-Other: b"}, {"splunk_index": "No Spaces"}])
def test_malformed_settings_are_refused(org, as_user, body):
    as_user(org)
    _create(expect=422, **({"kind": "splunk"} | body))


def test_an_organization_has_a_limited_number_of_exports(org, as_user):
    as_user(org)
    for _ in range(audit_export.MAX_EXPORTS_PER_ORG):
        _create()
    assert "at most" in _create(expect=400)["detail"]


def test_the_splunk_token_is_not_sent_to_a_new_address_without_entering_it_again(org, as_user):
    as_user(org)
    export_id = _create(kind="splunk")["id"]
    moved = {"name": "SIEM", "url": "https://elsewhere.example.com"}
    res = client.put(f"{BASE}/{export_id}", json=moved)
    assert res.status_code == 400 and "token again" in res.json()["detail"]
    assert _row(export_id).url_hint == "splunk.example.com:8088"
    # The same address, or a new one with the token, is fine.
    assert client.put(f"{BASE}/{export_id}", json={"name": "SIEM", "url": "https://splunk.example.com:8088/"}).status_code == 200
    assert client.put(f"{BASE}/{export_id}", json=moved | {"splunk_token": "new-token"}).json()["url_hint"] == "elsewhere.example.com"
    assert decrypt_secret(_row(export_id).secret_enc) == "new-token"


# --- delivery ----------------------------------------------------------------------------------------------------


def test_a_webhook_gets_signed_events_that_prove_the_chain(org, as_user, receiver):
    as_user(org)
    _log(org, "FIRST", "SECOND", details="naïve | ünïcode")
    secret = _create(start="beginning")["signing_secret"]
    assert _pass() == {"sent": 3, "failed": 0}

    (request,) = receiver.requests
    signed = request.headers["X-Zelqora-Timestamp"].encode() + b"." + request.content
    assert request.headers["X-Zelqora-Signature"] == "sha256=" + hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    body = json.loads(request.content)
    assert body["type"] == "zelqora.audit" and body["org_id"] == org
    assert [e["action"] for e in body["events"]] == ["FIRST", "SECOND", "AUDIT_EXPORT_CREATED"]
    # The receiver can check its copy with nothing but the events, the way README "Audit log export (SIEM)" describes.
    fields = ("id", "org_id", "actor_id", "actor_email", "action", "target", "result", "ip_address", "details", "created_at", "prev_hash")
    previous = "GENESIS"
    for event in body["events"]:
        hashed = json.dumps(["zelqora-audit-v2", *(event[f] or "" for f in fields)], ensure_ascii=False, separators=(",", ":"))
        assert event["entry_hash"] == "v2:" + hashlib.sha256(hashed.encode("utf-8")).hexdigest()
        assert event["prev_hash"] == previous
        previous = event["entry_hash"]


def test_splunk_gets_one_json_object_per_event(org, as_user, receiver):
    as_user(org)
    _create(kind="splunk", splunk_index="security")
    _log(org, "SOMETHING")
    _pass()
    (request,) = receiver.requests
    assert str(request.url) == "https://splunk.example.com:8088/services/collector/event"
    assert request.headers["Authorization"] == f"Splunk {TOKEN}"
    first, second = [json.loads(line) for line in request.content.decode().splitlines()]
    assert first["event"]["action"] == "AUDIT_EXPORT_CREATED" and second["event"]["action"] == "SOMETHING"
    assert second["index"] == "security" and second["sourcetype"] == "zelqora:audit"
    assert second["time"] == pytest.approx(parse_utc_datetime(second["event"]["created_at"]).timestamp(), abs=0.001)


def test_an_export_starts_now_by_default_and_sends_each_entry_once(org, as_user, receiver):
    as_user(org)
    _log(org, "OLD")
    created = _create()
    assert created["pending"] == 1
    _pass()
    assert _pass() == {"sent": 0, "failed": 0}
    _log(org, "NEW")
    _pass()
    assert _actions(receiver) == ["AUDIT_EXPORT_CREATED", "NEW"]
    (shown,) = client.get(BASE).json()["exports"]
    assert shown["pending"] == 0 and shown["last_success_at"] and shown["last_error"] is None


def test_entries_are_sent_in_the_chains_order_whatever_their_times(org, as_user, receiver):
    as_user(org)
    _create()
    _log(org, "A")
    # Written by a process whose clock is an hour behind: next in the chain, older by its time.
    with patch("app.services.audit.utc_now", lambda: utc_now() - timedelta(hours=1)):
        _log(org, "B")
    _log(org, "C")
    _pass()
    assert _actions(receiver) == ["AUDIT_EXPORT_CREATED", "A", "B", "C"]


def test_a_long_backlog_goes_out_in_batches_limited_by_count_and_size(org, as_user, receiver, monkeypatch):
    as_user(org)
    monkeypatch.setattr(audit_export, "BATCH_EVENTS", 3)
    monkeypatch.setattr(audit_export, "BATCHES_PER_PASS", 2)
    _create()
    names = [f"E{i}" for i in range(9)]
    _log(org, *names)
    assert [_pass()["sent"], _pass()["sent"]] == [6, 4]
    assert _actions(receiver) == ["AUDIT_EXPORT_CREATED", *names]

    receiver.requests.clear()
    monkeypatch.setattr(audit_export, "BATCH_BYTES", 10)  # smaller than any entry: still one at a time
    _log(org, "BIG1", "BIG2")
    _pass()
    assert [len(json.loads(r.content)["events"]) for r in receiver.requests] == [1, 1]


# --- failures ----------------------------------------------------------------------------------------------------


def test_an_outage_delays_entries_and_loses_none(org, as_user, receiver):
    as_user(org)
    export_id = _create()["id"]
    receiver.answers = [httpx.Response(503), httpx.ConnectError("refused"), httpx.ReadTimeout("slow")]
    waits, errors = [], []
    for _ in range(3):
        assert _pass() == {"sent": 0, "failed": 1}
        assert _pass() == {"sent": 0, "failed": 0}  # waits before trying again
        row = _row(export_id)
        waits.append(round((row.next_attempt_at - row.last_attempt_at).total_seconds()))
        errors.append(row.last_error)
        _change(export_id, next_attempt_at=utc_now() - timedelta(seconds=1))
        _log(org, f"DURING{len(waits)}")
    assert waits == [30, 60, 120]
    assert "HTTP 503" in errors[0] and "can't be reached" in errors[1] and "didn't answer" in errors[2]
    receiver.requests.clear()
    assert _pass() == {"sent": 4, "failed": 0}
    assert _actions(receiver) == ["AUDIT_EXPORT_CREATED", "DURING1", "DURING2", "DURING3"]
    row = _row(export_id)
    assert row.failures == 0 and row.next_attempt_at is None and row.last_error is None


def test_the_delay_between_attempts_is_at_most_an_hour(org, as_user, receiver):
    as_user(org)
    export_id = _create()["id"]
    _change(export_id, failures=5000)
    receiver.answers = [httpx.Response(500)]
    _pass()
    row = _row(export_id)
    assert (row.next_attempt_at - row.last_attempt_at).total_seconds() == audit_export.RETRY_MAX_SECONDS


def test_splunks_reason_is_shown_without_the_token(org, as_user, receiver):
    as_user(org)
    export_id = _create(kind="splunk")["id"]
    receiver.answers = [httpx.Response(403, json={"text": "Invalid token", "code": 4})]
    _pass()
    assert _row(export_id).last_error == "Splunk answered HTTP 403: Invalid token."


def test_request_urls_and_tokens_stay_out_of_the_log(org, as_user, receiver, caplog):
    """httpx logs each request's URL at INFO, and a webhook's URL is a secret. The app turns that off at startup."""
    caplog.set_level("DEBUG")
    as_user(org)
    _create()
    _create(name="splunk", kind="splunk")
    receiver.answers = [httpx.Response(403), httpx.Response(403)]
    assert _pass()["failed"] == 2
    assert "path-secret" not in caplog.text and TOKEN not in caplog.text
    assert "The webhook answered HTTP 403" in caplog.text and "Splunk answered HTTP 403" in caplog.text


def test_a_receiver_that_never_finishes_answering_is_cut_off(org, as_user, monkeypatch):
    @asynccontextmanager
    async def _stuck(url, *, timeout):
        async def handler(request):
            await asyncio.sleep(30)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            yield http

    monkeypatch.setattr(audit_export, "safe_async_http_client", _stuck)
    monkeypatch.setattr(audit_export, "REQUEST_SECONDS", 0.05)
    as_user(org)
    export_id = _create()["id"]
    assert _pass() == {"sent": 0, "failed": 1}
    assert "didn't answer" in _row(export_id).last_error


def test_an_address_that_became_private_is_not_called(org, as_user):
    as_user(org)
    export_id = _create()["id"]
    _change(export_id, url_enc=encrypt_secret("https://169.254.169.254/x"))
    assert _pass() == {"sent": 0, "failed": 1}
    assert "blocked" in _row(export_id).last_error


def test_one_failing_export_does_not_hold_up_another(org, as_user, receiver):
    as_user(org)
    bad = _create(name="bad", kind="splunk")["id"]
    _create(name="good")
    _change(bad, url_enc="enc:made-with-another-key")
    counts = _pass()
    assert counts["failed"] == 1 and counts["sent"] == 1
    assert "can't be read" in _row(bad).last_error


def test_a_batch_two_workers_sent_moves_the_cursor_once(org, as_user):
    as_user(org)
    export_id = _create()["id"]
    mine = audit_export.next_batch(export_id)
    theirs = audit_export.next_batch(export_id)
    assert audit_export.record_result(export_id, theirs, None)
    _log(org, "LATER")
    assert audit_export.record_result(export_id, audit_export.next_batch(export_id), None)
    at = _row(export_id).cursor_hash
    assert not audit_export.record_result(export_id, mine, None)  # would have moved it back
    assert not audit_export.record_result(export_id, mine, "late failure")
    assert _row(export_id).cursor_hash == at and _row(export_id).last_error is None


def test_a_missing_last_entry_is_reported_instead_of_silently_sending_nothing(org, as_user, receiver):
    as_user(org)
    export_id = _create()["id"]
    _pass()
    last = _row(export_id).cursor_hash
    with SessionLocal() as db:
        with audit_maintenance_window(db, reason="test"):
            db.execute(AuditLogDB.__table__.delete().where(AuditLogDB.entry_hash == last))
    assert _pass() == {"sent": 0, "failed": 1}
    assert "no longer in the audit log" in _row(export_id).last_error


def test_a_paused_export_keeps_its_place(org, as_user, receiver):
    as_user(org)
    export_id = _create()["id"]
    _pass()
    assert client.put(f"{BASE}/{export_id}", json={"name": "SIEM", "enabled": False}).status_code == 200
    _log(org, "WHILE_PAUSED")
    assert _pass() == {"sent": 0, "failed": 0}
    client.put(f"{BASE}/{export_id}", json={"name": "SIEM", "enabled": True})
    _pass()
    assert _actions(receiver)[1:] == ["AUDIT_EXPORT_UPDATED", "WHILE_PAUSED", "AUDIT_EXPORT_UPDATED"]


def test_each_organization_gets_only_its_own_entries(org, as_user, receiver):
    as_user(org)
    _create()
    _log("org-beta", "NOT_YOURS")
    _pass()
    assert _actions(receiver) == ["AUDIT_EXPORT_CREATED"]


# --- test event and the worker's job -----------------------------------------------------------------------------


def test_the_test_event_reports_the_outcome_and_ends_the_wait(org, as_user, receiver):
    as_user(org)
    export_id = _create()["id"]
    receiver.answers = [httpx.Response(500), httpx.Response(500)]
    _pass()
    assert client.post(f"{BASE}/{export_id}/test").json() == {"delivered": False, "error": "The webhook answered HTTP 500."}
    assert _row(export_id).next_attempt_at is not None
    assert client.post(f"{BASE}/{export_id}/test").json() == {"delivered": True, "error": None}
    body = json.loads(receiver.requests[-1].content)
    assert body["type"] == "zelqora.audit.test" and body["events"][0]["action"] == "TEST"
    assert _row(export_id).next_attempt_at is None
    assert _pass()["sent"] == 3  # created, and the two tests themselves


def test_deleting_an_export_stops_it_and_keeps_the_log(org, as_user, receiver):
    as_user(org)
    export_id = _create()["id"]
    assert client.delete(f"{BASE}/{export_id}").json() == {"status": "deleted", "id": export_id}
    assert _pass() == {"sent": 0, "failed": 0} and receiver.requests == []
    with SessionLocal() as db:
        actions = [a for (a,) in db.query(AuditLogDB.action).filter(AuditLogDB.org_id == org)]
    assert sorted(actions) == ["AUDIT_EXPORT_CREATED", "AUDIT_EXPORT_DELETED"]


def test_the_workers_job_runs_a_pass_and_counts_failures(org, as_user, receiver, monkeypatch):
    from app.services import poller

    counted = []
    monkeypatch.setattr(poller.metrics_registry, "inc_error", counted.append)
    as_user(org)
    _create()
    service = ClusterPollerService()
    receiver.answers = [httpx.Response(500)]
    assert asyncio.run(service.audit_export_job()) == {"sent": 0, "failed": 1}
    assert counted == ["audit_export"]
    monkeypatch.setattr(service.export_lock, "try_acquire", lambda: False)
    assert asyncio.run(service.audit_export_job()) == {}
