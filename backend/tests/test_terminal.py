"""Unit tests for Terminal execution (Pattern A) and WebSocket Cloud Shell (Pattern B)."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_terminal_exec_help():
    """Tests the help command execution in terminal."""
    response = client.post("/api/v1/terminal/exec", json={"command": "help"})
    assert response.status_code == 200
    data = response.json()
    assert data["exit_code"] == 0
    assert "AVAILABLE ZELQORA HYBRID SRE COMMANDS" in data["stdout"]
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
    """Tests diagnose-cluster 6-point autonomous SRE deep scan."""
    response = client.post("/api/v1/terminal/exec", json={"command": "diagnose-cluster"})
    assert response.status_code == 200
    data = response.json()
    assert data["exit_code"] == 0
    assert "AUTONOMOUS SRE DEEP DIAGNOSTIC SCAN REPORT" in data["stdout"]


def test_terminal_exec_kubectl_top_nodes():
    """Tests kubectl top nodes dynamic execution."""
    response = client.post("/api/v1/terminal/exec", json={"command": "kubectl top nodes"})
    assert response.status_code == 200
    data = response.json()
    assert data["exit_code"] == 0
    assert "NODE NAME" in data["stdout"]


def test_terminal_exec_self_heal():
    """Tests self-heal command execution."""
    response = client.post("/api/v1/terminal/exec", json={"command": "self-heal cluster-01"})
    assert response.status_code == 200
    data = response.json()
    assert data["exit_code"] == 0
    assert "AI SRE HEALER" in data["stdout"]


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
        assert "AVAILABLE ZELQORA HYBRID SRE COMMANDS" in msg2["data"]

