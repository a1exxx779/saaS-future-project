"""ZELQORA as one service (Render's free plan): the website served by the API process, and the start command."""

import base64
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app import single_service
from app.core.client_ip import client_ip
from app.core.website import SECURITY_HEADERS, serve_website
from app.db.models import Base, OrganizationDB, UserDB

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
PAGE = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


def _build(folder: Path) -> Path:
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html><title>ZELQORA</title>", encoding="utf-8")
    (folder / "assets" / "index-abc123.js").write_text("export const a = 1;", encoding="utf-8")
    return folder


@pytest.fixture
def site(tmp_path):
    (tmp_path / "secret.txt").write_text("outside the website", encoding="utf-8")
    app = FastAPI()

    @app.get("/api/v1/things")
    def things():
        return {"things": []}

    @app.get("/healthz")
    def healthz():
        return {"status": "pass"}

    serve_website(app, str(_build(tmp_path / "dist")))
    return TestClient(app)


# --- the website --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/", "/clusters", "/auth/reset-password?token=abc", "/incidents/123"])
def test_every_page_of_the_app_opens_from_its_own_address(site, path):
    answer = site.get(path, headers=PAGE)
    assert answer.status_code == 200
    assert "<title>ZELQORA</title>" in answer.text
    assert answer.headers["cache-control"] == "no-cache"


def test_the_api_answers_as_it_does_without_the_website(site):
    assert site.get("/api/v1/things").json() == {"things": []}
    assert site.get("/healthz", headers=PAGE).json() == {"status": "pass"}
    # The app's own calls to an address that doesn't exist get JSON, not a page.
    missing = site.get("/api/v1/nothing", headers={"Accept": "application/json, text/plain, */*"})
    assert (missing.status_code, missing.json()) == (404, {"detail": "Not Found"})
    assert site.post("/api/v1/nothing").status_code in (404, 405)
    assert site.post("/api/v1/things").status_code == 405
    # A slash at the end still leads to the route, not to the website.
    assert site.get("/api/v1/things/", headers=PAGE).json() == {"things": []}


def test_hashed_files_are_kept_and_a_missing_one_is_not_answered_with_the_page(site):
    script = site.get("/assets/index-abc123.js")
    assert script.status_code == 200
    assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
    again = site.get("/assets/index-abc123.js", headers={"If-None-Match": script.headers["etag"]})
    assert again.status_code == 304
    gone = site.get("/assets/index-old.js")
    assert gone.status_code == 404
    assert "cache-control" not in gone.headers


@pytest.mark.parametrize(
    "path", ["/../secret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt", "/..%5csecret.txt", "/%00"]
)
def test_nothing_outside_the_website_is_served(site, path):
    answer = site.get(path)
    assert answer.status_code == 404
    assert "outside" not in answer.text


def test_a_folder_without_a_website_stops_the_start(tmp_path):
    with pytest.raises(RuntimeError):
        serve_website(FastAPI(), str(tmp_path))


