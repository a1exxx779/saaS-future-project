"""One process-wide switch that skips Redis for a few seconds after it fails.

Every Redis use on a request (rate limits, token revocation, login lockout, the response cache, the replay guard,
the diagnosis cache, live events, the analysis queue) already falls back when Redis fails. But each call first waits
for its connect timeout and the client's retries: with Redis down or not answering, every API request, `/healthz`
included, took about 1.5 s more and an agent push 3 to 6 s (QA-018). Kubernetes' default liveness timeout is 1 s.

After a failure, `redis_usable()` is False for COOLDOWN_SECONDS: callers go straight to their fallback, exactly as
if the call had failed. The first call after that tries Redis again, and fails it again if Redis is still down.
The leader lock doesn't use this: it fails closed on its own schedule.
"""

from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger("zelqora.redis")

COOLDOWN_SECONDS = 5.0

_lock = threading.Lock()
_skip_until = 0.0


def redis_usable() -> bool:
    """False while Redis is skipped after a failure."""
    return time.monotonic() >= _skip_until


def redis_failed(component: str, exc: BaseException) -> None:
    """Records a Redis failure: Redis is skipped by every caller in this process for COOLDOWN_SECONDS."""
    global _skip_until
    with _lock:
        was_usable = time.monotonic() >= _skip_until
        _skip_until = time.monotonic() + COOLDOWN_SECONDS
    if was_usable:
        logger.warning("Redis failed in %s (%s): using the fallbacks for %.0f s", component, exc, COOLDOWN_SECONDS)
        from app.core.observability import metrics_registry

        metrics_registry.inc_error("redis_unavailable")


def reset() -> None:
    """Forgets past failures (tests)."""
    global _skip_until
    with _lock:
        _skip_until = 0.0
