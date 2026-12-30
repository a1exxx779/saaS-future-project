"""A deployment that waited forever (30 December 2026): every open page held a database connection with a read lock on
`users`, and the new version's migration had to change that table while the old version still served."""

import asyncio
import threading
import time
import uuid

import pytest
from sqlalchemy import create_engine, inspect, pool, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app import single_service
from app.core.security import create_access_token
from app.db.database import DATABASE_URL, SessionLocal, engine, get_db, get_engine_kwargs, sqlalchemy_engine_url
from app.db.models import UserDB
from app.main import app

ON_POSTGRESQL = engine.dialect.name == "postgresql"


# --------------------------------------------------------------------------- live streams


def test_an_open_live_stream_keeps_no_database_connection():
    user_id = f"usr-{uuid.uuid4().hex[:10]}"
    with SessionLocal() as db:
        db.add(UserDB(id=user_id, email=f"{user_id}@x.io", hashed_password="x", org_id="org-default", role="viewer"))
        db.commit()
    token = create_access_token({"sub": user_id, "email": f"{user_id}@x.io", "org_id": "org-default", "role": "viewer"})
    # Connections of its own, so that nothing else in the process counts.
    own = create_engine(sqlalchemy_engine_url(DATABASE_URL), **get_engine_kwargs(DATABASE_URL))
    sessions = sessionmaker(autocommit=False, autoflush=False, bind=own)
    held = {}

    def own_db():
        db = sessions()
        try:
            yield db
        finally:
            held["when it ended"] = True
            db.close()

    async def open_page():
        gone, asked = asyncio.Event(), []

        async def receive():
            if not asked:
                asked.append(True)
                return {"type": "http.request", "body": b"", "more_body": False}
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.start":
                held["status"] = message["status"]
            elif message.get("body") and "open" not in held:
                assert "when it ended" not in held  # the request goes on, and its session with it
                held["open"] = own.pool.checkedout()
                gone.set()

        await asyncio.wait_for(app({
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
            "path": "/api/v1/stream/events", "raw_path": b"/api/v1/stream/events", "root_path": "", "query_string": b"",
            "headers": [(b"host", b"testserver"), (b"authorization", f"Bearer {token}".encode())],
            "client": ("127.0.0.1", 1), "server": ("testserver", 80), "state": {},
        }, receive, send), 20)

    before = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    app.dependency_overrides[get_db] = own_db
    try:
        asyncio.run(open_page())
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(before)
        own.dispose()
    assert (held["status"], held["open"]) == (200, 0)


# --------------------------------------------------------------------------- when to try again


class _Refused(Exception):
    def __init__(self, pgcode):
        self.pgcode = pgcode


@pytest.fixture
def upgrades(monkeypatch):
    """What `alembic upgrade` answers, one after the other, and the waits in between."""
    answers, seen = [], []

    def upgrade(cfg, revision):
        seen.append((revision, cfg.attributes["lock_timeout_ms"]))
        code = answers.pop(0) if answers else None
        if code:
            raise OperationalError("ALTER TABLE", {}, _Refused(code))

    monkeypatch.setattr("alembic.command.upgrade", upgrade)
    monkeypatch.setattr(single_service, "end_connections_left_open", lambda: seen.append("ended") or 1)
    monkeypatch.setattr(single_service, "RETRY_SECONDS", 0)
    return answers, seen


def test_a_migration_that_could_not_get_a_table_is_tried_again(upgrades, capsys):
    answers, seen = upgrades
    answers += ["55P03", "55P03"]
    single_service.migrate()
    assert seen == [("head", 5000), "ended", ("head", 5000), "ended", ("head", 5000)]
    assert "waits for a table another connection uses" in capsys.readouterr().err


def test_any_other_failure_stops_the_start_at_once(upgrades):
    answers, seen = upgrades
    answers += ["42703"]
    with pytest.raises(OperationalError):
        single_service.migrate()
    assert seen == [("head", 5000)]


def test_it_gives_up_in_the_end_and_says_why(upgrades, monkeypatch):
    answers, seen = upgrades
    answers += ["55P03"] * 3
    monkeypatch.setattr(single_service, "GIVE_UP_AFTER_SECONDS", 0)
    with pytest.raises(OperationalError):
        single_service.migrate()
    assert seen == [("head", 5000)]


# --------------------------------------------------------------------------- the real thing, on PostgreSQL


@pytest.fixture
def old_version(monkeypatch):
    """A database of its own at the version before, which `migrate` is pointed at."""
    from alembic.config import Config

    from alembic import command

    name = f"stuck_{uuid.uuid4().hex[:8]}"
    server = create_engine(engine.url, isolation_level="AUTOCOMMIT", poolclass=pool.NullPool)
    with server.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = engine.url.set(database=name)
    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    cfg = Config(str(single_service.BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(single_service.BACKEND_DIR / "alembic"))
    command.upgrade(cfg, "037_git_repositories")
    monkeypatch.setattr(single_service, "LOCK_TIMEOUT_MS", 300)
    monkeypatch.setattr(single_service, "RETRY_SECONDS", 0.2)
    app_engine = create_engine(url, poolclass=pool.NullPool)
    yield app_engine
    app_engine.dispose()
    with server.connect() as conn:
        conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))


def _migrated(app_engine):
    return "role_from_group" in {c["name"] for c in inspect(app_engine).get_columns("users")}


@pytest.mark.skipif(not ON_POSTGRESQL, reason="SQLite has no such locks")
def test_a_connection_left_open_is_ended_and_the_migration_goes_through(old_version, monkeypatch):
    monkeypatch.setattr(single_service, "LEFT_OPEN_SECONDS", 1)
    page = old_version.connect()
    page.execute(text("SELECT id FROM users")).all()  # and nothing after it: what an open page did
    time.sleep(1.2)
    single_service.migrate()
    assert _migrated(old_version)
    with pytest.raises(OperationalError):
        page.execute(text("SELECT 1"))
    page.invalidate()


@pytest.mark.skipif(not ON_POSTGRESQL, reason="SQLite has no such locks")
def test_a_connection_at_work_is_waited_for_and_nobody_waits_long_behind_the_migration(old_version, monkeypatch):
    monkeypatch.setattr(single_service, "LEFT_OPEN_SECONDS", 1)
    monkeypatch.setattr(single_service, "RETRY_SECONDS", 1)
    worked, longest = [], []

    def backup():
        with old_version.connect() as conn:
            conn.execute(text("SELECT id FROM users")).all()
            worked.append(conn.execute(text("SELECT count(*) FROM (SELECT pg_sleep(4)) AS busy")).scalar())

    def visitor():
        for _ in range(12):
            start = time.monotonic()
            with old_version.connect() as conn:
                conn.execute(text("SELECT id FROM users")).all()
            longest.append(time.monotonic() - start)
            time.sleep(0.2)

    threads = [threading.Thread(target=backup), threading.Thread(target=visitor)]
    threads[0].start()
    time.sleep(0.5)
    threads[1].start()
    single_service.migrate()
    for thread in threads:
        thread.join()
    assert worked == [1] and _migrated(old_version)
    assert max(longest) < 2  # the lock wait is 0.3 seconds here