def test_the_headers_are_the_ones_nginx_sends(site):
    nginx = (REPO / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    wanted = dict(re.findall(r'add_header (\S+) "([^"]*)" always;', nginx))
    policy = wanted.pop("Content-Security-Policy")
    assert SECURITY_HEADERS == wanted
    for path in ("/", "/assets/index-abc123.js", "/api/v1/things", "/api/v1/nothing"):
        answer = site.get(path, headers={"Host": "zelqora.example:8443"})
        assert answer.headers["content-security-policy"] == policy
        assert {name: answer.headers[name] for name in wanted} == wanted


@pytest.mark.parametrize("host", ["", "a b", "x; script-src *", "evil.example wss://other.example", "[::1]:8000"])
def test_the_host_header_cannot_write_into_the_policy(site, host):
    policy = site.get("/").headers["content-security-policy"]
    assert "connect-src 'self'; img-src" in policy
    assert site.get("/", headers={"Host": host}).headers["content-security-policy"] == policy


# --- the start command --------------------------------------------------------------------------------------------


@pytest.fixture
def accounts(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    monkeypatch.setattr("app.db.database.SessionLocal", sessions)
    yield sessions
    engine.dispose()


def _first_admin(monkeypatch, email, password):
    monkeypatch.setenv("FIRST_ADMIN_EMAIL", email)
    monkeypatch.setenv("FIRST_ADMIN_PASSWORD", password)
    single_service.create_first_admin()


def test_the_first_account_is_an_admin_and_is_made_once(monkeypatch, accounts):
    _first_admin(monkeypatch, "owner@example.com", base64.b64encode(os.urandom(32)).decode())
    with accounts() as db:
        user = db.query(UserDB).one()
        assert (user.email, user.role) == ("owner@example.com", "admin")
        assert db.query(OrganizationDB).count() == 1
    # Not left where the running app, or anything it starts, could read it.
    assert "FIRST_ADMIN_PASSWORD" not in os.environ and "FIRST_ADMIN_EMAIL" not in os.environ

    _first_admin(monkeypatch, "somebody-else@example.com", base64.b64encode(os.urandom(32)).decode())
    with accounts() as db:
        assert [u.email for u in db.query(UserDB)] == ["owner@example.com"]


def test_a_restart_does_not_bring_the_first_password_back(monkeypatch, accounts):
    _first_admin(monkeypatch, "owner@example.com", "the-generated-first-password-1")
    with accounts() as db:
        user = db.query(UserDB).one()
        user.hashed_password = "changed by the user"
        db.commit()
    _first_admin(monkeypatch, "owner@example.com", "the-generated-first-password-1")
    with accounts() as db:
        assert db.query(UserDB).one().hashed_password == "changed by the user"


@pytest.mark.parametrize(
    ("email", "password", "missing"),
    [
        ("", "a-long-enough-password-1", "FIRST_ADMIN_EMAIL"),
        ("owner@example.com", "", "FIRST_ADMIN_PASSWORD"),
        ("", "", "FIRST_ADMIN_EMAIL and FIRST_ADMIN_PASSWORD"),
    ],
)
def test_without_both_settings_no_account_is_made_and_the_log_says_so(monkeypatch, accounts, capsys, email, password, missing):
    _first_admin(monkeypatch, email, password)
    with accounts() as db:
        assert db.query(UserDB).count() == 0
    message = capsys.readouterr().err
    assert f"because {missing} is not set" in message
    assert "a-long-enough-password-1" not in message


def test_no_warning_once_there_is_an_account(monkeypatch, accounts, capsys):
    _first_admin(monkeypatch, "owner@example.com", "the-generated-first-password-1")
    _first_admin(monkeypatch, "", "")
    assert capsys.readouterr().err == ""


def test_a_refused_first_account_stops_the_start_and_says_why(monkeypatch, accounts, capsys):
    monkeypatch.setattr(single_service, "migrate", lambda: None)
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: pytest.fail("the app must not start"))
    monkeypatch.setenv("FIRST_ADMIN_EMAIL", "not-an-address")
    monkeypatch.setenv("FIRST_ADMIN_PASSWORD", "a-long-enough-password-1")
    assert single_service.main() == 1
    message = capsys.readouterr().err
    assert "could not be created" in message
    assert "a-long-enough-password-1" not in message


def test_the_public_address_is_the_hosts_own_unless_another_is_set(monkeypatch):
    # setenv first, so that what the function writes is undone after the test.
    for name in ("SAML_SP_BASE_URL", "CORS_ORIGINS", "RENDER_EXTERNAL_URL"):
        monkeypatch.setenv(name, "")
    single_service.set_public_address()
    assert os.environ["SAML_SP_BASE_URL"] == ""

    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://zelqora.onrender.com/")
    single_service.set_public_address()
    assert os.environ["SAML_SP_BASE_URL"] == os.environ["CORS_ORIGINS"] == "https://zelqora.onrender.com"

    monkeypatch.setenv("SAML_SP_BASE_URL", "https://app.example.com")
    monkeypatch.setenv("CORS_ORIGINS", "")
    single_service.set_public_address()
    assert os.environ["SAML_SP_BASE_URL"] == os.environ["CORS_ORIGINS"] == "https://app.example.com"


def _get(url, **headers):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5) as answer:
            return answer.status, answer.headers, answer.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read().decode()


