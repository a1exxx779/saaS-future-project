"""The one-click demo admin uses fixed, publicly known credentials, so the login screen may only offer it
when the backend runs in development. /api/v1/auth/options is what the frontend checks."""

import pytest
from fastapi.testclient import TestClient

from app.core.secret_policy import is_dev_environment
from app.main import app


@pytest.mark.parametrize("env", ["development", "dev", "local", " Development "])
def test_demo_login_offered_in_dev_environments(monkeypatch, env):
    monkeypatch.setenv("ENVIRONMENT", env)
    assert is_dev_environment()
    with TestClient(app) as client:
        res = client.get("/api/v1/auth/options")
    assert res.status_code == 200
    assert res.json() == {"demo_login": True, "invite_only": False}


@pytest.mark.parametrize("env", ["production", "staging", "prod", "qa", "test"])
def test_demo_login_hidden_outside_dev(monkeypatch, env):
    monkeypatch.setenv("ENVIRONMENT", env)
    assert not is_dev_environment()
    with TestClient(app) as client:
        res = client.get("/api/v1/auth/options")
    assert res.status_code == 200
    assert res.json() == {"demo_login": False, "invite_only": False}


def test_env_fallback_when_environment_unset(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("ENV", "production")
    assert not is_dev_environment()
    monkeypatch.delenv("ENV", raising=False)
    assert is_dev_environment()


def test_options_endpoint_needs_no_auth(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/auth/options").status_code == 200
    finally:
        app.dependency_overrides.update(prev)
