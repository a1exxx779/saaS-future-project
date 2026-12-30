"""v5 item 9, part B: ZELQORA tells its operators about its own problems, and the setup has no default password."""

from __future__ import annotations

import asyncio
import os
import re
import time
from pathlib import Path

import pytest
import yaml
from starlette.testclient import TestClient

from app import runtime
from app.core.observability import MetricsRegistry
from app.core.secret_policy import check_database_password
from app.core.website import STRICT_TRANSPORT_SECURITY
from app.main import app
from app.services import server_watch
from app.services.server_watch import CHECK_SECONDS, HOUR, Problem, ServerWatch
from tests.test_new_organization_invites import operator  # noqa: F401
from tests.test_render_single_service import site  # noqa: F401
from tests.test_v4_item31_email_verification import client, org, smtp  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
ME = "ana@operator.test"


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def metrics(monkeypatch):
    """Counters of its own, so what other tests counted doesn't matter."""
    registry = MetricsRegistry()
    registry.inc_poller_run("success")
    monkeypatch.setattr(server_watch, "metrics_registry", registry)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("BACKUP_STATUS_FILE", raising=False)
    return registry


@pytest.fixture
def told(monkeypatch, smtp):  # noqa: F811
    monkeypatch.setenv("OPERATOR_EMAILS", ME)
    monkeypatch.setenv("SAML_SP_BASE_URL", "https://zelqora.test")
    return lambda: [(m["Subject"], m.get_content()) for m in smtp.to(ME)]


@pytest.fixture
def watched(monkeypatch, clock):
    """A watch whose problems the test decides: `watched.now("a")` checks while problem a is there."""
    watcher = ServerWatch("all", clock)

    def check(*keys: str, after: float = CHECK_SECONDS) -> None:
        clock.now += after
        monkeypatch.setattr(watcher, "find_problems", lambda: [Problem(k, f"Problem {k}.") for k in keys])
        watcher.check()

    return check


# --- telling it -------------------------------------------------------------------------------------------------------


def test_a_lasting_problem_is_told_once_and_again_when_it_is_over(watched, told):
    watched("a")
    assert told() == []  # may be a restart
    watched("a")
    [(subject, text)] = told()
    assert subject == "ZELQORA has a problem" and "- Problem a." in text and "https://zelqora.test" in text
    watched("a")
    assert len(told()) == 1
    watched()
    assert len(told()) == 2 and told()[1][0].startswith("Solved") and "- Problem a." in told()[1][1]
    watched()
    assert len(told()) == 2


def test_a_short_interruption_is_not_told(watched, told):
    for keys in (("a",), (), ("a",), ("b",), ("a",)):
        watched(*keys)
    assert told() == []


def test_it_is_repeated_every_day_and_a_new_problem_is_told_by_itself(watched, told):
    watched("a")
    watched("a")
    watched("a", after=23 * HOUR)
    assert len(told()) == 1
    watched("a", "b", after=2 * HOUR)
    assert len(told()) == 2  # the daily one
    watched("a", "b")
    assert len(told()) == 3 and "Problem b." in told()[2][1] and "Problem a." not in told()[2][1]


def test_one_that_comes_and_goes_is_told_at_most_every_hour(watched, told):
    for keys in (("a",), ("a",), (), ("a",), ("a",), ("a",)):
        watched(*keys)
    assert [s for s, _ in told()].count("ZELQORA has a problem") == 1
    watched("a", after=HOUR)
    assert [s for s, _ in told()].count("ZELQORA has a problem") == 2


def test_an_email_that_was_not_taken_is_sent_at_the_next_check(watched, told, monkeypatch):
    real = server_watch.send_email
    monkeypatch.setattr(server_watch, "send_email", lambda *a: (False, "SMTP: down"))
    watched("a")
    watched("a")
    monkeypatch.setattr(server_watch, "send_email", real)
    watched("a")
    assert len(told()) == 1


