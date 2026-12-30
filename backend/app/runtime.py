"""Starting and stopping what a process runs, by role (see app.core.process_role). Used by the API's lifespan
(app.main) and by the worker entrypoint (app.worker)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Optional

from app.api.telemetry_routes import broadcaster
from app.core.process_role import runs_background_jobs
from app.core.secret_policy import check_database_password, is_dev_environment
from app.db.database import DATABASE_URL, engine, init_db
from app.db.schema_check import check_schema_current
from app.services.analysis_worker import analysis_worker
from app.services.poller import poller_service
from app.services.server_watch import watch

logger = logging.getLogger(__name__)

_watching: Optional[asyncio.Task] = None


def prepare_database() -> None:
    """Development creates the schema itself; everywhere else the migrations must already have run."""
    if not is_dev_environment():
        check_database_password(DATABASE_URL)
    init_db()
    if not is_dev_environment():
        check_schema_current(engine)


async def start_services(role: str) -> None:
    global _watching
    # Live events: an API process relays events from Redis to its SSE clients; a worker publishes there.
    await broadcaster.start()
    if runs_background_jobs(role):
        poller_service.start()
        await analysis_worker.start()
    else:
        # An API process never takes jobs from the shared queue, but still runs any job it had to keep locally
        # because Redis couldn't be reached when it was queued.
        await analysis_worker.start(consume_shared_queue=False)
    _watching = asyncio.create_task(watch(role))
    logger.info("ZELQORA %s process started", role)


async def stop_services(role: str) -> None:
    global _watching
    if _watching is not None:
        _watching.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await _watching
        _watching = None
    await analysis_worker.stop()
    if runs_background_jobs(role):
        poller_service.stop()
    await broadcaster.close()
    logger.info("ZELQORA %s process stopped", role)
