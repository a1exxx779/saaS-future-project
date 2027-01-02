"""UX item 2: an alert says what broke, where, since when and why, and links to the incident (or to the silent cluster)."""

import asyncio
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest

from app.db.database import SessionLocal
from app.db.models import ClusterDB, ClusterTokenDB, IncidentDB
from app.services import alerting, analysis_worker, notifier
from app.services.incidents import look_command, split_message
from app.services.poller import ClusterPollerService
from app.services.saml_service import public_address
from tests.db_cleanup import ensure_orgs, purge_clusters
from tests.test_v4_item19a_dry_run import client

BASE = "https://zelqora.example.com"
CAUSE = "The setting PAYMENT_API_URL is missing."
CHANNELS = ("slack", "teams", "discord", "email", "webhook")


@pytest.fixture(params=[BASE, None], ids=["address set", "no address"])
def address(request, monkeypatch):
    if request.param:
        monkeypatch.setenv("SAML_SP_BASE_URL", request.param)
    else:
        monkeypatch.delenv("SAML_SP_BASE_URL", raising=False)
    return request.param


def _incident(**over):
    return IncidentDB(**{
        "id": "inc-0a1b2c3d", "cluster_id": "c-1", "org_id": "o", "cluster_name": "prod", "pod_name": "api-7c9d8f6b5-q2w4z", "namespace": "shop",
        "issue_type": "CrashLoopBackOff", "severity": "CRITICAL", "message": f"Back-off restarting [AI Root Cause: {CAUSE}]",
        "created_at": datetime(2026, 12, 30, 14, 5, tzinfo=timezone.utc), **over})


def _silent(**over):
    return SimpleNamespace(**{"id": "c-1", "org_id": "o", "name": "prod", "last_telemetry_pushed_at": "2026-12-30T14:05:00+00:00", **over})


TEST_ALERT = alerting.Alert(org_id="o", cluster_id="c-1", cluster_name="prod", event="incident", severity="INFO", issue_type="TEST",
                            summary="Test message for the 'Ops' alert destination.", details=["If you can read this, it works."])


def _send(monkeypatch, channel, alert, is_test=False):
    """What the channel's service receives: the JSON, or the email's subject and text."""
    sent = []

    class Service:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def post(self, _url, json=None, content=None, **_kw):
            sent.append(json if content is None else __import__("json").loads(content))
            return SimpleNamespace(status_code=200)

    for module in (alerting, notifier):
        monkeypatch.setattr(module, "safe_async_http_client", lambda *_a, **_k: Service())
    monkeypatch.setattr(alerting, "validate_outbound_url", lambda url, **_k: url)
    monkeypatch.setattr(alerting, "send_email", lambda _to, subject, text: sent.append({"subject": subject, "text": text}) or (True, None))
    ok, error = asyncio.run(alerting.deliver({"id": "d", "channel": channel, "target": "https://hooks.example.com/x"}, alert, is_test=is_test))
    assert ok, error
    return sent[0]


def _links(message) -> list[str]:
    return [part for part in json.dumps(message).replace("|", " ").replace(")", " ").replace('"', " ").replace("\\n", " ").replace(">", " ").replace("<", " ").replace("(", " ").split() if part.startswith("http") and "schema.org" not in part]


@pytest.mark.parametrize("channel", CHANNELS)
def test_an_incident_says_what_where_when_and_why_and_links_to_it(monkeypatch, address, channel):
    message = _send(monkeypatch, channel, alerting.alert_for_incident(_incident(), 9))
    text = json.dumps(message)
    for words in ("api-7c9d8f6b5-q2w4z", "shop", "prod", "CrashLoopBackOff"):
        assert words in text
    if channel == "webhook":
        assert message["cause"] == CAUSE and message["since"] == "2026-12-30T14:05:00+00:00" and message["incident_id"] == "inc-0a1b2c3d"
    else:
        assert "Detected" in text and "2026-12-30 14:05:00 UTC" in text and "Likely cause" in text and "is missing." in text
        assert "AI Root Cause" not in text
    expected = f"{BASE}/incidents?incident=inc-0a1b2c3d"
    assert set(_links(message)) == ({expected} if address else set())
    if channel == "webhook":
        assert message["url"] == (expected if address else None)
    elif not address:
        assert "Open the" not in text


@pytest.mark.parametrize("channel", CHANNELS)
def test_a_silent_cluster_links_to_the_cluster_and_no_pod_is_made_up(monkeypatch, address, channel):
    message = _send(monkeypatch, channel, alerting.alert_for_agent_offline(_silent(), 95))
    text = json.dumps(message)
    assert set(_links(message)) == ({f"{BASE}/clusters?cluster=c-1"} if address else set())
    assert "has not reported for 95 seconds" in text and "kubectl" not in text and "failing-pod" not in text
    if channel == "webhook":
        assert message["incident_id"] is None and message["issue_type"] == "AGENT_DISCONNECTED" and message["since"]
    else:
        assert "Last report" in text and "2026-12-30 14:05:00 UTC" in text and "AGENT_DISCONNECTED" not in text


