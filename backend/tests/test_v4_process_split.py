"""Audit v4 item 9, part A: the API and the background worker run as separate processes of one image.

ZELQORA_ROLE picks what a process runs (all | api | worker); split roles need Redis; migrations are their own
step, and outside development a process refuses a database whose schema isn't at the migrations' head.
"""

import asyncio
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import runtime, worker
from app.core.process_role import ProcessRoleError, check_role_config, process_role, runs_background_jobs
from app.db.schema_check import SchemaNotCurrentError, check_schema_current
from app.main import app
from app.services import analysis_worker as aw
from app.services.poller import poller_service

BACKEND = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- roles


@pytest.mark.parametrize("value, expected", [(None, "all"), ("", "all"), ("API", "api"), (" worker ", "worker"), ("all", "all")])
def test_role_comes_from_the_environment(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("ZELQORA_ROLE", raising=False)
    else:
        monkeypatch.setenv("ZELQORA_ROLE", value)
    assert process_role() == expected


def test_an_unknown_role_is_an_error_not_a_default(monkeypatch):
    monkeypatch.setenv("ZELQORA_ROLE", "scheduler")
    with pytest.raises(ProcessRoleError, match="must be one of all, api, worker"):
        process_role()


def test_only_all_and_worker_run_background_jobs():
    assert runs_background_jobs("all") and runs_background_jobs("worker")
    assert not runs_background_jobs("api")


@pytest.mark.parametrize("role", ["api", "worker"])
def test_split_roles_need_redis(monkeypatch, role):
    monkeypatch.delenv("REDIS_URL", raising=False)
    with pytest.raises(ProcessRoleError, match="needs REDIS_URL"):
        check_role_config(role)
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    check_role_config(role)


def test_a_single_process_needs_no_redis(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    check_role_config("all")


# --------------------------------------------------------------------------- schema check


def _alembic_cfg(db_url, monkeypatch):
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", db_url)
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    return cfg


def test_schema_check_refuses_an_unmigrated_or_older_database_and_accepts_head(tmp_path, monkeypatch):
    from alembic import command

    db_url = f"sqlite:///{(tmp_path / 'schema.db').as_posix()}"
    engine = create_engine(db_url)
    cfg = _alembic_cfg(db_url, monkeypatch)
    try:
        with pytest.raises(SchemaNotCurrentError, match=r"none \(empty database\).*Run the migrations first"):
            check_schema_current(engine)
        command.upgrade(cfg, "015_system_organizations")
        with pytest.raises(SchemaNotCurrentError, match="015_system_organizations"):
            check_schema_current(engine)
        command.upgrade(cfg, "head")
        check_schema_current(engine)
    finally:
        engine.dispose()


def test_only_development_skips_the_schema_check(monkeypatch):
    calls = []
    monkeypatch.setattr(runtime, "init_db", lambda: calls.append("init_db"))
    monkeypatch.setattr(runtime, "check_schema_current", lambda engine: calls.append("check"))
    monkeypatch.setenv("ENVIRONMENT", "development")
    runtime.prepare_database()
    assert calls == ["init_db"]
    calls.clear()
    monkeypatch.setenv("ENVIRONMENT", "production")
    runtime.prepare_database()
    assert calls == ["init_db", "check"]


# --------------------------------------------------------------------------- the API process


def test_an_api_process_leaves_polling_and_the_shared_queue_to_the_worker(monkeypatch):
    monkeypatch.setenv("ZELQORA_ROLE", "api")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")  # never reached: nothing here takes from the queue
    started = {}
    original_start = aw.analysis_worker.start

    async def spy_start(consume_shared_queue=True):
        started["consume_shared_queue"] = consume_shared_queue
        await original_start(consume_shared_queue=consume_shared_queue)

    monkeypatch.setattr(aw.analysis_worker, "start", spy_start)
    with TestClient(app) as client:
        assert poller_service.is_running is False
        assert aw.analysis_worker.is_running()
        assert started == {"consume_shared_queue": False}
        assert client.get("/readyz").json()["poller"] == "worker"
        assert client.get("/api/v1/system/status").json()["poller"] == "worker"
    assert not aw.analysis_worker.is_running()


def test_a_single_process_still_runs_everything(monkeypatch):
    monkeypatch.delenv("ZELQORA_ROLE", raising=False)
    with TestClient(app) as client:
        assert poller_service.is_running is True
        assert aw.analysis_worker.is_running()
        assert client.get("/readyz").json()["poller"] == "running"
    assert poller_service.is_running is False


@pytest.mark.parametrize("role, redis, message", [("worker", "redis://r:6379/0", "python -m app.worker"), ("api", None, "needs REDIS_URL")])
def test_the_api_refuses_to_start_in_the_wrong_role(monkeypatch, role, redis, message):
    monkeypatch.setenv("ZELQORA_ROLE", role)
    if redis:
        monkeypatch.setenv("REDIS_URL", redis)
    else:
        monkeypatch.delenv("REDIS_URL", raising=False)
    with pytest.raises(ProcessRoleError, match=message):
        with TestClient(app):
            pass


def test_api_runs_only_its_local_jobs_and_never_pops_the_shared_queue(monkeypatch):
    popped, processed = [], []

    class FakeRedis:
        async def rpop(self, key):
            popped.append(key)
            return None

        async def close(self):
            pass

    async def fake_process(job, db=None):
        processed.append(job["cluster_id"])

    monkeypatch.setattr(aw.settings, "REDIS_URL", "redis://r:6379/0")
    monkeypatch.setattr(aw, "process_analysis_job", fake_process)

    async def scenario():
        w = aw.AnalysisWorker()
        w._redis = FakeRedis()
        await w.start(consume_shared_queue=False)
        await w._queue.put({"cluster_id": "kept-locally"})
        for _ in range(50):
            if processed:
                break
            await asyncio.sleep(0.02)
        await w.stop()

        shared = aw.AnalysisWorker()
        shared._redis = FakeRedis()
        await shared.start()
        for _ in range(50):
            if popped:
                break
            await asyncio.sleep(0.02)
        await shared.stop()

    asyncio.run(scenario())
    assert processed == ["kept-locally"]
    assert popped and set(popped) == {aw.ANALYSIS_QUEUE_KEY}  # only the worker-side instance read the shared queue


# --------------------------------------------------------------------------- the worker process


def test_worker_health_follows_its_heartbeat_file(tmp_path):
    beat = tmp_path / "beat"
    assert worker.check_health(beat) is False
    beat.touch()
    assert worker.check_health(beat) is True
    stale = time.time() + worker.HEARTBEAT_MAX_AGE_SECONDS + 5
    assert worker.check_health(beat, now=stale) is False


def test_worker_role_defaults_to_worker_and_refuses_another(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://r:6379/0")
    monkeypatch.setenv("ZELQORA_ROLE", "all")  # so that the role the worker sets itself is undone after the test
    monkeypatch.delenv("ZELQORA_ROLE", raising=False)
    assert worker.resolve_role() == "worker"
    assert os.environ["ZELQORA_ROLE"] == "worker"
    monkeypatch.setenv("ZELQORA_ROLE", "api")
    with pytest.raises(ProcessRoleError, match="runs the worker role"):
        worker.resolve_role()
    monkeypatch.setenv("ZELQORA_ROLE", "worker")
    monkeypatch.delenv("REDIS_URL")
    with pytest.raises(ProcessRoleError, match="needs REDIS_URL"):
        worker.resolve_role()


def test_worker_runs_its_services_until_stopped(monkeypatch, tmp_path):
    beat = tmp_path / "beat"
    monkeypatch.setenv("WORKER_HEARTBEAT_FILE", str(beat))
    monkeypatch.setenv("ZELQORA_ROLE", "worker")
    monkeypatch.setenv("REDIS_URL", "redis://r:6379/0")
    calls = []
    monkeypatch.setattr(runtime, "prepare_database", lambda: calls.append("prepare_database"))

    async def fake_start(role):
        calls.append(f"start:{role}")

    async def fake_stop(role):
        calls.append(f"stop:{role}")

    monkeypatch.setattr(runtime, "start_services", fake_start)
    monkeypatch.setattr(runtime, "stop_services", fake_stop)
    monkeypatch.setattr(worker, "_install_stop_handlers", lambda stop: None)

    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(worker.run_worker(stop))
        for _ in range(50):
            if beat.exists():
                break
            await asyncio.sleep(0.02)
        alive = worker.check_health(beat)
        stop.set()
        await task
        return alive

    assert asyncio.run(scenario()) is True
    assert calls == ["prepare_database", "start:worker", "stop:worker"]
    assert not beat.exists()


def test_worker_exits_with_a_message_on_a_configuration_problem(monkeypatch, caplog):
    monkeypatch.setenv("ZELQORA_ROLE", "api")
    monkeypatch.setattr(worker, "configure_structured_logging", lambda: None)
    with caplog.at_level("ERROR"):
        assert worker.main([]) == 2
    assert "runs the worker role" in caplog.text


def test_worker_health_check_command(monkeypatch, tmp_path):
    beat = tmp_path / "beat"
    monkeypatch.setenv("WORKER_HEARTBEAT_FILE", str(beat))
    assert worker.main(["--check-health"]) == 1
    beat.touch()
    assert worker.main(["--check-health"]) == 0
