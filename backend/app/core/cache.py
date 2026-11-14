import logging
import time
from typing import Any, Optional

logger = logging.getLogger("response_cache")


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
        """Invalidates only cache entries belonging to a specific cluster (and its org's list view)."""
        list_key = f"clusters_list_{org_id}" if org_id else None
        keys_to_delete = [
            k
            for k in list(self._cache.keys())
            if k.endswith(f"_{cluster_id}")
            or f"_{cluster_id}_" in k
            or (list_key and k == list_key)
            or (list_key is None and k.startswith("clusters_list_"))
        ]
        for k in keys_to_delete:
            self._cache.pop(k, None)

    def clear(self):
        self._cache.clear()


response_cache = InMemoryCache(default_ttl_seconds=15)
