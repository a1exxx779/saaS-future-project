"""Text from clusters is masked when the server receives it, whichever agent sent it (December 2026 audit, P0 item 2)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api import telemetry_routes
from app.db.database import SessionLocal
from app.db.models import ClusterDB, ClusterTokenDB, IncidentDB, IncidentEventDB, RemediationActionDB
from app.main import app
from app.services.alerting import alert_for_incident
from tests.db_cleanup import purge_clusters

SECRET = "hunter2-planted"
TOKEN = "zq-mask-token"
POD = "web-6d4cf56db6-abcde"


@pytest.fixture
def cluster():
    cid = f"cls-mask-{uuid.uuid4().hex[:8]}"
    token = f"{TOKEN}-{cid}"
    with SessionLocal() as db:
        db.add(ClusterDB(id=cid, org_id="org-default", name="eks-prod", is_mock=False))
        db.flush()
        db.add(ClusterTokenDB(cluster_id=cid, token_hash=hashlib.sha256(token.encode()).hexdigest(), token_prefix="zq-mask"))
        db.commit()
    yield SimpleNamespace(id=cid, headers={"X-Zelqora-Agent-Token": token})
    with SessionLocal() as db:
        purge_clusters(db, cid)
        db.commit()


def _push(client, cluster):
    return client.post(
        "/api/v1/telemetry/push",
        headers=cluster.headers,
        json={
            "cluster_id": cluster.id,
            "cluster_name": "eks-prod",
            "agent_version": "1.12.0",
            "overall_status": "Warning",
            "total_nodes": 1,
            "ready_nodes": 1,
            "total_pods": 1,
            "problematic_pods_count": 1,
            "issues": [
                {
                    "pod_name": POD,
                    "namespace": "shop",
                    "status": "CrashLoopBackOff",
                    "restart_count": 7,
                    "message": f"dial postgres://app:{SECRET}@db:5432/shop failed",
                    "last_reason": f"exited: password={SECRET}",
                    "log_tail": json.dumps({"level": "error", "password": SECRET, "msg": "connection refused"}),
                    "recent_events": [f"Warning BackOff args --db-password {SECRET}"],
                }
            ],
        },
    )


def test_a_push_from_an_older_agent_is_masked_before_it_is_stored_shown_or_sent(cluster, monkeypatch):
    sent = []
    monkeypatch.setattr(telemetry_routes, "alert_for_incident", lambda inc, n: sent.append(alert_for_incident(inc, n)) or sent[-1])
    client = TestClient(app)
    assert _push(client, cluster).status_code == 200
    with SessionLocal() as db:
        stored = db.query(ClusterDB).filter(ClusterDB.id == cluster.id).one().raw_telemetry_json
        incident = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster.id).one()
        assert SECRET not in stored and SECRET not in incident.message
        # What explains the failure stays.
        issue = json.loads(stored)["issues"][0]
        assert issue["message"] == "dial postgres://app:***REDACTED***@db:5432/shop failed"
        assert json.loads(issue["log_tail"])["msg"] == "connection refused"
    assert len(sent) == 1 and "***REDACTED***" in str(sent[0]) and SECRET not in str(sent[0])
    for path in ("/api/v1/clusters", f"/api/v1/clusters/{cluster.id}", "/api/v1/incidents"):
        res = client.get(path)
        assert res.status_code == 200 and POD in res.text and SECRET not in res.text, path


def test_the_agents_report_on_a_fix_is_masked(cluster):
    with SessionLocal() as db:
        action = RemediationActionDB(cluster_id=cluster.id, org_id="org-default", action_type="restart", pod_name=POD, namespace="shop", status="DISPATCHED")
        db.add(action)
        db.commit()
        action_id = action.id
    res = TestClient(app).post(
        "/api/v1/telemetry/remediation-ack",
        headers=cluster.headers,
        json={
            "action_id": action_id, "cluster_id": cluster.id, "pod_name": POD, "namespace": "shop", "status": "FAILED",
            "verified": False, "verification_details": f"still failing: password={SECRET}", "stderr": f"token={SECRET}",
        },
    )
    assert res.status_code == 200
    with SessionLocal() as db:
        details = db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).one().verification_details
        events = [e.details for e in db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster.id)]
    assert "still failing: password=***REDACTED***" in details and events
    assert SECRET not in details and SECRET not in str(events)


def test_a_kubernetes_event_from_the_webhook_is_masked(cluster):
    res = TestClient(app).post(
        "/api/v1/k8s/events-webhook",
        json={"cluster_id": cluster.id, "event_reason": "BackOff", "message": f"password={SECRET}", "pod_name": POD, "namespace": "shop"},
    )
    assert res.status_code == 200
    with SessionLocal() as db:
        assert db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster.id).one().message == "password=***REDACTED***"


def test_an_alert_from_another_tool_is_masked(cluster):
    from app.services.webhook_integration_service import sync_external_alert_incident

    user = SimpleNamespace(id="u", org_id="org-default", role="admin")
    with SessionLocal() as db:
        sync_external_alert_incident(
            db, user=user, cluster_id=cluster.id, namespace="shop", pod_name=POD, issue_type="Down", severity="CRITICAL",
            summary=f"login failed, token={SECRET}", action="trigger", source_name="Opsgenie", now_iso="2026-12-24T10:00:00+00:00",
        )
        db.commit()
        assert db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster.id).one().message == "login failed, token=***REDACTED***"
        assert all(SECRET not in (e.details or "") for e in db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster.id))


def test_migration_029_masks_what_is_already_stored(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    backend = Path(__file__).resolve().parents[1]
    path = tmp_path / "m029.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path.as_posix()}")
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(cfg, "028_session_version")
    telemetry = json.dumps({"total_pods": 3, "issues": [{"pod_name": POD, "log_tail": f"password={SECRET}"}]})
    clean = '{"issues":  [{"pod_name": "ok"}]}'  # its unusual spacing shows whether it was rewritten
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO organizations (id, name, created_at) VALUES ('org-x', 'X', '2026-01-01')")
        for cid, raw in (("c1", telemetry), ("c2", clean), ("c3", None), ("c4", "not json")):
            conn.execute("INSERT INTO clusters (id, name, org_id, raw_telemetry_json) VALUES (?, 'c', 'org-x', ?)", (cid, raw))
        # More rows than one batch, with the secret in the last one.
        conn.executemany(
            "INSERT INTO incidents (id, cluster_id, org_id, cluster_name, issue_type, message) VALUES (?, 'c1', 'org-x', 'c', 'Error', ?)",
            [(f"i{n:04}", f"token={SECRET}" if n == 1200 else "exit code 1") for n in range(1201)] + [("j", None)],
        )
        conn.execute("INSERT INTO incident_events (id, cluster_id, org_id, event_type, details, ts) VALUES ('e', 'c1', 'org-x', 'FAILED', ?, '2026-01-01')", (f"pwd={SECRET}",))
    command.upgrade(cfg, "029_mask_stored_secrets")
    with sqlite3.connect(path) as conn:
        assert SECRET not in "\n".join(conn.iterdump())
        stored = dict(conn.execute("SELECT id, raw_telemetry_json FROM clusters"))
        assert json.loads(stored["c1"]) == {"total_pods": 3, "issues": [{"pod_name": POD, "log_tail": "password=***REDACTED***"}]}
        assert (stored["c2"], stored["c3"], stored["c4"]) == (clean, None, "not json")
        messages = dict(conn.execute("SELECT id, message FROM incidents"))
        assert messages["i1200"] == "token=***REDACTED***" and messages["i0000"] == "exit code 1" and messages["j"] is None
    command.downgrade(cfg, "028_session_version")
