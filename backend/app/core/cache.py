import json
import logging
import os
import time
from typing import Any, Optional

logger = logging.getLogger("response_cache")


def clusters_list_key(org_id: str, page: Optional[str] = None) -> str:
    """Cache key of an org's cluster list; each page is `<key>:<page>`, so invalidating the org's list drops them all."""
    key = f"clusters_list_{org_id}"
    return f"{key}:{page}" if page else key


class InMemoryCache:
    def __init__(self, default_ttl_seconds: int = 15):
        self.default_ttl = default_ttl_seconds
        self._cache: dict[str, tuple[Any, float]] = {}

    def get(self, key: str) -> Optional[Any]:
        if key in self._cache:
            data, expires_at = self._cache[key]
            if time.time() < expires_at:
                return data
            else:
                del self._cache[key]
        return None

    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None):
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
        expires_at = time.time() + ttl
        self._cache[key] = (value, expires_at)

    def delete(self, key: str):
        self._cache.pop(key, None)

    def invalidate_cluster(self, cluster_id: str, org_id: Optional[str] = None):
        """Invalidates only cache entries belonging to a specific cluster (and every page of its org's list view)."""
        list_key = clusters_list_key(org_id) if org_id else None
        keys_to_delete = [
            k
            for k in list(self._cache.keys())
            if k.endswith(f"_{cluster_id}")
            or f"_{cluster_id}_" in k
            or (list_key and (k == list_key or k.startswith(list_key + ":")))
            or (list_key is None and k.startswith("clusters_list_"))
        ]
        for k in keys_to_delete:
            self._cache.pop(k, None)

    def clear(self):
        self._cache.clear()


def _glob_escape(value: str) -> str:
    """Escapes Redis glob characters so an ID is matched literally."""
    return "".join("\\" + ch if ch in "*?[]\\" else ch for ch in value)


class SharedResponseCache(InMemoryCache):
    """The API's response cache: in Redis when REDIS_URL is set, so every API process (and the worker, which
    invalidates after analysing telemetry) sees the same entries; in this process's memory otherwise.

    With Redis configured, a Redis error is a cache miss and never falls back to memory: an entry kept in one
    process's memory couldn't be invalidated by the others and would be served stale.
    """

    PREFIX = "zelqora:cache:"

    def __init__(self, default_ttl_seconds: int = 15):
        super().__init__(default_ttl_seconds)
        self._redis_url: Optional[str] = None
        self._redis_client: Any = None

    def _redis(self) -> Any:
        url = (os.getenv("REDIS_URL") or "").strip()
        if not url:
            return None
        if self._redis_client is None or url != self._redis_url:
            import redis

            self._redis_client = redis.Redis.from_url(url, socket_connect_timeout=0.3, socket_timeout=0.3)
            self._redis_url = url
        return self._redis_client

    def _failed(self, operation: str, exc: Exception) -> None:
        logger.warning("Redis response cache %s failed (%s); serving uncached", operation, exc)
        from app.core.observability import metrics_registry
        from app.core.redis_breaker import redis_failed

        metrics_registry.inc_error("response_cache_redis")
        redis_failed("response cache", exc)

    @staticmethod
    def _skipped() -> bool:
        """Redis just failed: a miss, a write or delete not made (never this process's memory, see the class)."""
        from app.core.redis_breaker import redis_usable

        return not redis_usable()

    def get(self, key: str) -> Optional[Any]:
        client = self._redis()
        if client is None:
            return super().get(key)
        if self._skipped():
            return None
        try:
            raw = client.get(self.PREFIX + key)
        except Exception as exc:
            self._failed("read", exc)
            return None
        return json.loads(raw) if raw else None

    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None):
        client = self._redis()
        if client is None:
            return super().set(key, value, ttl_seconds)
        if self._skipped():
            return
        from fastapi.encoders import jsonable_encoder

        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
        try:
            client.set(self.PREFIX + key, json.dumps(jsonable_encoder(value)), ex=max(1, int(ttl)))
        except Exception as exc:
            self._failed("write", exc)

    def delete(self, key: str):
        client = self._redis()
        if client is None:
            return super().delete(key)
        if self._skipped():
            return
        try:
            client.delete(self.PREFIX + key)
        except Exception as exc:
            self._failed("delete", exc)

    def _delete_matching(self, client: Any, patterns: list[str]) -> None:
        keys = {k for pattern in patterns for k in client.scan_iter(match=self.PREFIX + pattern, count=500)}
        if keys:
            client.delete(*keys)

    def invalidate_cluster(self, cluster_id: str, org_id: Optional[str] = None):
        client = self._redis()
        if client is None:
            return super().invalidate_cluster(cluster_id, org_id)
        if self._skipped():
            return  # the entries expire within their TTL, as when the delete fails
        cid = _glob_escape(cluster_id)
        patterns = [f"*_{cid}", f"*_{cid}_*"]
        if org_id:
            list_key = _glob_escape(clusters_list_key(org_id))
            patterns += [list_key, list_key + ":*"]
        else:
            patterns.append("clusters_list_*")
        try:
            self._delete_matching(client, patterns)
        except Exception as exc:
            # The entries expire within their TTL (at most a few seconds for cluster views).
            self._failed("invalidate", exc)

    def clear(self):
        super().clear()
        client = self._redis()
        if client is None or self._skipped():
            return
        try:
            self._delete_matching(client, ["*"])
        except Exception as exc:
            self._failed("clear", exc)


response_cache = SharedResponseCache(default_ttl_seconds=15)
