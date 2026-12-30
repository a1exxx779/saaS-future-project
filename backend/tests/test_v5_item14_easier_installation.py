"""Easier installation (v5 roadmap item 14): the agent behind a proxy, and runbooks to start from."""

from __future__ import annotations

import base64
import shutil
import subprocess
import threading
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.agent import push_agent
from app.api.telemetry_routes import UNREPORTED_ACTION_TIMEOUT_SECONDS
from app.main import app
from app.services.ready_made_runbooks import READY_MADE_RUNBOOKS
from app.services.remediation_policy import DEFAULT_ALLOWED_ACTIONS
from app.services.runbooks import TRIGGER_KINDS, _clean_text, normalize_steps, normalize_triggers, step_policy_actions, step_text

ROOT = Path(__file__).resolve().parents[2]
CHART = ROOT / "charts" / "zelqora-agent"
PROXY = "http://proxy.example.com:3128"


# --- the chart ----------------------------------------------------------------------------------------------------


def _render(*values: str) -> subprocess.CompletedProcess:
    helm = shutil.which("helm")
    if not helm:
        pytest.skip("helm isn't installed")
    sets = [arg for value in ("saasUrl=https://zelqora.example.com", "clusterToken=zq_live_test", *values) for arg in ("--set-string", value)]
    return subprocess.run([helm, "template", "zelqora-agent", str(CHART), *sets], capture_output=True, text=True, timeout=60)


def _env(*values: str) -> dict[str, dict]:
    res = _render(*values)
    assert res.returncode == 0, res.stderr
    deployment = next(d for d in yaml.safe_load_all(res.stdout) if d and d["kind"] == "Deployment")
    return {e["name"]: e for e in deployment["spec"]["template"]["spec"]["containers"][0]["env"]}


def test_without_a_proxy_the_agent_gets_no_proxy_settings():
    assert not [name for name in _env() if "PROXY" in name]


def test_a_proxy_is_used_for_zelqora_and_not_for_the_clusters_own_api():
    env = _env(f"proxyUrl={PROXY}")
    assert env["HTTPS_PROXY"]["value"] == env["HTTP_PROXY"]["value"] == PROXY
    # Kubernetes fills this in when it starts the container: the address kubectl uses in the cluster.
    assert env["NO_PROXY"]["value"] == "$(KUBERNETES_SERVICE_HOST)"


@pytest.mark.parametrize("key, expected", [(None, "proxy-url"), ("address", "address")])
def test_a_proxy_with_a_password_comes_from_a_secret(key, expected):
    env = _env("proxyUrlSecretName=corp-proxy", *([f"proxyUrlSecretKey={key}"] if key else []))
    for name in ("HTTPS_PROXY", "HTTP_PROXY"):
        assert env[name] == {"name": name, "valueFrom": {"secretKeyRef": {"name": "corp-proxy", "key": expected}}}
    assert env["NO_PROXY"]["value"] == "$(KUBERNETES_SERVICE_HOST)"


@pytest.mark.parametrize(
    "values, said",
    [
        (["proxyUrl=http://me:hunter2@proxy.example.com:3128"], "store the address with them in a Secret"),
        (["proxyUrl=https://proxy.example.com:3128"], "must look like http://proxy.example.com:3128"),
        (["proxyUrl=proxy.example.com:3128"], "must look like http://proxy.example.com:3128"),
        (["proxyUrl=http://proxy.example.com:3128 --x"], "must look like"),
        (["proxyUrl=http://$(CLUSTER_TOKEN).example.com"], "must look like"),
        ([f"proxyUrl={PROXY}", "proxyUrlSecretName=corp-proxy"], "not both"),
    ],
)
def test_a_proxy_address_that_cannot_work_or_shows_a_password_is_refused(values, said):
    res = _render(*values)
    assert res.returncode != 0 and said in res.stderr
    assert "hunter2" not in res.stderr


# --- the agent ----------------------------------------------------------------------------------------------------


