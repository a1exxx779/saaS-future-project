"""Audit v4 item 2: production code has no test-environment switches.

Before, `PYTEST_CURRENT_TEST` let a tokenless WebSocket open the fleet console, and `TESTING=1` (or pytest)
raised every rate limit to 5000/min. A misconfigured deployment with either variable set would have weakened
authentication or abuse protection. Tests now use real tokens and patch `app.main.RATE_LIMITS` explicitly.
"""

import json
import re
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import main
from app.main import RateLimitMiddleware, app

APP_DIR = Path(__file__).resolve().parent.parent / "app"


def test_app_code_does_not_read_test_environment_switches():
    pattern = re.compile(r"PYTEST_CURRENT_TEST|getenv\(\s*[\"']TESTING[\"']|environ(\.get)?\(?\s*\[?[\"']TESTING[\"']")
    offenders = [
        f"{path.relative_to(APP_DIR.parent)}:{lineno}"
        for path in APP_DIR.rglob("*.py")
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if pattern.search(line)
    ]
    assert offenders == []


def test_terminal_websocket_denies_tokenless_connection_under_pytest():
    # pytest sets PYTEST_CURRENT_TEST for this test: it must not grant access.
    with TestClient(app) as client:
        closed_with_policy_violation = False
        try:
            with client.websocket_connect("/api/v1/terminal/ws") as ws:
                denied = json.loads(ws.receive_text())
                assert "Access Denied" in denied["data"]
                ws.receive_text()
        except WebSocketDisconnect as exc:
            closed_with_policy_violation = exc.code == 1008
        assert closed_with_policy_violation


def test_terminal_websocket_accepts_real_stream_token(admin_stream_token):
    with TestClient(app) as client:
        with client.websocket_connect(f"/api/v1/terminal/ws?token={admin_stream_token}") as ws:
            welcome = json.loads(ws.receive_text())
            assert "ZELQORA Fleet Console" in welcome["data"]


def test_testing_env_var_does_not_raise_rate_limits(monkeypatch):
    from app.config import settings

    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setattr(settings, "REDIS_URL", None)
    monkeypatch.setattr(main, "RATE_LIMITS", dict(main.DEFAULT_RATE_LIMITS))

    mini_app = FastAPI()
    mini_app.add_middleware(RateLimitMiddleware)

    @mini_app.post("/api/v1/auth/login")
    def _login():
        return {"ok": True}

    client = TestClient(mini_app)
    limit = main.DEFAULT_RATE_LIMITS["auth"]
    assert all(client.post("/api/v1/auth/login").status_code == 200 for _ in range(limit))
    assert client.post("/api/v1/auth/login").status_code == 429