def test_without_operators_it_is_only_logged(watched, smtp, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setenv("OPERATOR_EMAILS", "")
    watched("a")
    watched("a")
    watched("a")
    assert not smtp.inbox
    assert [r.message for r in caplog.records if "SERVER_PROBLEM" in r.message] == ["SERVER_PROBLEM Problem a."]


# --- what is wrong ----------------------------------------------------------------------------------------------------


def _keys(watcher):
    return [p.key for p in watcher.find_problems()]


def test_a_healthy_server_has_no_problems(metrics, clock):
    assert _keys(ServerWatch("all", clock)) == []


def test_the_database(metrics, clock, monkeypatch):
    from sqlalchemy import create_engine

    monkeypatch.setattr(server_watch, "engine", create_engine("sqlite:////no/such/folder/x.db"))
    assert _keys(ServerWatch("worker", clock)) == ["database"]
    assert _keys(ServerWatch("api", clock)) == []  # one email for one problem


def test_the_age_of_the_last_backup(metrics, clock, monkeypatch, tmp_path):
    file = tmp_path / "last-backup"
    monkeypatch.setenv("BACKUP_STATUS_FILE", str(file))
    watcher = ServerWatch("worker", clock)
    assert _keys(watcher) == ["backup"]
    file.touch()
    assert _keys(watcher) == []
    os.utime(file, (time.time() - 27 * HOUR,) * 2)
    assert _keys(watcher) == ["backup"]


class FakeRedis(dict):
    down = False

    def __enter__(self):
        if self.down:
            raise ConnectionError("down")
        return self

    def __exit__(self, *_):
        return False

    def exists(self, key):
        return key in self

    def set(self, key, value, ex):
        self[key] = ex


def test_redis_and_a_missing_worker(metrics, clock, monkeypatch):
    redis = FakeRedis()
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setattr(server_watch, "_redis", lambda: redis)
    api, worker = ServerWatch("api", clock), ServerWatch("worker", clock)
    assert _keys(api) == ["worker"]
    assert _keys(worker) == [] and _keys(api) == []
    assert redis[server_watch.WORKER_KEY] > 2 * CHECK_SECONDS  # one late check is no stopped worker
    redis.down = True
    assert _keys(worker) == ["redis"] and _keys(api) == []


def test_jobs_that_fail_or_stand_still(metrics, clock, monkeypatch):
    watcher = ServerWatch("worker", clock)
    metrics.inc_error("metrics_purge")
    metrics.inc_error("audit_export")  # the customer's own system, which the Audit Log page shows
    assert _keys(watcher) == ["job:metrics_purge"]
    now = time.monotonic()
    monkeypatch.setattr("app.core.observability.time.monotonic", lambda: now + 11 * 60)
    assert _keys(watcher) == ["poller", "job:metrics_purge"]
    metrics.inc_poller_run("error")
    assert "poller" in _keys(watcher)
    metrics.inc_poller_run("skipped_not_leader")
    assert _keys(watcher) == ["job:metrics_purge"]
    monkeypatch.setattr("app.core.observability.time.monotonic", lambda: now + 10 * HOUR)
    metrics.inc_poller_run("success")
    assert _keys(watcher) == []


def test_a_poll_that_never_happened(metrics, clock, monkeypatch):
    monkeypatch.setattr(server_watch, "metrics_registry", MetricsRegistry())
    watcher = ServerWatch("worker", clock)
    assert _keys(watcher) == []
    clock.now += 11 * 60
    assert _keys(watcher) == ["poller"]


def test_the_servers_own_errors_in_the_last_hour(metrics, clock):
    metrics.inc_http_request("GET", "/api/v1/old", 500, 0.1)
    watcher = ServerWatch("api", clock)
    for _ in range(4):
        metrics.inc_http_request("GET", "/api/v1/clusters", 500, 0.1)
        metrics.inc_http_request("GET", "/readyz", 503, 0.1)
    assert _keys(watcher) == []
    clock.now += CHECK_SECONDS
    metrics.inc_http_request("POST", "/api/v1/things/{id}", 500, 0.1)
    [problem] = watcher.find_problems()
    assert problem.key == "errors" and "GET /api/v1/clusters, POST /api/v1/things/{id}." in problem.text and "old" not in problem.text
    assert _keys(ServerWatch("worker", clock)) == []
    clock.now += HOUR - 2 * CHECK_SECONDS
    assert _keys(watcher) == ["errors"]
    clock.now += 3 * CHECK_SECONDS
    assert _keys(watcher) == []


def test_it_runs_with_the_process_and_survives_its_own_failure(monkeypatch):
    checks = []

    def check(self):
        checks.append(self.role)
        raise RuntimeError("broken")

    monkeypatch.setattr(ServerWatch, "check", check)
    monkeypatch.setattr(server_watch, "CHECK_SECONDS", 0.01)
    with TestClient(app):
        deadline = time.time() + 10
        while len(checks) < 3 and time.time() < deadline:
            time.sleep(0.01)
    assert checks[:3] == ["all"] * 3
    stopped = len(checks)
    time.sleep(0.1)
    assert len(checks) == stopped and runtime._watching is None


def test_production_says_when_nobody_is_told(monkeypatch, caplog):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("OPERATOR_EMAILS", "")
    monkeypatch.setattr(ServerWatch, "check", lambda self: None)

    async def once():
        task = asyncio.create_task(server_watch.watch("api"))
        await asyncio.sleep(0.05)
        task.cancel()

    asyncio.run(once())
    assert "Nobody is emailed about problems of this server" in caplog.text


# --- the operator's test email ----------------------------------------------------------------------------------------

URL = "/api/v1/operator/server-alerts"


def test_the_operator_can_try_it(client, smtp, operator):  # noqa: F811
    assert client.get(URL, headers=operator.h).json() == {"emails": sorted([operator.admin, "somebody@else.test"]), "can_send": True}
    assert client.post(f"{URL}/test", headers=operator.h).status_code == 200
    [message] = smtp.inbox
    assert operator.admin in message["To"] and "somebody@else.test" in message["To"]
    assert "Nothing is wrong" in message.get_content()


def test_a_test_email_that_fails_says_why(client, operator, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SMTP_HOST", "")
    assert client.get(URL, headers=operator.h).json()["can_send"] is False
    answer = client.post(f"{URL}/test", headers=operator.h)
    assert answer.status_code == 502 and "SMTP" in answer.json()["detail"]


def test_nobody_else_may(client, smtp, operator, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OPERATOR_EMAILS", "somebody@else.test")
    assert client.get(URL, headers=operator.h).status_code == 403
    assert client.post(f"{URL}/test", headers=operator.h).status_code == 403
    assert client.post(f"{URL}/test").status_code == 401
    assert not smtp.inbox


# --- the setup --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("password", ["postgres_secret", "replace-with-strong-postgres-password", "Changeme1", "postgres%5Fsecret"])
def test_a_default_database_password_is_refused(password):
    with pytest.raises(RuntimeError, match="default password"):
        check_database_password(f"postgresql://postgres:{password}@postgres:5432/k8s_pulse")


@pytest.mark.parametrize("url", ["postgresql://u:ab%40%5B12@db/x", "postgresql://u@db/x", "sqlite:///./x.db", "postgresql://postgres_secret:other@db/x"])
def test_other_databases_are_accepted(url):
    check_database_password(url)


def test_it_is_refused_outside_development_only(monkeypatch):
    monkeypatch.setattr(runtime, "DATABASE_URL", "postgresql://postgres:postgres_secret@db/x")
    monkeypatch.setattr(runtime, "init_db", lambda: None)
    monkeypatch.setattr(runtime, "check_schema_current", lambda engine: None)
    monkeypatch.setenv("ENVIRONMENT", "development")
    runtime.prepare_database()
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="default password"):
        runtime.prepare_database()


def test_only_the_web_server_is_reachable_and_nothing_has_a_default_password():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    ports = {name: service["ports"] for name, service in compose["services"].items() if service.get("ports")}
    assert ports == {"backend": ["127.0.0.1:8000:8000"], "frontend": ["${WEB_PORT:-3000}:8080"]}
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "postgres_secret" not in text and text.count("${DB_PASSWORD") == text.count("${DB_PASSWORD:?") == 3
    # The worker sees when the last backup was made, and never the backups.
    worker, backup = compose["services"]["worker"], compose["services"]["backup"]
    assert worker["volumes"] == ["backup_status:/backup-status:ro"] and "backup_status:/backup-status" in backup["volumes"]
    assert worker["environment"]["BACKUP_STATUS_FILE"] == backup["environment"]["BACKUP_STATUS_FILE"]


def test_browsers_keep_to_https_once_they_used_it(site):  # noqa: F811
    assert "strict-transport-security" not in site.get("/").headers
    site.base_url = "https://zelqora.example"
    for path in ("/", "/api/v1/things", "/api/v1/nothing"):
        assert site.get(path).headers["strict-transport-security"] == STRICT_TRANSPORT_SECURITY
    nginx = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert re.search(r"map \$http_x_forwarded_proto \$strict_transport_security \{\s*default '';\s*https\s+'([^']+)';", nginx)[1] == STRICT_TRANSPORT_SECURITY
    assert "add_header Strict-Transport-Security $strict_transport_security always;" in nginx