@pytest.fixture
def proxy(monkeypatch):
    """A proxy that wants a password, as the agent's way to ZELQORA. Yields what it was asked."""
    asked: list[tuple[str, str, str | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def _note(self, code):
            asked.append((self.command, self.path, self.headers.get("Proxy-Authorization")))
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):  # noqa: N802
            self._note(200)

        def do_CONNECT(self):  # noqa: N802
            self._note(403)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("http_proxy", "https_proxy", "no_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    address = f"http://agent:p%40ss@127.0.0.1:{server.server_port}"
    monkeypatch.setenv("HTTP_PROXY", address)
    monkeypatch.setenv("HTTPS_PROXY", address)
    monkeypatch.setenv("NO_PROXY", "10.96.0.1")
    monkeypatch.setattr(urllib.request, "_opener", None)  # it keeps the proxies of the first request
    monkeypatch.setattr(push_agent, "ACK_RETRY_DELAYS", ())
    yield asked
    server.shutdown()
    server.server_close()


LOGIN = "Basic " + base64.b64encode(b"agent:p@ss").decode()


def test_the_agent_reports_through_the_proxy_with_its_password(proxy):
    # The name exists nowhere: only a proxy can take this request.
    sent = push_agent._post_agent_report("http://zelqora.invalid/api/v1/telemetry/push", "remediation-ack", {"action_id": "a"}, "t", "fix")
    assert sent is True
    assert proxy == [("POST", "http://zelqora.invalid/api/v1/telemetry/remediation-ack", LOGIN)]


def test_an_https_address_is_reached_through_a_tunnel_and_a_refusal_names_no_password(proxy, caplog):
    sent = push_agent._post_agent_report("https://zelqora.invalid/api/v1/telemetry/push", "remediation-ack", {"action_id": "a"}, "t", "fix")
    assert sent is False
    assert proxy == [("CONNECT", "zelqora.invalid:443", LOGIN)]
    assert "403" in caplog.text and "p@ss" not in caplog.text and "p%40ss" not in caplog.text


# --- ready-made runbooks ------------------------------------------------------------------------------------------

EVERY = pytest.mark.parametrize("rb", READY_MADE_RUNBOOKS, ids=lambda rb: rb["name"])


@EVERY
def test_a_ready_made_runbook_is_one_the_server_and_the_agent_accept(rb):
    assert normalize_steps(rb["steps"]) == rb["steps"]
    assert push_agent.validate_runbook_steps(rb["steps"]) is None
    assert normalize_triggers(rb["triggers"]) == rb["triggers"]
    assert _clean_text(rb["name"], rb["description"]) == (rb["name"], rb["description"])
    assert rb["steps"][-1] == {"type": "check_healthy"}  # each ends by looking whether it helped


@EVERY
def test_a_ready_made_runbook_ends_well_before_the_server_stops_waiting_for_it(rb):
    # What it waits, plus a rollout and a check that both take as long as the agent allows (120 s, and 15 s to settle).
    longest = sum(s.get("seconds", 0) for s in rb["steps"]) + 2 * (120 + 15)
    assert longest < UNREPORTED_ACTION_TIMEOUT_SECONDS


@EVERY
def test_one_that_default_rules_refuse_says_what_to_allow(rb):
    refused = [a for a in step_policy_actions(rb["steps"]) if a not in DEFAULT_ALLOWED_ACTIONS]
    assert ("has to allow" in rb["description"]) is bool(refused)


def test_only_a_runbook_as_good_as_the_built_in_fix_is_linked_to_an_error():
    linked = {rb["name"]: (rb["triggers"], [s["type"] for s in rb["steps"]]) for rb in READY_MADE_RUNBOOKS if rb["triggers"]}
    assert linked == {"More memory, then check again": (["oom_killed"], ["scale_memory", "wait", "check_healthy"])}


@pytest.fixture
def org():
    client = TestClient(app)
    res = client.post("/api/v1/auth/register", json={"email": f"ready-{uuid.uuid4().hex[:8]}@acme.test", "password": "Correct-Horse-14!", "org_name": "Acme"})
    assert res.status_code == 200, res.text
    client.headers["Authorization"] = f"Bearer {res.json()['access_token']}"
    yield client
    # A runbook left behind would be proposed in the tests of other files.
    for rb in client.get("/api/v1/runbooks").json()["runbooks"]:
        assert client.delete(f"/api/v1/runbooks/{rb['id']}").status_code == 200


def test_they_are_offered_but_are_nobodys_runbook_until_saved(org):
    answer = org.get("/api/v1/runbooks").json()
    assert answer["runbooks"] == []
    assert [rb["name"] for rb in answer["ready_made"]] == [rb["name"] for rb in READY_MADE_RUNBOOKS]
    for shown, rb in zip(answer["ready_made"], READY_MADE_RUNBOOKS):
        assert shown == {**rb, "step_texts": [step_text(s) for s in rb["steps"]]}
        assert all(kind in TRIGGER_KINDS for kind in shown["triggers"])


def test_all_of_them_can_be_saved_as_they_are_and_each_once(org):
    fields = ("name", "description", "steps", "triggers")
    for rb in org.get("/api/v1/runbooks").json()["ready_made"]:
        res = org.post("/api/v1/runbooks", json={k: rb[k] for k in fields})
        assert res.status_code == 200, res.text
        assert {k: res.json()[k] for k in fields} == {k: rb[k] for k in fields}
        assert org.post("/api/v1/runbooks", json={k: rb[k] for k in fields if k != "triggers"}).status_code == 409
    assert len(org.get("/api/v1/runbooks").json()["runbooks"]) == len(READY_MADE_RUNBOOKS)
