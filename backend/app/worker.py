"""The background worker process: `python -m app.worker` (ZELQORA_ROLE=worker).

It polls clusters, runs scheduled jobs (metrics purge, audit anchors) and the telemetry analysis jobs the API
queues in Redis, without serving HTTP. `python -m app.worker --check-health` exits 0 while the worker's heartbeat
file is fresh, for a container health check.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
import time
from pathlib import Path

from app.core.observability import configure_structured_logging, init_worker_tracing, shutdown_opentelemetry
from app.core.process_role import ProcessRoleError, check_role_config, process_role
from app.db.schema_check import SchemaNotCurrentError

logger = logging.getLogger("zelqora.worker")

HEARTBEAT_INTERVAL_SECONDS = 10
HEARTBEAT_MAX_AGE_SECONDS = 60


def heartbeat_file() -> Path:
    return Path(os.getenv("WORKER_HEARTBEAT_FILE") or "/tmp/zelqora-worker-heartbeat")


def check_health(path: Path | None = None, now: float | None = None) -> bool:
    """True when the heartbeat file was written within HEARTBEAT_MAX_AGE_SECONDS."""
    path = path or heartbeat_file()
    try:
        age = (now if now is not None else time.time()) - path.stat().st_mtime
    except OSError:
        return False
    return age <= HEARTBEAT_MAX_AGE_SECONDS


def resolve_role() -> str:
    """The worker runs as ZELQORA_ROLE=worker; unset means worker, any other role is a mistake."""
    if not (os.getenv("ZELQORA_ROLE") or "").strip():
        os.environ["ZELQORA_ROLE"] = "worker"
    role = process_role()
    if role != "worker":
        raise ProcessRoleError(f"`python -m app.worker` runs the worker role, but ZELQORA_ROLE is {role!r}")
    check_role_config(role)
    return role


async def _heartbeat(stop: asyncio.Event, path: Path) -> None:
    while not stop.is_set():
        try:
            path.touch()
        except OSError as exc:
            logger.warning("Could not write the worker heartbeat file %s: %s", path, exc)
        try:
            await asyncio.wait_for(stop.wait(), timeout=HEARTBEAT_INTERVAL_SECONDS)
        except asyncio.TimeoutError:
            pass


def _install_stop_handlers(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):  # Windows event loops have no signal handlers
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))


async def run_worker(stop: asyncio.Event | None = None) -> None:
    from app.db.database import engine
    from app.runtime import prepare_database, start_services, stop_services

    role = resolve_role()
    prepare_database()
    init_worker_tracing(engine=engine)
    stop = stop or asyncio.Event()
    _install_stop_handlers(stop)
    await start_services(role)
    path = heartbeat_file()
    try:
        await _heartbeat(stop, path)
    finally:
        await stop_services(role)
        shutdown_opentelemetry()
        try:
            path.unlink()
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ZELQORA background worker")
    parser.add_argument("--check-health", action="store_true", help="exit 0 if the worker's heartbeat is fresh")
    args = parser.parse_args(argv)
    if args.check_health:
        return 0 if check_health() else 1

    configure_structured_logging()
    try:
        asyncio.run(run_worker())
    except (ProcessRoleError, SchemaNotCurrentError) as exc:
        # A configuration problem: say what to fix instead of printing a traceback.
        logger.error("%s", exc)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
