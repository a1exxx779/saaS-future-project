"""Audit v4 item 9, part B: state that must hold across API processes (and the worker) lives in Redis.

- The response cache is in Redis when REDIS_URL is set, so an invalidation by one process (or by the worker after
  analysing telemetry) reaches every process; a Redis error is a cache miss, never a stale memory entry.
- Login lockout reuses one Redis client and reports its per-process fallback in a metric.
"""

import re
import time

import pytest
import redis

from app.api import auth
from app.core.cache import SharedResponseCache, _glob_escape
from app.core.observability import metrics_registry


class FakeRedis:
    """The subset of redis.Redis the cache and the lockout use, with Redis glob matching for SCAN."""

    def __init__(self):
        self.data: dict[str, bytes] = {}
        self.ttl: dict[str, int] = {}
        self.fail = False

    def _check(self):
        if self.fail:
            raise redis.ConnectionError("redis down")

    def get(self, key):
        self._check()
        return self.data.get(key)

    def set(self, key, value, ex=None):
        self._check()
        self.data[key] = value.encode() if isinstance(value, str) else value
        self.ttl[key] = ex

    def setex(self, key, seconds, value):
        self.set(key, value, ex=seconds)

    def incr(self, key):
        self._check()
        value = int(self.data.get(key, b"0")) + 1
        self.data[key] = str(value).encode()
        return value

    def expire(self, key, seconds):
        self.ttl[key] = seconds

    def delete(self, *keys):
        self._check()
        for k in keys:
            self.data.pop(k, None)

    def scan_iter(self, match="*", count=None):
        self._check()
        regex = ""
        i = 0
        while i < len(match):
            ch = match[i]
            if ch == "\\" and i + 1 < len(match):
                regex += re.escape(match[i + 1])
                i += 2
                continue
            regex += ".*" if ch == "*" else "." if ch == "?" else re.escape(ch)
            i += 1
        return [k for k in list(self.data) if re.fullmatch(regex, k)]


@pytest.fixture
def shared_redis(monkeypatch):
    fake = FakeRedis()
    created = []

    def from_url(url, **kwargs):
        created.append(url)
        return fake

    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(from_url))
    fake.created = created
    return fake


def _errors(component):
    return metrics_registry._background_errors.get(component, 0)


# --------------------------------------------------------------------------- response cache


def test_entries_live_in_redis_as_json_with_their_ttl(shared_redis):
    from pydantic import BaseModel

    class Overview(BaseModel):
        id: str
        name: str

    cache = SharedResponseCache()
    cache.set("clusters_list_org-a", [Overview(id="cluster-1", name="prod")], ttl_seconds=5)
    assert shared_redis.ttl["zelqora:cache:clusters_list_org-a"] == 5
    assert cache.get("clusters_list_org-a") == [{"id": "cluster-1", "name": "prod"}]
    assert cache._cache == {}  # nothing kept in this process's memory


def test_an_invalidation_by_one_process_reaches_the_others(shared_redis):
    api_a, api_b, worker = SharedResponseCache(), SharedResponseCache(), SharedResponseCache()
    api_a.set("cluster_detail_org-a_cluster-1", {"id": "cluster-1"})
    api_a.set("cluster_detail_org-a_cluster-2", {"id": "cluster-2"})
    api_a.set("clusters_list_org-a", [{"id": "cluster-1"}])
    api_a.set("clusters_list_org-b", [{"id": "cluster-9"}])

    api_b.invalidate_cluster("cluster-1", "org-a")
    assert api_a.get("cluster_detail_org-a_cluster-1") is None
    assert api_a.get("clusters_list_org-a") is None
    assert api_a.get("cluster_detail_org-a_cluster-2") == {"id": "cluster-2"}
    assert api_a.get("clusters_list_org-b") == [{"id": "cluster-9"}]

    worker.invalidate_cluster("cluster-2", None)  # no org: every organization's list view goes
    assert api_a.get("cluster_detail_org-a_cluster-2") is None
    assert api_a.get("clusters_list_org-b") is None


def test_ids_are_matched_literally_not_as_patterns(shared_redis):
    cache = SharedResponseCache()
    cache.set("cluster_detail_org-a_cluster-1", {"id": "cluster-1"})
    cache.invalidate_cluster("cluster-*", "org-a")
    assert cache.get("cluster_detail_org-a_cluster-1") == {"id": "cluster-1"}
    assert _glob_escape("a*b?[c]\\") == "a\\*b\\?\\[c\\]\\\\"


def test_delete_and_clear_reach_redis(shared_redis):
    cache = SharedResponseCache()
    cache.set("k1", 1)
    cache.set("k2", 2)
    shared_redis.data["zelqora:other"] = b"kept"
    cache.delete("k1")
    assert cache.get("k1") is None and cache.get("k2") == 2
    cache.clear()
    assert cache.get("k2") is None
    assert shared_redis.data == {"zelqora:other": b"kept"}  # only cache keys are cleared


def test_a_redis_error_is_a_cache_miss_never_a_stale_memory_entry(shared_redis):
    from app.core import redis_breaker

    cache = SharedResponseCache()
    before = _errors("response_cache_redis")
    shared_redis.fail = True
    # Each operation's own failure path: Redis is tried again for each (after a failure it is skipped for a while).
    redis_breaker.reset()
    cache.set("clusters_list_org-a", [1])
    redis_breaker.reset()
    assert cache.get("clusters_list_org-a") is None
    redis_breaker.reset()
    cache.invalidate_cluster("cluster-1", "org-a")
    redis_breaker.reset()
    cache.delete("x")
    assert cache._cache == {}
    assert _errors("response_cache_redis") == before + 4


