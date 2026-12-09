"""Roadmap item 5, part A: alert destinations per organization, routing, delivery, and the paths that raise alerts."""

import asyncio
import hashlib
import json
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.api.auth import require_current_user
from app.core.crypto import decrypt_secret
from app.db.database import SessionLocal
from app.db.models import AlertDestinationDB, AuditLogDB, ClusterDB, ClusterTokenDB, UserDB
from app.main import app
from app.services import alerting
from app.services.alerting import Alert, remove_cluster_from_destinations, route_alert, sign_webhook_body
from tests.db_cleanup import ensure_orgs, purge_clusters

client = TestClient(app)
BACKEND = Path(__file__).resolve().parents[1]
SLACK = "https://hooks.slack.com/services/T000/B000/abcdefSECRET1234"
SMTP_ENV = {"SMTP_HOST": "smtp.example.com", "SMTP_FROM": "alerts@example.com"}


def _user(org="org-alpha", role="admin"):
    return UserDB(id=f"usr-{org}-{role}", email=f"{role}@{org}.example.com", hashed_password="x", role=role, org_id=org)


@pytest.fixture
def as_user():
    prev = dict(app.dependency_overrides)

    def _set(org="org-alpha", role="admin"):
        app.dependency_overrides[require_current_user] = lambda: _user(org, role)

    yield _set
    app.dependency_overrides.clear()
    app.dependency_overrides.update(prev)


@pytest.fixture
def clusters():
    db = SessionLocal()
    ensure_orgs(db, "org-alpha", "org-beta")
    ids = {"alpha": f"c-al-{uuid.uuid4().hex[:6]}", "alpha2": f"c-al2-{uuid.uuid4().hex[:6]}", "beta": f"c-be-{uuid.uuid4().hex[:6]}"}
    db.add(ClusterDB(id=ids["alpha"], org_id="org-alpha", name="prod", is_mock=True))
    db.add(ClusterDB(id=ids["alpha2"], org_id="org-alpha", name="staging", is_mock=True))
    db.add(ClusterDB(id=ids["beta"], org_id="org-beta", name="prod", is_mock=True))  # same name, other tenant
    db.commit()
    yield ids
    db.query(AlertDestinationDB).filter(AlertDestinationDB.org_id.in_(["org-alpha", "org-beta"])).delete(synchronize_session=False)
    db.commit()
    purge_clusters(db, *ids.values())
    db.close()


@pytest.fixture(autouse=True)
def _fresh_cooldown():
    alerting._cooldown.clear()
    yield
    alerting._cooldown.clear()


def _create(body, expect=201):
    res = client.post("/api/v1/alerts/destinations", json=body)
    assert res.status_code == expect, res.text
    return res.json()


def _alert(cluster_id, org="org-alpha", severity="CRITICAL", event="incident", pod="api-0", issue="CrashLoopBackOff"):
    return Alert(org_id=org, cluster_id=cluster_id, cluster_name="prod", event=event, severity=severity, issue_type=issue, summary="s", pod_name=pod, namespace="default")


# --- API -------------------------------------------------------------------------------------------------------


def test_admin_creates_a_destination_and_the_target_never_leaves_the_server(as_user, clusters):
    as_user("org-alpha", "admin")
    out = _create({"name": "On-call", "channel": "slack", "target": SLACK})
    assert out["target_hint"] == "hooks.slack.com/…1234" and SLACK not in json.dumps(out)
    with SessionLocal() as db:
        row = db.get(AlertDestinationDB, out["id"])
        assert row.org_id == "org-alpha" and SLACK not in row.target_enc and decrypt_secret(row.target_enc) == SLACK
        audit = db.query(AuditLogDB).filter(AuditLogDB.target == f"alert_destination:{out['id']}").one()
        assert audit.action == "ALERT_DESTINATION_CREATED" and SLACK not in (audit.details or "")
    as_user("org-alpha", "viewer")
    listed = client.get("/api/v1/alerts/destinations").json()["destinations"]
    assert [d["id"] for d in listed] == [out["id"]] and SLACK not in json.dumps(listed)


@pytest.mark.parametrize("role", ["viewer", "operator"])
def test_only_admins_change_destinations(as_user, clusters, role):
    as_user("org-alpha", "admin")
    dest = _create({"name": "x", "channel": "slack", "target": SLACK})
    as_user("org-alpha", role)
    assert client.post("/api/v1/alerts/destinations", json={"name": "y", "channel": "slack", "target": SLACK}).status_code == 403
    assert client.put(f"/api/v1/alerts/destinations/{dest['id']}", json={"name": "z", "channel": "slack"}).status_code == 403
    assert client.delete(f"/api/v1/alerts/destinations/{dest['id']}").status_code == 403


