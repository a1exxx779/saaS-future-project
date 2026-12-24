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


# Any way app code could detect "running under tests": the pytest env var, a TESTING flag (env var, setting or
# attribute, in any spelling of the lookup), or pytest being imported.
TEST_SWITCH = re.compile(r"PYTEST_CURRENT_TEST|\bTESTING\b|[\"']pytest[\"']\s+in\s+sys\.modules|\bimport\s+pytest\b")


def _app_lines_matching(pattern: re.Pattern, *, skip: tuple[str, ...] = ()) -> list[str]:
    return [
        f"{path.relative_to(APP_DIR.parent).as_posix()}:{lineno}"
        for path in APP_DIR.rglob("*.py")
        if path.relative_to(APP_DIR.parent).as_posix() not in skip
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if pattern.search(line)
    ]


def test_switch_pattern_catches_known_bypass_shapes():
    for shape in [
        'is_pytest = "PYTEST_CURRENT_TEST" in os.environ',
        'is_testing = "TESTING" in os.environ',
        'os.environ["TESTING"]',
        "os.environ.get('TESTING')",
        'os.getenv("TESTING", "")',
        "settings.TESTING",
        'if "pytest" in sys.modules:',
        "import pytest",
    ]:
        assert TEST_SWITCH.search(shape), shape
    assert not TEST_SWITCH.search("is_test: bool = False")  # the "send test alert" feature is legitimate


def test_app_code_does_not_read_test_environment_switches():
    assert _app_lines_matching(TEST_SWITCH) == []


def test_dev_environment_names_are_defined_once_and_exclude_test():
    from app.core.egress import is_strict_environment
    from app.core.secret_policy import DEV_ENV_NAMES, is_dev_environment

    assert DEV_ENV_NAMES == {"development", "dev", "local"}
    for name in ["test", "testing", "staging", "prod", "production", "qa", ""]:
        assert not is_dev_environment(name), name
        assert is_strict_environment(name) is (name != "")  # "" falls back to the ENVIRONMENT variable
    assert is_dev_environment(" Development ")

    # No module keeps its own copy of the list (copies drifted before and all included "test").
    copies = _app_lines_matching(re.compile(r"[{(\[]\s*[\"']development[\"']\s*,"), skip=("app/core/secret_policy.py",))
    assert copies == []


def test_environment_test_gets_production_protections(monkeypatch):
    from app.api.auth import get_auth_options
    from app.core.security import DEFAULT_DEV_SECRET, validate_jwt_secret_config
    from app.main import _api_docs_enabled

    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.delenv("API_DOCS_ENABLED", raising=False)
    assert get_auth_options() == {"demo_login": False, "invite_only": False}
    assert _api_docs_enabled() is False
    try:
        validate_jwt_secret_config("test", DEFAULT_DEV_SECRET)
    except RuntimeError as exc:
        assert "JWT_SECRET_KEY" in str(exc)
    else:
        raise AssertionError("the public development JWT secret must be refused when ENVIRONMENT=test")

    with TestClient(app) as client:
        assert client.get("/metrics").status_code == 401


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
