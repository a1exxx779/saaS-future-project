"""Unit tests for Terminal execution (Pattern A) and WebSocket Cloud Shell (Pattern B)."""

import uuid

from fastapi.testclient import TestClient

from app.api.terminal_routes import execute_sre_command
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.main import app
from tests.db_cleanup import ensure_orgs

client = TestClient(app)


def test_terminal_exec_help():
    """Tests the help command execution in terminal."""
    response = client.post("/api/v1/terminal/exec", json={"command": "help"})
    assert response.status_code == 200
    data = response.json()
    assert data["exit_code"] == 0
    assert "COMMANDS (they answer from the agents' last reports)" in data["stdout"]
    assert data["is_safe"] is True


def test_terminal_exec_kubectl_get_pods():
    """Tests kubectl get pods dynamic execution."""
    response = client.post("/api/v1/terminal/exec", json={"command": "kubectl get pods"})
    assert response.status_code == 200
    data = response.json()
    assert data["exit_code"] == 0
    assert "NAMESPACE" in data["stdout"] or "No resources found" in data["stdout"]
    assert data["is_safe"] is True


def test_terminal_exec_kubectl_get_all():
    """Tests kubectl get all -A heavy dump."""
    response = client.post("/api/v1/terminal/exec", json={"command": "kubectl get all -A"})
    assert response.status_code == 200
    data = response.json()
    assert data["exit_code"] == 0
    assert "service/kubernetes" in data["stdout"] or "pod/" in data["stdout"]


def test_terminal_exec_diagnose_cluster():
    """The check reports only what the agent reported: it doesn't compare with Git, so it says nothing about it."""
    org_id = f"org-term-{uuid.uuid4().hex[:6]}"
    db = SessionLocal()
    try:
        # Without a cluster it used to report 3 of 3 ready nodes on "Azure AKS".
        stdout, stderr, code = execute_sre_command("diagnose-cluster", db, org_id=org_id)
        assert (stdout, stderr, code) == ("No cluster is connected, so there is nothing to check.", "", 0)

        ensure_orgs(db, org_id)
        db.add(ClusterDB(id=f"c-{org_id}", org_id=org_id, name="Term", provider="AWS EKS", overall_status="Healthy", total_nodes=2,
                         ready_nodes=1, total_pods=5, raw_telemetry_json="{}"))
        db.commit()
        stdout, _, code = execute_sre_command("diagnose-cluster", db, org_id=org_id)
        assert code == 0
        assert "CLUSTER CHECK" in stdout and "[1/5] Nodes ready ........... [WARN] (1/2 Ready nodes)" in stdout
        assert "[5/5]" in stdout and "Git" not in stdout and "branch" not in stdout

        # A mistyped name used to check (or offer to fix) another cluster without saying so.
        for command in ("diagnose-cluster", "self-heal"):
            stdout, stderr, code = execute_sre_command(f"{command} trem", db, org_id=org_id)
            assert (stdout, stderr, code) == ("", "No cluster has the name or ID 'trem'.", 1)
        stdout, _, code = execute_sre_command("self-heal term", db, org_id=org_id)
        assert code == 0
        assert "Nothing was sent to cluster 'Term'" in stdout and f"/api/v1/clusters/c-{org_id}/self-heal" in stdout
    finally:
        db.query(ClusterDB).filter(ClusterDB.org_id == org_id).delete()
        db.commit()
        db.close()


def test_terminal_exec_kubectl_top_nodes():
    """Tests kubectl top nodes dynamic execution."""
    response = client.post("/api/v1/terminal/exec", json={"command": "kubectl top nodes"})
    assert response.status_code == 200
    data = response.json()
    assert data["exit_code"] == 0
    assert "NODE NAME" in data["stdout"]


def test_terminal_exec_self_heal():
    """Tests self-heal command execution."""
    response = client.post("/api/v1/terminal/exec", json={"command": "self-heal"})
    assert response.status_code == 200
    data = response.json()
    assert data["exit_code"] == 0
    assert "Nothing was sent to cluster" in data["stdout"] or "No cluster is connected" in data["stdout"]


def test_terminal_exec_blocked_dangerous_command():
    """Tests that destructive commands are intercepted and blocked by the SRE security guard."""
    response = client.post("/api/v1/terminal/exec", json={"command": "rm -rf /"})
    assert response.status_code == 200
    data = response.json()
    assert data["exit_code"] == 1
    assert data["is_safe"] is False
    assert "ACCESS DENIED" in data["stderr"]


def test_terminal_websocket_connection(admin_stream_token):
    """Tests the WebSocket fleet console (simulated shell over snapshots, not a PTY)."""
    with client.websocket_connect(f"/api/v1/terminal/ws?token={admin_stream_token}") as websocket:
        initial_msg = websocket.receive_json()
        assert initial_msg["type"] == "raw"
        assert "ZELQORA Fleet Console" in initial_msg["data"]
        assert "PTY Cloud Shell" not in initial_msg["data"]

        websocket.send_text('{"command": "help"}')
        # Receive echo and output
        msg1 = websocket.receive_json()
        assert msg1["type"] == "raw"
        msg2 = websocket.receive_json()
        assert msg2["type"] == "raw"
        assert "COMMANDS (they answer from the agents' last reports)" in msg2["data"]

