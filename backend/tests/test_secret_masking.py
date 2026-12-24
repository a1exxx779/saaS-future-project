"""Masking of secrets in the log lines the agent sends and in what an AI provider receives."""

import asyncio
import time
from unittest.mock import MagicMock

import pytest

from app.agent.push_agent import redact_sensitive_strings
from app.services import observability_context_service
from app.services.ai_diagnosis import build_user_prompt
from app.services.fix_planner import plan_fix

JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.dozjgNryP4J3jVmNHl0w5N"


@pytest.mark.parametrize(
    "line, secrets",
    [
        ("password=hunter2", ["hunter2"]),
        ("DB_PASSWORD: hunter2", ["hunter2"]),
        ('{"level":"info","password":"hunter2","user":"ana"}', ["hunter2"]),
        ('{"password": "two words, here", "n": 1}', ["two", "words", "here"]),
        (r'{"password":"with \"quote\" inside"}', ["with", "quote", "inside"]),
        (r'{"log":"{\"password\":\"hunter2 x\",\"a\":1}"}', ["hunter2", " x"]),
        ("{'token': 'abc123'}", ["abc123"]),
        ('{"api_key" => "abc123"}', ["abc123"]),
        ('password="first second', ["first", "second"]),
        ("AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG", ["wJalrXUtnFEMI", "K7MDENG"]),
        ("secretAccessKey: wJalrXUtnFEMI", ["wJalrXUtnFEMI"]),
        ("DJANGO_SECRET_KEY=abc123", ["abc123"]),
        ("DefaultEndpointsProtocol=https;AccountKey=abc123==;x=1", ["abc123"]),
        ("using key AKIAIOSFODNN7EXAMPLE", ["AKIAIOSFODNN7EXAMPLE"]),
        ("dial postgres://app:hunter2@db:5432/shop failed", ["hunter2"]),
        ("redis://:hunter2@cache:6379", ["hunter2"]),
        ("mongodb+srv://app:p@ss@cluster0/x", ["p@ss"]),
        ("app:hunter2@tcp(db:3306)/shop", ["hunter2"]),
        ("Authorization: Bearer abc.def", ["abc.def"]),
        ("Authorization: Basic dXNlcjpwYXNz", ["dXNlcjpwYXNz"]),
        ('{"Authorization":"Basic dXNlcjpwYXNz"}', ["dXNlcjpwYXNz"]),
        ("token: Bearer abc.def", ["abc.def"]),
        ("Set-Cookie: sid=abc123; Path=/; other=def456", ["abc123", "def456"]),
        (f"got {JWT} from the client", [JWT[:30], JWT[-20:]]),
        ("clone with ghp_abcdefghijklmnopqrstuvwxyz0123", ["ghp_abc"]),
        ("starting: app --db-password hunter2 --port 80", ["hunter2"]),
        ("GET https://x.blob.core.windows.net/a?sv=1&sig=abc%2B1&x=2", ["abc%2B1"]),
        ("-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nabcd\n-----END RSA PRIVATE KEY-----\nready", ["MIIEow", "abcd"]),
        ("-----BEGIN PRIVATE KEY-----\nMIIEow", ["MIIEow"]),
    ],
)
def test_secrets_are_masked(line, secrets):
    masked = redact_sensitive_strings(line)
    for secret in secrets:
        assert secret not in masked, masked
    assert "***REDACTED***" in masked
    assert redact_sensitive_strings(masked) == masked  # masking twice changes nothing: some lines pass here twice


def test_what_is_around_a_secret_stays():
    assert redact_sensitive_strings("dial postgres://app:hunter2@db:5432/shop: connection refused") == (
        "dial postgres://app:***REDACTED***@db:5432/shop: connection refused"
    )
    assert redact_sensitive_strings('{"level":"error","password": "hunter2","msg":"no route to host"}') == (
        '{"level":"error","password": "***REDACTED***","msg":"no route to host"}'
    )
    assert redact_sensitive_strings("a\n-----BEGIN PRIVATE KEY-----\nx\n-----END PRIVATE KEY-----\nready").endswith("\nready")


@pytest.mark.parametrize(
    "line",
    [
        'MountVolume.SetUp failed for volume "db-secret" : secret "db-secret" not found',
        'secret "db-credentials" not found',
        'configmap "auth" not found',
        "password authentication failed for user \"app\"",
        "FATAL: Basic authentication is not enabled",
        "java.lang.OutOfMemoryError: Java heap space",
        "GET http://api:8080/users?email=ana@acme.test 500",
        "connect to redis://cache:6379: connection refused",
        "2026-12-24T10:00:00Z ERROR [main] exit code 137",
        "panic: runtime error: invalid memory address",
        "Unhandled exception: tokenizer failed at line 3",
    ],
)
def test_the_cause_of_a_failure_is_not_masked(line):
    assert redact_sensitive_strings(line) == line


def test_masking_a_large_log_is_quick():
    """The agent reads whole lines, however long, so no pattern may slow down more than the text grows."""
    for text in ("a" * 200_000, "://" * 60_000, 'password"' * 25_000, "eyJ" * 60_000, "\\" * 200_000, 'password=\\"' + "\\" * 100_000, "-eyJabcdefgh" * 15_000, ":a" * 100_000, "-token" * 30_000):
        started = time.perf_counter()
        redact_sensitive_strings(text)
        assert time.perf_counter() - started < 2, text[:12]


def test_loki_lines_are_masked_before_anything_uses_them(monkeypatch):
    monkeypatch.setattr(observability_context_service, "validate_outbound_url", lambda url, **_: url)
    monkeypatch.setattr("app.core.egress.validate_outbound_url", lambda url, **_: url)
    values = [
        ["1", '{"msg":"start","password":"hunter2"}'],
        ["2", "-----BEGIN PRIVATE KEY-----"],
        ["3", "MIIEow"],
        ["4", "-----END PRIVATE KEY-----"],
        ["5", "OutOfMemoryError: heap"],
    ]

    class _Http:
        def __init__(self, *_, **__):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def get(self, *_, **__):
            return MagicMock(status_code=200, json=lambda: {"data": {"result": [{"values": values}]}})

    result = asyncio.run(
        observability_context_service.query_loki_pod_logs(loki_url="https://loki.example.com", client_cls=_Http)
    )
    text = "\n".join(result["lines"])
    assert "hunter2" not in text and "MIIEow" not in text
    assert result["lines"][-1] == "OutOfMemoryError: heap"
    assert result["line_count"] == len(result["lines"])


def test_the_ai_never_receives_a_secret_an_older_agent_missed():
    prompt = build_user_prompt(
        "api-1",
        "shop",
        "CrashLoopBackOff",
        message='exit 1: {"token":"from-message"}',
        log_tail='{"password":"from-log"}\nconnect ECONNREFUSED 10.0.0.5:5432',
        recent_events=["Unhealthy: probe said secret_key=from-event"],
        observability_context={"prompt_block": "Loki:\npostgres://a:from-loki@db/x"},
    )
    for secret in ("from-message", "from-log", "from-event", "from-loki"):
        assert secret not in prompt
    assert "ECONNREFUSED 10.0.0.5:5432" in prompt


def test_a_silent_agent_is_looked_for_where_the_chart_installs_it():
    plan = plan_fix({"pod_name": "outbound-daemon", "namespace": "zelqora-agent", "status": "HeartbeatLost"})
    assert plan["command"] == "kubectl get pods -n zelqora-system"
