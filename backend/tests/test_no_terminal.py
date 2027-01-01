"""ZELQORA had a simulated terminal until January 2027. What is left of it: old entries in the audit log."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.db.database import SessionLocal
from app.main import app
from app.services.audit import record_audit_event

client = TestClient(app)


def test_the_server_takes_no_commands(admin_stream_token):
    for command in ("help", "kubectl get pods"):
        assert client.post("/api/v1/terminal/exec", json={"command": command}).status_code == 404
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/v1/terminal/ws?token={admin_stream_token}"):
            pass
    assert not [path for path in client.get("/openapi.json").json()["paths"] if "terminal" in path]


def test_old_terminal_entries_stay_in_the_audit_log():
    with SessionLocal() as db:
        record_audit_event(db, action="TERMINAL_EXEC", org_id="org-default", actor_email="old@zelqora.io", target="fleet",
                           result="SUCCESS", details="kubectl get pods")
    logs = client.get("/api/v1/audit-logs", params={"action": "TERMINAL_EXEC"}).json()["logs"]
    assert ("old@zelqora.io", "kubectl get pods") in {(row["actor_email"], row["details"]) for row in logs}