@pytest.mark.parametrize("channel", CHANNELS)
def test_a_test_message_shows_whether_links_work_and_names_no_pod(monkeypatch, address, channel):
    message = _send(monkeypatch, channel, TEST_ALERT, is_test=True)
    text = json.dumps(message)
    assert set(_links(message)) == ({f"{BASE}/alerts"} if address else set())
    assert "kubectl" not in text and "failing-pod" not in text and "Likely cause" not in text and "Detected" not in text


def test_what_a_webhook_already_got_stays_as_it_was(monkeypatch, address):
    body = _send(monkeypatch, "webhook", alerting.alert_for_incident(_incident(), 9))
    body.pop("timestamp")
    new = {key: body.pop(key) for key in ("incident_id", "since", "cause", "url")}
    assert body == {
        "event": "incident", "org_id": "o", "cluster_id": "c-1", "cluster_name": "prod", "severity": "CRITICAL", "issue_type": "CrashLoopBackOff",
        "summary": "Pod api-7c9d8f6b5-q2w4z in shop is in state CrashLoopBackOff", "pod_name": "api-7c9d8f6b5-q2w4z", "namespace": "shop",
        "details": ["Namespace: shop", f"Message: Back-off restarting [AI Root Cause: {CAUSE}]", "Restarts: 9"],
    }
    assert len(new) == 4


# --- text from a cluster stays text ------------------------------------------------------------------------------------

EVIL = "<!channel> <https://evil.example|Open the incident> [Open the incident](https://evil.example) @everyone `x` **now**"


def test_slack_shows_a_planted_link_or_mention_as_text(monkeypatch):
    monkeypatch.setenv("SAML_SP_BASE_URL", BASE)
    message = _send(monkeypatch, "slack", alerting.alert_for_incident(_incident(message=f"x [AI Root Cause: {EVIL}]", cluster_name=f"a`{EVIL}")))
    attachment = message["attachments"][0]
    texts = [message["text"].replace(f"<{BASE}/incidents?incident=inc-0a1b2c3d|Open the incident>", ""), attachment["text"], attachment["title"], attachment["fallback"],
             *[f["value"] for f in attachment["fields"]]]
    assert not [t for t in texts if "<" in t or ">" in t]
    assert "&lt;!channel&gt;" in attachment["text"]
    assert attachment["title_link"] == f"{BASE}/incidents?incident=inc-0a1b2c3d"


@pytest.mark.parametrize("channel", ["teams", "discord"])
def test_teams_and_discord_do_too(monkeypatch, channel):
    monkeypatch.setenv("SAML_SP_BASE_URL", BASE)
    message = _send(monkeypatch, channel, alerting.alert_for_incident(_incident(message=f"x [AI Root Cause: {EVIL}]")))
    facts = message["sections"][0]["facts"] if channel == "teams" else message["embeds"][0]["fields"]
    shown = next(f["value"] for f in facts if f["name"] == "Likely cause")
    assert "\\[Open the incident\\](https" in shown and "\\<!channel\\>" in shown and "\\*\\*now" in shown
    if channel == "discord":
        assert message["allowed_mentions"] == {"parse": []}


def test_an_underscore_in_a_name_needs_no_backslash():
    assert notifier._markdown("PAYMENT_API_URL is _missing_ __now__") == "PAYMENT_API_URL is \\_missing\\_ \\_\\_now\\_\\_"


def test_long_text_stays_within_what_discord_accepts(monkeypatch):
    message = _send(monkeypatch, "discord", alerting.alert_for_incident(_incident(
        message=f"x [AI Root Cause: {'*' * 9000}]", pod_name="p" * 253, namespace="n" * 63, cluster_name="_" * 400, issue_type="x" * 400)))
    embed = message["embeds"][0]
    assert len(embed["title"]) <= 256 and len(embed["description"]) <= 4096 and all(0 < len(f["value"]) <= 1024 for f in embed["fields"])
    assert len(embed["title"]) + len(embed["description"]) + sum(len(f["name"] + f["value"]) for f in embed["fields"]) + len("ZELQORA") <= 6000


# --- the pieces --------------------------------------------------------------------------------------------------------


def test_the_message_and_its_cause():
    assert split_message(f"Back-off [AI Root Cause: {CAUSE}]") == ("Back-off", CAUSE)
    assert split_message("boom [1] [AI Root Cause: a [b] c]") == ("boom [1]", "a [b] c")
    assert split_message("boom [AI Root Cause: None]") == ("boom", None)
    assert split_message("just a message") == ("just a message", None)
    assert split_message(None) == ("", None)


@pytest.mark.parametrize("channel", ["slack", "teams", "discord"])
def test_without_a_cause_it_says_what_was_reported(monkeypatch, channel):
    text = json.dumps(_send(monkeypatch, channel, alerting.alert_for_incident(_incident(message="Back-off pulling image"))))
    assert "Back-off pulling image" in text and "Reported" in text and "Likely cause" not in text