def test_another_organization_cannot_see_or_touch_a_destination(as_user, clusters):
    as_user("org-alpha", "admin")
    dest = _create({"name": "alpha only", "channel": "slack", "target": SLACK})
    as_user("org-beta", "admin")
    assert client.get("/api/v1/alerts/destinations").json()["destinations"] == []
    for res in (
        client.put(f"/api/v1/alerts/destinations/{dest['id']}", json={"name": "taken", "channel": "slack"}),
        client.delete(f"/api/v1/alerts/destinations/{dest['id']}"),
        client.post(f"/api/v1/alerts/destinations/{dest['id']}/test"),
    ):
        assert res.status_code == 404
    # and can't route its own alerts to org-alpha's clusters
    res = client.post("/api/v1/alerts/destinations", json={"name": "b", "channel": "slack", "target": SLACK, "all_clusters": False, "cluster_ids": [clusters["alpha"]]})
    assert res.status_code == 400 and "Unknown cluster" in res.text


@pytest.mark.parametrize(
    "channel,target,fragment",
    [
        ("slack", "https://example.com/hook", "not a Slack"),
        ("slack", "http://hooks.slack.com/services/x", "https"),
        ("discord", "https://discord.com/channels/1/2", "not a Discord"),
        ("teams", "https://hooks.slack.com/services/x", "not a Teams"),
        ("webhook", "https://127.0.0.1/hook", ""),
        ("webhook", "https://169.254.169.254/latest/meta-data", ""),
        ("webhook", "ftp://example.com/x", ""),
        ("slack", "", "required"),
    ],
)
def test_targets_are_validated_for_their_channel(as_user, clusters, channel, target, fragment):
    as_user("org-alpha", "admin")
    res = client.post("/api/v1/alerts/destinations", json={"name": "bad", "channel": channel, "target": target})
    assert res.status_code == 400 and fragment in res.json()["detail"]


def test_email_needs_the_operators_smtp_server(as_user, clusters, monkeypatch):
    as_user("org-alpha", "admin")
    for k in ("SMTP_HOST", "SMTP_FROM"):
        monkeypatch.delenv(k, raising=False)
    assert client.get("/api/v1/alerts/capabilities").json()["email_available"] is False
    res = client.post("/api/v1/alerts/destinations", json={"name": "mail", "channel": "email", "target": "ops@example.com"})
    assert res.status_code == 400 and "SMTP" in res.json()["detail"]

    for k, v in SMTP_ENV.items():
        monkeypatch.setenv(k, v)
    assert client.get("/api/v1/alerts/capabilities").json()["email_available"] is True
    out = _create({"name": "mail", "channel": "email", "target": "Ops@Example.com, oncall@example.com; ops@example.com"})
    assert out["target_hint"] == "o***@example.com (+1)"
    with SessionLocal() as db:
        assert decrypt_secret(db.get(AlertDestinationDB, out["id"]).target_enc) == "ops@example.com, oncall@example.com"
    too_many = ", ".join(f"u{i}@example.com" for i in range(11))
    for bad in ("not-an-email", too_many, "a@b.com\r\nBcc: x@evil.com"):
        res = client.post("/api/v1/alerts/destinations", json={"name": "m", "channel": "email", "target": bad})
        assert res.status_code == 400, bad


def test_updating_keeps_the_target_unless_a_new_one_is_given(as_user, clusters):
    as_user("org-alpha", "admin")
    dest = _create({"name": "x", "channel": "slack", "target": SLACK})
    out = client.put(f"/api/v1/alerts/destinations/{dest['id']}", json={"name": "renamed", "channel": "slack", "min_severity": "CRITICAL"}).json()
    assert out["name"] == "renamed" and out["min_severity"] == "CRITICAL" and out["target_hint"] == dest["target_hint"]
    res = client.put(f"/api/v1/alerts/destinations/{dest['id']}", json={"name": "x", "channel": "discord"})
    assert res.status_code == 400 and "new target" in res.json()["detail"]
    res = client.post("/api/v1/alerts/destinations", json={"name": "x", "channel": "slack", "target": SLACK, "all_clusters": False, "cluster_ids": []})
    assert res.status_code == 400


def test_a_signed_webhook_gets_a_secret_once_and_signs_every_delivery(as_user, clusters):
    as_user("org-alpha", "admin")
    out = _create({"name": "SIEM", "channel": "webhook", "target": "https://siem.example.com/zelqora"})
    secret = out["signing_secret"]
    assert secret.startswith("zq_whsec_") and out["signed"] is True
    assert "signing_secret" not in json.dumps(client.get("/api/v1/alerts/destinations").json())

    sent = {}

    async def fake_post(self, url, content=None, headers=None, timeout=None, **kw):
        sent.update(url=url, body=content, headers=headers)
        return MagicMock(status_code=204)

    with patch("httpx.AsyncClient.post", new=fake_post), patch("app.services.alerting.validate_outbound_url", side_effect=lambda u, **k: u):
        res = client.post(f"/api/v1/alerts/destinations/{out['id']}/test")
    assert res.json() == {"delivered": True, "error": None}
    h = sent["headers"]
    assert h["X-Zelqora-Signature"] == sign_webhook_body(secret, h["X-Zelqora-Timestamp"], sent["body"])
    assert json.loads(sent["body"])["event"] == "test"


