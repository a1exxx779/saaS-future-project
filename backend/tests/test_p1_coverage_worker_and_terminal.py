"""Targeted coverage tests for analysis_worker.py and terminal_routes.py (P1-8)."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.api.auth import create_access_token, create_stream_token, get_password_hash
from app.config import settings
from app.db.database import SessionLocal, init_db
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB, UserDB
from app.main import app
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


def test_terminal_kubectl_db_branches_and_cross_tenant_exec():
    init_db()
    db = SessionLocal()
    cid = "c-term-cov"
    uid = "u-term-cov"
    other_cid = "c-term-other"
    try:
        db.query(ClusterDB).filter(ClusterDB.id.in_([cid, other_cid])).delete(synchronize_session=False)
        db.query(UserDB).filter(UserDB.id == uid).delete()
        db.commit()

        db.add(
            UserDB(
                id=uid,
                email="termcov@example.com",
                hashed_password=get_password_hash("Secret123!"),
                org_id="org-default",
                role="admin",
                is_active=True,
            )
        )
        raw_tel = json.dumps(
            {
                "nodes": [{"name": "n1", "cpu_usage_percent": 40, "memory_usage_percent": 60}],
                "issues": [{"pod_name": "bad-pod", "namespace": "prod", "status": "CrashLoopBackOff", "restart_count": 4, "log_tail": "panic: nil pointer"}],
                "workloads": [{"name": "api", "namespace": "prod", "replicas": 2, "ready_replicas": 1}],
            }
        )
        db.add(ClusterDB(id=cid, owner_id=uid, org_id="org-default", name="TermCov", raw_telemetry_json=raw_tel))
        db.add(ClusterDB(id=other_cid, org_id="org-other-tenant", name="OtherCluster"))
        db.commit()

        tok = create_access_token({"sub": uid, "email": "termcov@example.com", "org_id": "org-default", "role": "admin"})
        headers = {"Authorization": f"Bearer {tok}"}

        with TestClient(app) as client:
            for cmd in [
                "kubectl get all -A",
                "kubectl get pods",
                "kubectl top nodes",
                "kubectl top pods",
                "kubectl logs bad-pod",
                "kubectl logs missing-pod",
                "kubectl describe node n1",
            ]:
                r = client.post("/api/v1/terminal/exec", json={"command": cmd, "cluster_id": cid}, headers=headers)
                assert r.status_code == 200, r.text
                assert r.json()["exit_code"] == 0

            # Cross-tenant cluster_id returns 404
            r404 = client.post("/api/v1/terminal/exec", json={"command": "kubectl get pods", "cluster_id": other_cid}, headers=headers)
            assert r404.status_code == 404
    finally:
        db.query(ClusterDB).filter(ClusterDB.id.in_([cid, other_cid])).delete(synchronize_session=False)
        db.query(UserDB).filter(UserDB.id == uid).delete()
        db.commit()
        db.close()


def test_terminal_websocket_auth_json_and_keystrokes(monkeypatch):
    init_db()
    db = SessionLocal()
    uid = "u-ws-cov"
    try:
        db.query(UserDB).filter(UserDB.id == uid).delete()
        db.commit()
        db.add(
            UserDB(
                id=uid,
                email="wscov@example.com",
                hashed_password=get_password_hash("Secret123!"),
                org_id="org-ws-cov",
                role="admin",
                is_active=True,
            )
        )
        db.commit()

        stream_tok = create_stream_token({"sub": uid, "email": "wscov@example.com", "org_id": "org-ws-cov", "role": "admin"})
        with TestClient(app) as client:
            # Unauthenticated when TESTING is disabled closes with 1008
            monkeypatch.setenv("TESTING", "false")
            monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
            with client.websocket_connect("/api/v1/terminal/ws") as ws_unauth:
                denied = json.loads(ws_unauth.receive_text())
                assert "Access Denied" in denied["data"]

            # Authenticated via short-lived stream token
            with client.websocket_connect(f"/api/v1/terminal/ws?token={stream_tok}") as ws:
                welcome = json.loads(ws.receive_text())
                assert "ZELQORA" in welcome["data"]

                # Heartbeat pong
                ws.send_text(json.dumps({"type": "pong"}))

                # JSON clear, blocked, and valid commands
                ws.send_text(json.dumps({"command": "clear"}))
                ws.receive_text()  # echo
                assert "\x1b[2J" in json.loads(ws.receive_text())["data"]

                ws.send_text(json.dumps({"command": "rm -rf /"}))
                ws.receive_text()  # echo
                assert "BLOCKED BY SRE GUARD" in json.loads(ws.receive_text())["data"]

                ws.send_text(json.dumps({"command": "echo ws-ok"}))
                ws.receive_text()  # echo
                assert "ws-ok" in json.loads(ws.receive_text())["data"]

                # Raw keystrokes: tab multi-match, backspace, ctrl+c, tab single-match, enter
                ws.send_text("kubectl")
                for _ in "kubectl":
                    ws.receive_text()
                ws.send_text("\t")
                assert "kubectl get all -A" in json.loads(ws.receive_text())["data"]

                ws.send_text("\x7f")  # backspace
                ws.receive_text()
                ws.send_text("\x03")  # ctrl+c
                assert "^C" in json.loads(ws.receive_text())["data"]

                ws.send_text("he\t")  # single match -> 'help'
                ws.receive_text()
                ws.receive_text()
                assert json.loads(ws.receive_text())["data"] == "lp"
                ws.send_text("\r")
                ws.receive_text()
                assert "ZELQORA" in json.loads(ws.receive_text())["data"]
    finally:
        db.query(UserDB).filter(UserDB.id == uid).delete()
        db.commit()
        db.close()