def test_one_command_migrates_an_empty_database_and_serves_website_and_api(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    secret = lambda: base64.b64encode(os.urandom(32)).decode()  # noqa: E731
    password = secret()
    env = {k: v for k, v in os.environ.items() if k not in ("REDIS_URL", "CORS_ORIGINS", "SAML_SP_BASE_URL")} | {
        "ENVIRONMENT": "production", "PYTHONPATH": str(BACKEND), "PORT": str(port), "WEB_CONCURRENCY": "3",
        "DATABASE_URL": f"sqlite:///{(tmp_path / 'one.db').as_posix()}", "ZELQORA_ROLE": "all",
        "JWT_SECRET_KEY": secret(), "ZELQORA_ENC_KEY": secret(), "ACTION_SIGNING_PRIVATE_KEY": secret(),
        "FIRST_ADMIN_EMAIL": "owner@example.com", "FIRST_ADMIN_PASSWORD": password,
        "RENDER_EXTERNAL_URL": "https://zelqora.onrender.com", "FRONTEND_DIST_DIR": str(_build(tmp_path / "dist")),
    }
    base = f"http://127.0.0.1:{port}"
    log = tmp_path / "out.log"
    with log.open("wb") as out:
        # Another working directory than the backend's: the command must not depend on it.
        service = subprocess.Popen([sys.executable, "-m", "app.single_service"], env=env, cwd=tmp_path, stdout=out, stderr=out)
    try:
        for _ in range(240):
            assert service.poll() is None, log.read_text(errors="replace")[-3000:]
            try:
                if _get(f"{base}/readyz")[0] == 200:
                    break
            except OSError:
                time.sleep(0.25)
        else:
            pytest.fail(log.read_text(errors="replace")[-3000:])

        status, headers, body = _get(f"{base}/", Accept="text/html")
        assert (status, "<title>ZELQORA</title>" in body) == (200, True)
        assert "default-src 'self'" in headers["Content-Security-Policy"]
        assert json.loads(_get(f"{base}/api/v1/system/status")[2])["poller"] == "running"
        assert "ZELQORA" in _get(f"{base}/agent.py")[2]
        assert _get(f"{base}/metrics")[0] in (401, 403)

        login = urllib.request.Request(
            f"{base}/api/v1/auth/login", data=json.dumps({"email": "owner@example.com", "password": password}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(login, timeout=10) as answer:
            assert json.loads(answer.read())["access_token"]
        assert password not in log.read_text(errors="replace")
        # One process, although WEB_CONCURRENCY asked for three.
        assert "Started parent process" not in log.read_text(errors="replace")
    finally:
        service.terminate()
        service.wait(timeout=20)
    engine = create_engine(env["DATABASE_URL"])
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM users")).scalar() == 1
    engine.dispose()


# --- render.yaml --------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def blueprint():
    return yaml.safe_load((REPO / "render.yaml").read_text(encoding="utf-8"))


def test_the_blueprint_costs_nothing_and_holds_no_secret(blueprint):
    service, database = blueprint["services"][0], blueprint["databases"][0]
    assert [service["plan"], database["plan"]] == ["free", "free"]
    assert service["region"] == database["region"] == "frankfurt"
    assert database["ipAllowList"] == []
    env = {e["key"]: e for e in service["envVars"]}
    for key in ("JWT_SECRET_KEY", "ZELQORA_ENC_KEY", "ACTION_SIGNING_PRIVATE_KEY", "FIRST_ADMIN_PASSWORD"):
        assert env[key] == {"key": key, "generateValue": True}
    assert env["FIRST_ADMIN_EMAIL"] == {"key": "FIRST_ADMIN_EMAIL", "sync": False}
    assert env["OPERATOR_EMAILS"] == {"key": "OPERATOR_EMAILS", "sync": False}
    assert env["ENVIRONMENT"]["value"] == "production"
    assert env["SIGNUP_INVITE_ONLY"]["value"] == "true"
    assert env["KUBECONFIG_CLUSTERS_ENABLED"]["value"] == "false"
    assert (REPO / service["dockerfilePath"]).exists()


def test_every_merge_that_passes_ci_is_deployed(blueprint):
    service = blueprint["services"][0]
    assert service["autoDeployTrigger"] == "checksPass"
    # A filter made Render skip merges whose last commit was outside it, together with the app changes before it.
    assert "buildFilter" not in service


def test_a_visitor_cannot_choose_their_address_through_renders_proxies(blueprint, monkeypatch):
    trusted = next(e["value"] for e in blueprint["services"][0]["envVars"] if e["key"] == "TRUSTED_PROXY_IPS")
    assert "*" not in trusted and " " not in trusted and "0.0.0.0/0" not in trusted
    monkeypatch.setenv("TRUSTED_PROXY_IPS", trusted)

    def address(peer, forwarded):
        headers = [(b"x-forwarded-for", forwarded.encode())]
        return client_ip(Request({"type": "http", "method": "GET", "path": "/", "headers": headers, "client": (peer, 1)}))

    # What the visitor wrote themselves, the visitor, Cloudflare, Render's own hop.
    assert address("10.204.1.7", "6.6.6.6, 203.0.113.9, 172.68.10.4, 10.16.2.3") == "203.0.113.9"
    assert address("10.204.1.7", "6.6.6.6, 203.0.113.9, 172.68.10.4") == "203.0.113.9"
    assert address("10.204.1.7", "2001:db8::9, 2a06:98c0::5") == "2001:db8::9"
    # Anybody who reaches the app without the proxies is taken for who they are.
    assert address("198.51.100.4", "6.6.6.6") == "198.51.100.4"