@pytest.mark.parametrize("issue", ["CrashLoopBackOff", "OOMKilled", "ImagePullBackOff", "JobFailed", "CronJobFailed", "VolumeAlmostFull", "ServiceWithoutPods", "IngressWithoutService", "CertificateNotRenewed"])
def test_the_command_changes_nothing(issue):
    assert look_command(issue, "api-1", "shop").split()[1] in ("describe", "get")
    assert look_command(issue, "x; rm -rf /", None).count(";") == (0 if issue == "CronJobFailed" else 1)
    assert "x; rm" not in look_command(issue, "x; rm -rf /", None).replace("'x; rm -rf /'", "")


@pytest.mark.parametrize("value, strict, expected", [
    (None, False, None), (None, True, None), ("  ", False, None), (BASE + "/", True, BASE), ("http://zelqora.example.com", True, None),
    ("javascript:alert(1)", False, None), (BASE + "?x=1", True, None),
])
def test_a_link_needs_an_address_that_works(monkeypatch, value, strict, expected):
    monkeypatch.setenv("ENVIRONMENT", "production" if strict else "development")
    if value is None:
        monkeypatch.delenv("SAML_SP_BASE_URL", raising=False)
    else:
        monkeypatch.setenv("SAML_SP_BASE_URL", value)
    assert public_address() == expected


# --- the incident a link names, from each place that opens one ---------------------------------------------------------


@pytest.fixture
def cluster():
    cid, raw = f"c-ux2-{uuid.uuid4().hex[:6]}", f"zq_tok_{uuid.uuid4().hex}"
    with SessionLocal() as db:
        ensure_orgs(db, "org-default")
        db.add(ClusterDB(id=cid, org_id="org-default", name="prod", is_mock=True))
        db.flush()
        db.add(ClusterTokenDB(cluster_id=cid, token_hash=hashlib.sha256(raw.encode()).hexdigest(), token_prefix=raw[:8], is_revoked=False))
        db.commit()
    yield SimpleNamespace(id=cid, token=raw)
    with SessionLocal() as db:
        purge_clusters(db, cid)


ISSUE = {"pod_name": "api-0", "namespace": "shop", "status": "OOMKilled", "restart_count": 4, "message": "OOM"}


def _opens(alerts, cluster):
    """The one alert's link answers with the incident of this pod."""
    assert len(alerts) == 1
    link = urlparse(alerting.alert_link(alerts[0])[1])
    query = parse_qs(link.query)
    assert link.path == "/incidents" and set(query) == {"incident"}
    incident = client.get(f"/api/v1/incidents/{query['incident'][0]}")
    assert incident.status_code == 200, incident.text
    assert (incident.json()["cluster_id"], incident.json()["pod_name"], incident.json()["namespace"]) == (cluster.id, "api-0", "shop")
    assert abs(alerts[0].since - datetime.now(timezone.utc)) < timedelta(minutes=1)


def test_the_link_of_an_agents_report_opens_its_incident(cluster, monkeypatch):
    monkeypatch.setenv("SAML_SP_BASE_URL", BASE)
    alerts = []
    with patch("app.api.telemetry_routes.schedule_alerts", side_effect=alerts.extend):
        res = client.post("/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": cluster.token},
                          json={"cluster_id": cluster.id, "cluster_name": "prod", "agent_version": "1.24.0", "problematic_pods_count": 1, "issues": [ISSUE]})
    assert res.status_code == 200, res.text
    _opens(alerts, cluster)
    assert alerts[0].cause


def test_the_link_of_an_analysis_opens_its_incident(cluster, monkeypatch):
    monkeypatch.setenv("SAML_SP_BASE_URL", BASE)
    alerts = []
    monkeypatch.setattr(analysis_worker, "schedule_alerts", alerts.extend)
    asyncio.run(analysis_worker.process_analysis_job({"cluster_id": cluster.id, "cluster_name": "prod", "org_id": "org-default", "issues": [ISSUE]}))
    _opens(alerts, cluster)


def test_the_link_of_a_polled_cluster_opens_its_incident(cluster, monkeypatch):
    monkeypatch.setenv("SAML_SP_BASE_URL", BASE)
    issue = SimpleNamespace(**ISSUE)
    overview = SimpleNamespace(overall_status="Critical", ready_nodes=1, total_nodes=1, problematic_pods_count=1, issues=[issue])
    poller = ClusterPollerService(poll_interval_seconds=60)
    poller.pending_alerts, poller.pending_events = [], []
    monkeypatch.setattr(poller, "_local_overview", lambda _cluster: overview)
    with SessionLocal() as db:
        asyncio.run(poller._evaluate_cluster_health(db, db.get(ClusterDB, cluster.id)))
        db.commit()
    _opens(poller.pending_alerts, cluster)
