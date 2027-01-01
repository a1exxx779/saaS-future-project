"""Targeted coverage tests for analysis_worker.py (P1-8)."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from app.config import settings
from app.db.database import SessionLocal, init_db
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB
from app.services.analysis_worker import (
    _DIAGNOSIS_CACHE,
    AnalysisWorker,
    compute_restart_bucket,
    get_cached_diagnosis,
    process_analysis_job,
    set_cached_diagnosis,
)


def test_analysis_worker_helpers_and_redis_cache(monkeypatch):
    assert compute_restart_bucket(0) == 0
    assert compute_restart_bucket(2) == 1
    assert compute_restart_bucket(5) == 4
    assert compute_restart_bucket(15) == 11

    _DIAGNOSIS_CACHE.clear()
    fake_store = {}

    class _FakeSyncRedis:
        def get(self, k):
            return fake_store.get(k)

        def setex(self, k, ttl, v):
            fake_store[k] = v

        def close(self):
            pass

    monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:6379/0")
    with patch("redis.from_url", return_value=_FakeSyncRedis()):
        set_cached_diagnosis("c1", "pod1", "CrashLoopBackOff", 2, {"root_cause": "OOM", "ai_provider": "mock"})
        _DIAGNOSIS_CACHE.clear()
        loaded = get_cached_diagnosis("c1", "pod1", "CrashLoopBackOff", 2)
        assert loaded is not None
        assert loaded["root_cause"] == "OOM"
    _DIAGNOSIS_CACHE.clear()


def test_process_analysis_job_full_branches():
    init_db()
    db = SessionLocal()
    cid = "c-worker-cov"
    try:
        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cid).delete()
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()

        raw_tel = json.dumps(
            {
                "issues": [{"pod_name": "api-0", "namespace": "default", "status": "CrashLoopBackOff"}],
                "nodes": [],
            }
        )
        db.add(ClusterDB(id=cid, org_id="org-default", name="WorkerCov", raw_telemetry_json=raw_tel))
        db.add(
            IncidentEventDB(
                cluster_id=cid,
                org_id="org-default",
                pod_name="api-0",
                namespace="default",
                event_type="CHANGE_TRACKED",
                details="image updated v1->v2",
            )
        )
        db.commit()

        _DIAGNOSIS_CACHE.clear()
        job = {
            "cluster_id": cid,
            "cluster_name": "WorkerCov",
            "org_id": "org-default",
            "issues": [
                {"pod_name": "", "status": "Unknown"},
                {
                    "pod_name": "api-0",
                    "namespace": "default",
                    "status": "CrashLoopBackOff",
                    "restart_count": 3,
                    "message": "Back-off restarting failed container",
                },
            ],
        }

        # Case 1: Custom AI fails -> falls back to deterministic diagnosis + throttled policy
        with (
            patch("app.services.analysis_worker.is_custom_ai_ready", return_value=True),
            patch("app.services.analysis_worker.call_custom_ai_copilot", new=AsyncMock(side_effect=RuntimeError("LLM down"))),
            patch("app.services.analysis_worker.evaluate_and_queue_remediation", return_value={"throttled": True, "reason": "Cooldown Active"}),
        ):
            res = asyncio.run(process_analysis_job(job, db=db))
            assert res["diagnosed_count"] == 1
            assert res["queued_actions"] == []

        # Case 2: Cached diagnosis hit + queued action
        with patch("app.services.analysis_worker.evaluate_and_queue_remediation", return_value={"throttled": False, "queued": True, "action_id": "act-1"}):
            res2 = asyncio.run(process_analysis_job(job, db=db))
            assert res2["diagnosed_count"] == 1
            assert len(res2["queued_actions"]) == 1
    finally:
        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cid).delete()
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).delete()
        db.query(ClusterDB).filter(ClusterDB.id == cid).delete()
        db.commit()
        db.close()
        _DIAGNOSIS_CACHE.clear()


def test_analysis_worker_lifecycle_and_redis_queue(monkeypatch):
    worker = AnalysisWorker()

    async def _run():
        # Local asyncio queue enqueue & worker loop
        with patch("app.services.analysis_worker.process_analysis_job", new=AsyncMock(return_value={"diagnosed_count": 1})) as mock_proc:
            monkeypatch.setattr(settings, "REDIS_URL", "")
            await worker.start()
            assert worker.is_running() is True
            mode = await worker.enqueue({"cluster_id": "c-q", "issues": []})
            assert mode == "asyncio"
            await asyncio.sleep(0.05)
            await worker.stop()
            assert worker.is_running() is False
            assert mock_proc.await_count >= 1

        # Redis queue enqueue branch
        fake_async_redis = MagicMock()
        fake_async_redis.lpush = AsyncMock(return_value=1)
        fake_async_redis.close = AsyncMock()
        monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:6379/0")
        with patch("redis.asyncio.from_url", return_value=fake_async_redis):
            mode_r = await worker.enqueue({"cluster_id": "c-r", "issues": []})
            assert mode_r == "redis"
            await worker.stop()

    asyncio.run(_run())