def test_while_redis_is_skipped_the_cache_misses_and_keeps_nothing_in_memory(shared_redis):
    from app.core import redis_breaker

    cache = SharedResponseCache()
    cache.set("clusters_list_org-a", [1])
    redis_breaker.redis_failed("test", RuntimeError("down"))
    before = _errors("response_cache_redis")
    cache.set("clusters_list_org-b", [2])
    assert cache.get("clusters_list_org-a") is None  # a miss, not a read: Redis is skipped
    cache.invalidate_cluster("cluster-1", "org-a")
    cache.delete("x")
    assert cache._cache == {}
    assert _errors("response_cache_redis") == before  # nothing was tried, so nothing failed
    redis_breaker.reset()
    assert cache.get("clusters_list_org-a") == [1]  # and Redis is used again once it may be


def test_one_client_is_reused(shared_redis):
    cache = SharedResponseCache()
    for i in range(5):
        cache.set(f"k{i}", i)
        cache.get(f"k{i}")
    assert len(shared_redis.created) == 1


def test_without_redis_the_cache_stays_in_memory(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    cache = SharedResponseCache()
    cache.set("cluster_detail_org-a_cluster-1", {"id": "cluster-1"}, ttl_seconds=5)
    assert "cluster_detail_org-a_cluster-1" in cache._cache
    cache.invalidate_cluster("cluster-1", "org-a")
    assert cache.get("cluster_detail_org-a_cluster-1") is None


def test_the_cluster_api_uses_the_shared_cache(shared_redis, monkeypatch):
    """A cluster view cached by one API process is gone for all of them once another process deletes the cluster."""
    from fastapi.testclient import TestClient

    from app.core import cache as cache_module
    from app.main import app
    from tests.db_cleanup import purge_clusters

    shared = SharedResponseCache()
    for module in ("app.api.cluster_routes", "app.api.telemetry_routes", "app.services.analysis_worker"):
        monkeypatch.setattr(f"{module}.response_cache", shared)
    monkeypatch.setattr(cache_module, "response_cache", shared)
    client = TestClient(app)

    email = f"cache-{int(time.time() * 1000)}@example.com"
    reg = client.post("/api/v1/auth/register", json={"email": email, "password": "Sup3r-Secret-Passw0rd!"})
    assert reg.status_code == 200, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    created = client.post(
        "/api/v1/clusters",
        headers=headers,
        json={"name": "Shared cache", "connection_mode": "agent-push", "kubeconfig_content": "agent-push", "is_mock": False},
    )
    assert created.status_code == 200, created.text
    cid = created.json()["cluster_id"]
    try:
        assert client.get(f"/api/v1/clusters/{cid}", headers=headers).status_code == 200
        assert any(k.endswith(f"_{cid}") for k in shared_redis.data)  # cached in Redis, not in memory
        assert shared._cache == {}
        # Another API process (another cache object on the same Redis) deletes the cluster
        other = SharedResponseCache()
        monkeypatch.setattr("app.api.cluster_routes.response_cache", other)
        assert client.delete(f"/api/v1/clusters/{cid}", headers=headers).status_code in (200, 204)
        monkeypatch.setattr("app.api.cluster_routes.response_cache", shared)
        assert client.get(f"/api/v1/clusters/{cid}", headers=headers).status_code == 404
    finally:
        from app.db.database import SessionLocal

        with SessionLocal() as db:
            purge_clusters(db, cid)


# --------------------------------------------------------------------------- login lockout


def test_lockout_reuses_one_client_and_holds_across_processes(shared_redis, monkeypatch):
    monkeypatch.setattr(auth, "_LOCKOUT_REDIS", {})
    key = auth._build_login_lock_key("someone@example.com", "203.0.113.9")
    now = time.time()
    for _ in range(5):
        auth._record_login_failure(key, now)
    # Another process has no memory of these failures: the lock comes from Redis
    monkeypatch.setattr(auth, "_LOGIN_FAILURES", type(auth._LOGIN_FAILURES)(list))
    monkeypatch.setattr(auth, "_LOGIN_LOCKOUT_UNTIL", {})
    assert auth._is_login_locked(key, now) is True
    assert len(shared_redis.created) == 1
    auth._clear_login_failures(key)
    assert auth._is_login_locked(key, now) is False


def test_lockout_falls_back_to_this_process_and_says_so(shared_redis, monkeypatch):
    monkeypatch.setattr(auth, "_LOCKOUT_REDIS", {})
    monkeypatch.setattr(auth, "_LOGIN_FAILURES", type(auth._LOGIN_FAILURES)(list))
    monkeypatch.setattr(auth, "_LOGIN_LOCKOUT_UNTIL", {})
    shared_redis.fail = True
    before = _errors("auth_lockout_redis")
    key = auth._build_login_lock_key("someone@example.com", "203.0.113.10")
    now = time.time()
    for _ in range(5):
        auth._record_login_failure(key, now)
    assert auth._is_login_locked(key, now) is True  # still enforced, per process
    assert _errors("auth_lockout_redis") > before
