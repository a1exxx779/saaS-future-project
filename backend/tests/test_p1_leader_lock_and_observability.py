"""Tests for P1-5 (distributed leader lock & threadpool DB offload) and P1-6 (structured logging, request IDs, metrics)."""

import asyncio
import json
import logging
import time

from fastapi.testclient import TestClient

from app.core.leader_lock import DistributedLeaderLock
from app.core.observability import (
    JsonLogFormatter,
    metrics_registry,
    reset_request_id,
    set_request_id,
)
from app.db.database import SessionLocal, init_db
from app.db.models import SystemSettingDB
from app.main import app
from app.services.poller import ClusterPollerService


class _FakeRedis:
    def __init__(self):
        self._store: dict[str, tuple[str, float]] = {}

    def set(self, key: str, value: str, nx: bool = False, ex: int | None = None):
        now = time.time()
        existing = self._store.get(key)
        if existing and existing[1] <= now:
            del self._store[key]
            existing = None
        if nx and existing is not None:
            return False
        exp = now + (ex or 60)
        self._store[key] = (value, exp)
        return True

    def eval(self, script: str, numkeys: int, key: str, owner: str, ttl: str | None = None):
        existing = self._store.get(key)
        if not existing or existing[1] <= time.time():
            self._store.pop(key, None)
            return 0
        if existing[0] != owner:
            return 0
        if "expire" in script and ttl is not None:
            self._store[key] = (owner, time.time() + int(ttl))
            return 1
        if "del" in script:
            del self._store[key]
            return 1
        return 0


def test_distributed_leader_lock_redis_mutual_exclusion():
    fake_redis = _FakeRedis()
    lock_a = DistributedLeaderLock("poller_test", ttl_seconds=30, owner_id="pod-a", redis_client=fake_redis)
    lock_b = DistributedLeaderLock("poller_test", ttl_seconds=30, owner_id="pod-b", redis_client=fake_redis)

    assert lock_a.try_acquire() is True
    assert lock_b.try_acquire() is False
    assert lock_a.renew() is True
    assert lock_b.renew() is False

    # Re-acquiring by same owner succeeds (renews)
    assert lock_a.try_acquire() is True

    # Non-owner release is a no-op
    lock_b.release()
    assert lock_b.try_acquire() is False

    # Owner release frees the lock for pod-b
    lock_a.release()
    assert lock_b.try_acquire() is True
    lock_b.release()


def test_distributed_leader_lock_db_fallback_mutual_exclusion():
    init_db()
    db = SessionLocal()
    try:
        db.query(SystemSettingDB).filter(SystemSettingDB.key == "leader_lock:db_test").delete()
        db.commit()
    finally:
        db.close()

    lock_a = DistributedLeaderLock("db_test", ttl_seconds=30, owner_id="replica-1")
    lock_b = DistributedLeaderLock("db_test", ttl_seconds=30, owner_id="replica-2")

    assert lock_a.try_acquire() is True
    assert lock_b.try_acquire() is False
    assert lock_a.renew() is True
    assert lock_b.renew() is False

    lock_a.release()
    assert lock_b.try_acquire() is True

    # Simulate TTL expiration
    db = SessionLocal()
    try:
        row = db.query(SystemSettingDB).filter(SystemSettingDB.key == "leader_lock:db_test").first()
        assert row is not None
        row.value_json = json.dumps({"owner_id": "replica-2", "expires_at": time.time() - 5})
        db.commit()
    finally:
        db.close()

    assert lock_a.try_acquire() is True
    lock_a.release()


def test_poller_skips_when_not_leader(monkeypatch):
    fake_redis = _FakeRedis()
    other_owner = DistributedLeaderLock("cluster_poller", ttl_seconds=30, owner_id="other-pod", redis_client=fake_redis)
    assert other_owner.try_acquire() is True

    poller = ClusterPollerService(poll_interval_seconds=15)
    poller.leader_lock = DistributedLeaderLock("cluster_poller", ttl_seconds=30, owner_id="this-pod", redis_client=fake_redis)

    called = False

    def _fail_if_called(db):
        nonlocal called
        called = True
        return []

    monkeypatch.setattr(poller, "_load_clusters_sync", _fail_if_called)

    asyncio.run(poller.poll_all_clusters())
    assert called is False
    assert 'zelqora_poller_runs_total{outcome="skipped_not_leader"}' in metrics_registry.render_prometheus()


