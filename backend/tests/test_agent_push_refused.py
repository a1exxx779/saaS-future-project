"""Agent 1.15.0: its log says why the server refused a report, and what to do about it."""

import io
import json
import logging
import urllib.error

import pytest

from app.agent import push_agent as pa

URL = "https://z.example.com"
GOOD = "zq_live_" + "a" * 32
REFUSED = "Security violation: Invalid or revoked agent token for cluster 'c-1'."


def refusal(code: int, body: bytes, reason: str = "Forbidden") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(f"{URL}/api/v1/telemetry/push", code, reason, {}, io.BytesIO(body))


def detail(value) -> bytes:
    return json.dumps({"detail": value}).encode()


def test_the_servers_reason_is_shown_with_what_to_do():
    text = pa.describe_push_error(refusal(403, detail(REFUSED)))
    assert text.startswith(f"HTTP 403: {REFUSED}")
    assert "Agent and token" in text and "start the agent with it" in text


@pytest.mark.parametrize(
    "exc, text",
    [
        # Refused for another reason: a new token wouldn't help.
        (refusal(403, detail("The plan's limit of clusters is reached.")), "HTTP 403: The plan's limit of clusters is reached."),
        (refusal(422, detail([{"loc": ["body", "cluster_name"], "msg": "Field required"}])), "HTTP 422: Field required"),
        (refusal(429, detail("Too many\nrequests"), "Too Many Requests"), "HTTP 429: Too many requests"),
        # A proxy's page, a body that isn't what the server writes, and none.
        (refusal(502, b"<html>Bad gateway</html>", "Bad Gateway"), "HTTP 502 Bad Gateway"),
        (refusal(500, b"[]", "Server Error"), "HTTP 500 Server Error"),
        (refusal(400, detail(["no"]), "Bad Request"), "HTTP 400 Bad Request"),
        (refusal(503, b"", ""), "HTTP 503"),
        (urllib.error.URLError("no route to host"), "<urlopen error no route to host>"),
    ],
)
def test_other_failures_keep_their_own_words(exc, text):
    assert pa.describe_push_error(exc) == text


def test_the_reason_is_short_and_shows_no_secret():
    text = pa.describe_push_error(refusal(400, detail("password=hunter2 " + "x" * 5000)))
    assert "hunter2" not in text and len(text) < 350


def run_main(monkeypatch, caplog, token: str, answer: Exception) -> str:
    """One round of the agent's loop, stopped with Ctrl+C while it waits for the next."""
    monkeypatch.setenv("CLUSTER_TOKEN", token)
    monkeypatch.setattr("sys.argv", ["agent", "--cluster", "prod", "--url", URL])
    monkeypatch.setattr(pa, "collect_cluster_telemetry", lambda name: {
        "cluster_name": name, "total_nodes": 1, "ready_nodes": 1, "total_pods": 1, "problematic_pods_count": 0, "issues": [],
    })
    sent = []

    def refuse(req, timeout=None):
        sent.append(req.get_header("X-zelqora-agent-token"))
        raise answer

    def stop(seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(pa.urllib.request, "urlopen", refuse)
    monkeypatch.setattr(pa.time, "sleep", stop)
    with caplog.at_level(logging.INFO):
        pa.main()
    assert sent == [token.strip()]
    return caplog.text


def test_the_log_says_why_a_report_was_refused(monkeypatch, caplog):
    log = run_main(monkeypatch, caplog, f" {GOOD}\n", refusal(403, detail(REFUSED)))
    assert f"Telemetry push failed: HTTP 403: {REFUSED}" in log
    assert "doesn't look like an agent token" not in log
    assert "Agent stopped by user." in log
    assert GOOD not in log


def test_something_else_than_a_token_is_noticed_at_the_start(monkeypatch, caplog):
    # The next line of a paste, taken as the answer to "Agent token:".
    pasted = "export ACTION_SIGNING_PUBLIC_KEYS=abc"
    log = run_main(monkeypatch, caplog, pasted, refusal(403, detail(REFUSED)))
    assert "CLUSTER_TOKEN doesn't look like an agent token: those start with zq_live_." in log
    assert pasted not in log


def test_a_fixes_result_that_was_refused_names_the_reason_too(monkeypatch, caplog):
    def refuse(req, timeout=None):
        raise refusal(403, detail(REFUSED))

    monkeypatch.setattr(pa.urllib.request, "urlopen", refuse)
    assert pa._post_remediation_ack(f"{URL}/api/v1/telemetry/push", {"action_id": "a-1"}, GOOD) is False
    assert f"a-1 to the server (HTTP 403: {REFUSED}" in caplog.text
