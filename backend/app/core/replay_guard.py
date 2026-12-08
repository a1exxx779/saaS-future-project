"""One-time-use claims for signed requests (webhook replay protection).

`claim_once` returns True the first time a key is seen within `ttl_seconds` and False afterwards. With
REDIS_URL set the claim is shared by every worker (SET NX EX); without it, each process keeps its own
in-memory set, which still stops replays that land on the same worker.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time

logger = logging.getLogger("zelqora.replay_guard")

_SEEN: dict[str, float] = {}
_LOCK = threading.Lock()
_MAX_MEMORY_KEYS = 50_000


def _redis_client():
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url:
        return None
    try:
        import redis

        return redis.Redis.from_url(redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
    except Exception:
        return None


def claim_once(namespace: str, key: str, ttl_seconds: int) -> bool:
    digest = hashlib.sha256(f"{namespace}:{key}".encode("utf-8")).hexdigest()
    r = _redis_client()
    if r is not None:
        try:
            return bool(r.set(f"zelqora:replay:{namespace}:{digest}", "1", nx=True, ex=int(ttl_seconds)))
        except Exception as exc:
            logger.warning("Redis replay guard failed (%s); using in-memory fallback", exc)
    now = time.time()
    with _LOCK:
        if len(_SEEN) > _MAX_MEMORY_KEYS:
            for k in [k for k, exp in _SEEN.items() if exp <= now]:
                _SEEN.pop(k, None)
        exp = _SEEN.get(digest)
        if exp is not None and exp > now:
            return False
        _SEEN[digest] = now + ttl_seconds
        return True
