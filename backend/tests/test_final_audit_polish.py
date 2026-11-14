"""Tests for final audit polish items across backend endpoints and SSE streaming."""

import asyncio
import json
import uuid
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.api.telemetry_routes import broadcaster
from app.core.cache import response_cache
from app.db.database import Base, SessionLocal, engine, get_db
from app.db.models import ClusterDB, UserDB
from app.main import app


def test_get_cluster_detail_returns_workloads():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    cluster_id = f"cls-wl-{uuid.uuid4().hex[:8]}"
    user_id = f"usr-wl-{uuid.uuid4().hex[:8]}"
    try:
        user = UserDB(
            id=user_id,
            email=f"{user_id}@zelqora.io",
            hashed_password="x",
            full_name="Workload Tester",
            role="admin",
            org_id="org-polish",
        )
        raw_telemetry = {
            "nodes": [],
            "issues": [],
            "namespaces": [],
            "workloads": [
                {
                    "namespace": "production",
                    "pod_name": "payments-api-7f8b",
                    "ready": "1/1",
                    "status": "Running",
                    "memory_pct": 42,
                    "restart_count": 0,
                    "age": "3d",
                }
            ],
        }
        cluster = ClusterDB(
            id=cluster_id,
            name="prod-eks-workloads",
            provider="EKS",
            connection_mode="agent-push",
            is_mock=False,
            overall_status="Healthy",
            org_id="org-polish",
            raw_telemetry_json=json.dumps(raw_telemetry),
        )
        db.add(user)
        db.add(cluster)
        db.commit()
        db.refresh(user)
    finally:
        db.close()

    response_cache.clear()
    app.dependency_overrides[require_current_user] = lambda: user
    try:
        client = TestClient(app)
        res = client.get(f"/api/v1/clusters/{cluster_id}")
        assert res.status_code == 200
        data = res.json()
        assert len(data["workloads"]) == 1
        assert data["workloads"][0]["pod_name"] == "payments-api-7f8b"
        assert data["workloads"][0]["namespace"] == "production"
    finally:
        app.dependency_overrides.clear()


def test_readyz_does_not_leak_raw_db_exception():
    def _failing_db():
        mock_db = MagicMock()
        mock_db.execute.side_effect = RuntimeError("FATAL: password authentication failed for user postgres")
        yield mock_db

    app.dependency_overrides[get_db] = _failing_db
    try:
        client = TestClient(app)
        res = client.get("/readyz")
        assert res.status_code == 503
        body = res.json()
        assert body["status"] == "fail"
        assert body["database"] == "unhealthy"
        assert "password authentication failed" not in res.text
    finally:
        app.dependency_overrides.clear()


def test_agent_download_includes_sha256_header_and_checksum_endpoint():
    client = TestClient(app)
    res_script = client.get("/agent.py")
    assert res_script.status_code == 200
    header_hash = res_script.headers.get("X-Agent-SHA256")
    assert header_hash is not None and len(header_hash) == 64

    res_checksum = client.get("/api/v1/agent/checksum")
    assert res_checksum.status_code == 200
    checksum_data = res_checksum.json()
    assert checksum_data["algorithm"] == "SHA-256"
    assert checksum_data["sha256"] == header_hash


def test_user_register_validates_email_and_password_policy():
    client = TestClient(app)
    bad_email_res = client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "StrongPassword123!"},
    )
    assert bad_email_res.status_code == 422

    short_pwd_res = client.post(
        "/api/v1/auth/register",
        json={"email": "valid@zelqora.io", "password": "short"},
    )
    assert short_pwd_res.status_code == 422


def test_sse_broadcaster_queue_is_bounded_and_drops_oldest_when_full():
    q = broadcaster.subscribe()
    try:
        assert q.maxsize == 256

        async def _push_many():
            for idx in range(260):
                await broadcaster._fanout_local({"event": "TEST", "seq": idx})

        asyncio.run(_push_many())
        assert q.qsize() == 256
        oldest_remaining = q.get_nowait()
        assert oldest_remaining["seq"] == 4
    finally:
        broadcaster.unsubscribe(q)
