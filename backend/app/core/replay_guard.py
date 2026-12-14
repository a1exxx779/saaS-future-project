"""One-time-use claims for signed requests (webhook replay protection).

`claim_once` returns True the first time a key is seen within `ttl_seconds` and False afterwards. With
REDIS_URL set the claim is shared by every worker (SET NX EX); without it, each process keeps its own
in-memory set, which still stops replays that land on the same worker. Claims are kept in memory with Redis too,
so a replay arriving while Redis is down is still refused by the process that saw the original (QA-017).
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
_CLIENTS: dict[str, object] = {}


def _redis_client():
    """One client per URL (it reuses its connections), or None without REDIS_URL or while Redis is skipped."""
    from app.core.redis_breaker import redis_usable

    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url or not redis_usable():
        return None
    client = _CLIENTS.get(redis_url)
    if client is None:
        try:
            import redis

            client = redis.Redis.from_url(redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
        except Exception:
            return None
        _CLIENTS[redis_url] = client
    return client


def _claim_in_memory(digest: str, ttl_seconds: int) -> bool:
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


def claim_once(namespace: str, key: str, ttl_seconds: int) -> bool:
    digest = hashlib.sha256(f"{namespace}:{key}".encode("utf-8")).hexdigest()
    first_here = _claim_in_memory(digest, ttl_seconds)
    r = _redis_client()
    if r is not None:
        try:
            first_anywhere = bool(r.set(f"zelqora:replay:{namespace}:{digest}", "1", nx=True, ex=int(ttl_seconds)))
            return first_anywhere and first_here
        except Exception as exc:
            from app.core.redis_breaker import redis_failed

            logger.warning("Redis replay guard failed (%s); using in-memory fallback", exc)
            redis_failed("replay guard", exc)
    return first_here