# --- routing ---------------------------------------------------------------------------------------------------


def _add_dest(org="org-alpha", channel="slack", target=SLACK, **kw):
    with SessionLocal() as db:
        row = AlertDestinationDB(
            org_id=org, name=kw.pop("name", "d"), channel=channel, target_enc=alerting.encrypt_target(target), target_hint="h",
            min_severity=kw.pop("min_severity", "WARNING"), all_clusters=kw.pop("all_clusters", True),
            cluster_ids_json=json.dumps(kw.pop("cluster_ids", [])), events_json=json.dumps(kw.pop("events", ["incident", "agent_offline"])),
            enabled=kw.pop("enabled", True),
        )
        db.add(row)
        db.commit()
        return row.id


def _route(alert, ok=True):
    with patch("app.services.alerting.deliver", new=AsyncMock(return_value=(ok, None if ok else "boom"))) as d:
        n = asyncio.run(route_alert(alert))
    return n, sorted(call.args[0]["id"] for call in d.await_args_list)


def test_routing_follows_event_severity_cluster_and_organization(clusters):
    every = _add_dest()
    critical_only = _add_dest(min_severity="CRITICAL")
    staging_only = _add_dest(all_clusters=False, cluster_ids=[clusters["alpha2"]])
    offline_only = _add_dest(events=["agent_offline"])
    _add_dest(enabled=False)
    beta = _add_dest(org="org-beta")

    assert _route(_alert(clusters["alpha"], severity="CRITICAL"))[1] == sorted([every, critical_only])
    alerting._cooldown.clear()
    assert _route(_alert(clusters["alpha"], severity="WARNING"))[1] == [every]
    alerting._cooldown.clear()
    assert _route(_alert(clusters["alpha2"], severity="WARNING"))[1] == sorted([every, staging_only])
    alerting._cooldown.clear()
    assert _route(_alert(clusters["alpha"], event="agent_offline"))[1] == sorted([every, critical_only, offline_only])
    alerting._cooldown.clear()
    assert _route(_alert(clusters["beta"], org="org-beta"))[1] == [beta]


def test_cooldown_is_per_alert_not_per_send_and_not_shared_between_tenants(clusters):
    # It used to be keyed by cluster name and checked per send: a second destination never got the alert, and
    # org-beta's "prod" was silenced by org-alpha's "prod".
    a1, a2 = _add_dest(name="one"), _add_dest(name="two")
    b1 = _add_dest(org="org-beta")
    assert _route(_alert(clusters["alpha"])) == (2, sorted([a1, a2]))
    assert _route(_alert(clusters["alpha"])) == (0, [])  # same alert again within 5 minutes
    assert _route(_alert(clusters["beta"], org="org-beta")) == (1, [b1])
    assert _route(_alert(clusters["alpha"], pod="api-1"))[0] == 2  # another pod is another alert


def test_delivery_results_are_recorded_on_the_destination(clusters):
    dest = _add_dest()
    _route(_alert(clusters["alpha"]), ok=False)
    with SessionLocal() as db:
        row = db.get(AlertDestinationDB, dest)
        assert row.last_delivery_ok is False and row.last_delivery_error == "boom" and row.last_delivery_at is not None


def test_a_deleted_cluster_leaves_destinations_which_then_match_nothing(clusters):
    dest = _add_dest(all_clusters=False, cluster_ids=[clusters["alpha"]])
    with SessionLocal() as db:
        remove_cluster_from_destinations(db, "org-alpha", [clusters["alpha"]])
        db.commit()
        assert json.loads(db.get(AlertDestinationDB, dest).cluster_ids_json) == []
    # An emptied list must not widen to every cluster.
    assert _route(_alert(clusters["alpha2"]))[1] == []