def test_request_id_propagation_and_metrics_endpoint():
    with TestClient(app) as client:
        # Provided X-Request-ID is echoed back
        resp = client.get("/healthz", headers={"X-Request-ID": "req-abc-123"})
        assert resp.status_code == 200
        assert resp.headers.get("X-Request-ID") == "req-abc-123"

        # Missing X-Request-ID is generated
        resp2 = client.get("/healthz")
        assert resp2.status_code == 200
        assert resp2.headers.get("X-Request-ID")

        # Unmatched routes are bucketed to avoid unbounded metric cardinality
        not_found = client.get("/does-not-exist-random-404-scan")
        assert not_found.status_code == 404

        # /metrics exposes self-metrics
        metrics_resp = client.get("/metrics")
        assert metrics_resp.status_code == 200
        body = metrics_resp.text
        assert "zelqora_http_requests_total" in body
        assert "zelqora_http_request_duration_seconds_sum" in body
        assert "zelqora_poller_runs_total" in body
        assert 'path="__unmatched__"' in body
        assert "/does-not-exist-random-404-scan" not in body


def test_json_log_formatter_includes_request_id():
    formatter = JsonLogFormatter()
    token = set_request_id("trace-xyz-999")
    try:
        record = logging.LogRecord(
            name="zelqora.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello %s",
            args=("world",),
            exc_info=None,
        )
        rendered = json.loads(formatter.format(record))
        assert rendered["request_id"] == "trace-xyz-999"
        assert rendered["message"] == "hello world"
        assert rendered["level"] == "INFO"
        assert rendered["logger"] == "zelqora.test"
    finally:
        reset_request_id(token)


def test_no_silent_except_exception_pass_blocks():
    import ast
    import pathlib

    repo_root = pathlib.Path(__file__).resolve().parents[2]
    targets = list((repo_root / "backend" / "app").rglob("*.py")) + [repo_root / "agent" / "main.py"]
    violations = []
    for p in targets:
        src = p.read_text(encoding="utf-8")
        lines = src.splitlines()
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                hdr = lines[node.lineno - 1].strip()
                if "Exception" in hdr or node.type is None:
                    violations.append(f"{p.relative_to(repo_root)}:{node.lineno}")
    assert violations == [], f"Found silent except Exception: pass blocks: {violations}"



def test_purge_job_skips_when_purge_lock_held():
    fake_redis = _FakeRedis()
    other_owner = DistributedLeaderLock("metrics_purge", ttl_seconds=300, owner_id="other-pod", redis_client=fake_redis)
    assert other_owner.try_acquire() is True

    poller = ClusterPollerService(poll_interval_seconds=15)
    poller.purge_lock = DistributedLeaderLock("metrics_purge", ttl_seconds=300, owner_id="this-pod", redis_client=fake_redis)

    called = {"count": 0}
    poller._run_purge_sync = lambda: called.__setitem__("count", called["count"] + 1) or 5

    res = asyncio.run(poller.purge_expired_metrics_job())
    assert res == 0
    assert called["count"] == 0


def test_hot_routes_offload_sync_db_work():
    import inspect

    from app.api import cluster_routes, report_routes, telemetry_routes

    assert not inspect.iscoroutinefunction(cluster_routes.get_cluster_detail)
    assert hasattr(telemetry_routes, "_ingest_telemetry_db_sync")
    assert hasattr(telemetry_routes, "_dispatch_pending_actions_sync")
    assert hasattr(telemetry_routes, "_acknowledge_remediation_db_sync")
    assert hasattr(report_routes, "_build_fleet_context_sync")

