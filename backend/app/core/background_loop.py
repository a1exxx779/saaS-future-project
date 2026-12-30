"""A second event loop, in a thread of its own, for background work that uses the database.

Database calls here are synchronous. On the server's own event loop such a call stops every request while it waits, and
when it waits for a free connection the requests that hold them can't go on to give them back. Work run here waits
alone. It must not touch what belongs to the server's loop: the live-event queues, for example.
"""

import asyncio
import logging
import threading
from collections.abc import Coroutine
from typing import Any, Optional, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")
STOP_TIMEOUT_SECONDS = 5.0


class BackgroundLoop:
    def __init__(self, name: str):
        self._name = name
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._serve, args=(self._loop,), name=self._name, daemon=True)
        self._thread.start()

    @staticmethod
    def _serve(loop: asyncio.AbstractEventLoop) -> None:
        asyncio.set_event_loop(loop)
        try:
            loop.run_forever()
            left = asyncio.all_tasks(loop)
            for task in left:
                task.cancel()
            # Each closes its database session before the loop goes.
            loop.run_until_complete(asyncio.gather(*left, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
        finally:
            loop.close()

    async def run(self, work: Coroutine[Any, Any, T]) -> T:
        """Runs `work` on this loop and waits for it without holding up the caller's. Cancelling the wait cancels it."""
        if self._loop is None:
            work.close()
            raise RuntimeError(f"The {self._name} loop isn't running.")
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(work, self._loop))

    async def stop(self) -> None:
        loop, thread = self._loop, self._thread
        self._loop = self._thread = None
        if loop is None or thread is None:
            return
        loop.call_soon_threadsafe(loop.stop)
        await asyncio.to_thread(thread.join, STOP_TIMEOUT_SECONDS)
        if thread.is_alive():
            logger.warning("The %s loop didn't stop within %g s", self._name, STOP_TIMEOUT_SECONDS)