def test_email_delivery_uses_the_operators_smtp_server(monkeypatch):
    for k, v in SMTP_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("SMTP_USERNAME", "u")
    monkeypatch.setenv("SMTP_PASSWORD", "p")
    server = MagicMock()
    server.__enter__.return_value = server
    with patch("app.services.alerting.smtplib.SMTP", return_value=server) as smtp:
        ok, err = alerting._send_email("ops@example.com", Alert(
            org_id="o", cluster_id="c", cluster_name="prod\r\nBcc: x@evil.com", event="incident", severity="CRITICAL",
            issue_type="OOMKilled", summary="Pod api-0 OOMKilled", pod_name="api-0"), False)
    assert (ok, err) == (True, None)
    smtp.assert_called_once_with("smtp.example.com", 587, timeout=10)
    server.starttls.assert_called_once()
    server.login.assert_called_once_with("u", "p")
    msg = server.send_message.call_args.args[0]
    assert msg["To"] == "ops@example.com" and "\n" not in msg["Subject"] and msg["Subject"].startswith("[ZELQORA CRITICAL]")
    assert msg.get("Bcc") is None


# --- the paths that raise alerts ------------------------------------------------------------------------------


def test_an_agent_push_that_opens_an_incident_sends_its_alert_once(clusters):
    cid = clusters["alpha"]
    raw = f"zq_tok_{uuid.uuid4().hex}"
    with SessionLocal() as db:
        db.add(ClusterTokenDB(cluster_id=cid, token_hash=hashlib.sha256(raw.encode()).hexdigest(), token_prefix=raw[:8], is_revoked=False))
        db.commit()
    body = {"cluster_id": cid, "cluster_name": "prod", "agent_version": "1.3.1", "overall_status": "Warning", "total_nodes": 1, "ready_nodes": 1,
            "total_pods": 2, "problematic_pods_count": 1,
            "issues": [{"pod_name": "api-0", "namespace": "default", "status": "OOMKilled", "restart_count": 4, "message": "OOM"}]}
    scheduled = []
    with patch("app.api.telemetry_routes.schedule_alerts", side_effect=lambda alerts: scheduled.extend(alerts)):
        assert client.post("/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": raw}, json=body).status_code == 200
        assert client.post("/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": raw}, json=body).status_code == 200
    assert [(a.org_id, a.cluster_id, a.event, a.severity, a.pod_name) for a in scheduled] == [("org-alpha", cid, "incident", "CRITICAL", "api-0")]
    assert "Restarts: 4" in scheduled[0].details


# --- migration -------------------------------------------------------------------------------------------------


def test_migration_016_moves_alert_configs_to_their_clusters_organization(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    db_url = f"sqlite:///{(tmp_path / 'alerts.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(cfg, "015_system_organizations")
    eng = create_engine(db_url)
    with eng.begin() as conn:
        conn.execute(text("INSERT INTO organizations (id, name, created_at) VALUES ('org-x', 'X', '2026-01-01')"))
        conn.execute(text("INSERT INTO clusters (id, name, org_id) VALUES ('c1', 'prod', 'org-x'), ('c2', 'dev', 'org-x')"))
        conn.execute(text(
            "INSERT INTO alert_configs (id, cluster_id, webhook_url, persona, enabled, notify_on_pod_crash, notify_on_node_down) VALUES "
            f"('a1', 'c1', '{SLACK}', 'executive', 1, 1, 0), ('a2', 'gone', 'https://hooks.slack.com/services/x', 'x', 1, 1, 1), "
            "('a3', 'c-no-url', NULL, 'x', 1, 1, 1), ('a4', 'c2', 'https://discord.com/api/webhooks/1/abc', NULL, 0, NULL, NULL)"
        ))
    command.upgrade(cfg, "head")
    with eng.connect() as conn:
        tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
        assert "alert_configs" not in tables
        rows = conn.execute(text(
            "SELECT org_id, channel, target_enc, cluster_ids_json, all_clusters, events_json, persona FROM alert_destinations "
            "WHERE cluster_ids_json LIKE '%c1%'"
        )).fetchall()
        disabled = conn.execute(text("SELECT channel, enabled, events_json, persona FROM alert_destinations WHERE cluster_ids_json LIKE '%c2%'")).one()
        assert conn.execute(text("SELECT COUNT(*) FROM alert_destinations")).scalar() == 2  # 'gone' and the NULL URL are dropped
    # SQLite returns 0/1: a switched-off flag must stay off, and NULL keeps the old default (on).
    assert (disabled[0], bool(disabled[1]), json.loads(disabled[2]), disabled[3]) == ("discord", False, ["incident", "agent_offline"], "devops_witty")
    assert len(rows) == 1
    org_id, channel, target_enc, cluster_ids, all_clusters, events, persona = rows[0]
    assert (org_id, channel, json.loads(cluster_ids), bool(all_clusters), json.loads(events), persona) == ("org-x", "slack", ["c1"], False, ["incident"], "executive")
    assert SLACK not in target_enc and decrypt_secret(target_enc) == SLACK
    command.check(cfg)
    command.downgrade(cfg, "015_system_organizations")
    command.upgrade(cfg, "head")
    command.check(cfg)
    eng.dispose()
