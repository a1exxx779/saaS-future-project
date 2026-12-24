"""Regression tests for Pre-P3 PR D: rate-limiter bucket isolation, load benchmark FK-safe cleanup,
zero-dependency agent image packaging, runbook/compose alignment, and CI gate invariants."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import RateLimitMiddleware

ROOT = Path(__file__).resolve().parents[2]


def test_rate_limit_middleware_isolates_auth_push_and_api_buckets(monkeypatch):
    """M-10: In-memory fallback keys rate limits by (client_ip, bucket) so auth/push bursts never starve API reads."""
    from app import main

    monkeypatch.setattr(main, "RATE_LIMITS", dict(main.DEFAULT_RATE_LIMITS))

    mini_app = FastAPI()
    mini_app.add_middleware(RateLimitMiddleware)

    @mini_app.post("/api/v1/auth/login")
    def _login():
        return {"ok": True}

    @mini_app.get("/api/v1/clusters")
    def _clusters():
        return {"ok": True}

    # Ensure fallback in-memory bucket path is exercised deterministically
    from app.config import settings

    monkeypatch.setattr(settings, "REDIS_URL", None)

    client = TestClient(mini_app)
    # Exhaust the 30 req/min auth bucket
    for _ in range(30):
        assert client.post("/api/v1/auth/login").status_code == 200
    assert client.post("/api/v1/auth/login").status_code == 429

    # General API bucket (600 req/min) for the same IP must remain unaffected
    assert client.get("/api/v1/clusters").status_code == 200


def test_load_benchmark_runs_and_cleans_up_all_child_tables():
    """M-10: benchmark_load.py completes with 0 errors and leaves zero orphaned benchmark rows under FK enforcement."""
    import sys

    scripts_dir = ROOT / "backend" / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from benchmark_load import run_load_benchmark

    from app.db.database import SessionLocal
    from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB, UserDB

    summary = run_load_benchmark(num_agents=3, pushes_per_agent=1)
    assert summary["agents"] == 3
    assert summary["errors"] == 0
    assert summary["telemetry_push_ms"]["count"] == 3

    db = SessionLocal()
    try:
        assert db.query(UserDB).filter(UserDB.email.like("%@zelqora.bench")).count() == 0
        assert db.query(ClusterDB).filter(ClusterDB.org_id.like("org-bench-%")).count() == 0
        assert db.query(IncidentDB).filter(IncidentDB.org_id.like("org-bench-%")).count() == 0
        assert db.query(IncidentEventDB).filter(IncidentEventDB.org_id.like("org-bench-%")).count() == 0
        assert db.query(RemediationActionDB).filter(RemediationActionDB.org_id.like("org-bench-%")).count() == 0
    finally:
        db.close()


def test_docs_compose_ci_and_agent_packaging_alignment():
    """C-9, H-11, L-1, L-5, L-6: Verify runbook DB credentials, compose env overrides, zero-dep agent, and CI gates."""
    runbook = (ROOT / "docs" / "BACKUP_AND_DR_RUNBOOK.md").read_text(encoding="utf-8")
    assert "psql -U postgres -d k8s_pulse" in runbook
    assert "k8spulse" not in runbook

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "cp .env.example .env" in readme

    audit_archive = (ROOT / "docs" / "ZELQORA_AUDIT_REPORT.md").read_text(encoding="utf-8")
    assert "Historical Archive Notice" in audit_archive

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${CORS_ORIGINS:-" in compose
    assert "APP_VERSION:" in compose

    agent_reqs = [
        ln.strip()
        for ln in (ROOT / "agent" / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    assert agent_reqs == [], f"Expected zero external agent pip deps, found: {agent_reqs}"

    ci_yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "helm lint charts/zelqora-agent" in ci_yml
    assert "/remediation-status" in ci_yml
    import yaml

    workflow = yaml.safe_load(ci_yml)
    # The whole backend suite runs on PostgreSQL, after the migrations are checked against the models.
    pg_steps = workflow["jobs"]["test-postgres"]["steps"]
    pg_runs = "\n".join(step.get("run", "") for step in pg_steps)
    assert "alembic upgrade head" in pg_runs and "alembic check" in pg_runs
    suite = next(step for step in pg_steps if "pytest" in step.get("run", ""))
    assert "python -m pytest backend/tests" in suite["run"]
    assert suite["env"]["TEST_DATABASE_URL"].startswith("postgresql://")
    push_trigger = workflow.get("on", workflow.get(True))["push"]
    assert "main" in push_trigger["branches"]
    # Docker build verification must run on push as well as pull_request (no event-restricting `if`)
    build_job_if = workflow["jobs"]["build-containers"].get("if", "")
    assert "pull_request" not in build_job_if or "push" in build_job_if

    e2e_spec = (ROOT / "e2e" / "api_and_ui.spec.js").read_text(encoding="utf-8")
    assert "pod_name: 'payment-processor-7b89f5d69-x92kl'" in e2e_spec
    assert "await page.goto('/showcase')" in e2e_spec
    assert "await page.goto('/organization')" in e2e_spec
    assert "await page.goto('/audit')" in e2e_spec


def test_list_clusters_keeps_pushed_issues_when_optional_telemetry_lists_are_omitted():
    """E2E seed regression: a push omitting workloads/pvcs/etc. stores them as JSON null; GET /clusters must not
    crash on the null lists and silently fall back to an empty collector overview (dropping pushed issues)."""
    from app.main import app

    client = TestClient(app)
    reg = client.post(
        "/api/v1/clusters",
        json={"name": "Null Lists Agent", "is_mock": False, "connection_mode": "agent-push", "kubeconfig_content": "agent-push"},
    )
    assert reg.status_code == 200
    cid, tok = reg.json()["cluster_id"], reg.json()["agent_token"]

    push = client.post(
        "/api/v1/telemetry/push",
        headers={"X-Zelqora-Agent-Token": tok},
        json={
            "cluster_name": "Null Lists Agent",
            "cluster_id": cid,
            "overall_status": "Warning",
            "problematic_pods_count": 1,
            "issues": [
                {
                    "pod_name": "payment-processor-7b89f5d69-x92kl",
                    "namespace": "finance",
                    "status": "CrashLoopBackOff",
                    "deployment_revision": "3",
                }
            ],
            "namespaces": [{"namespace": "finance", "pod_count": 6}],
        },
    )
    assert push.status_code == 200

    from app.core.cache import response_cache

    response_cache.invalidate_cluster(cid, None)
    listed = client.get("/api/v1/clusters")
    assert listed.status_code == 200
    seeded = next(c for c in listed.json() if c["cluster_id"] == cid)
    assert seeded["top_issue"]["pod_name"] == "payment-processor-7b89f5d69-x92kl"
    detail = client.get(f"/api/v1/clusters/{cid}").json()
    assert [i["pod_name"] for i in detail["issues"]] == ["payment-processor-7b89f5d69-x92kl"]
    assert detail["issues"][0]["deployment_revision"] == "3"
    assert [n["namespace"] for n in detail["namespaces"]] == ["finance"]
    assert detail["workloads"] == []


def test_sync_cluster_routes_deliver_sse_events_to_subscribers():
    """register_cluster / delete_cluster are sync (threadpool) routes: their CLUSTER_CREATED / CLUSTER_DELETED SSE
    events must reach subscribers via the captured serving loop instead of being dropped for lack of an event loop."""
    import asyncio

    from app.api.telemetry_routes import broadcaster
    from app.main import app

    def next_event(q, loop, wanted):
        async def _get():
            while True:
                ev = await asyncio.wait_for(q.get(), timeout=3)
                if ev.get("event") == wanted:
                    return ev

        return asyncio.run_coroutine_threadsafe(_get(), loop).result(timeout=5)

    with TestClient(app) as client:
        loop = broadcaster._loop
        assert loop is not None and loop.is_running()
        q = broadcaster.subscribe()
        try:
            reg = client.post("/api/v1/clusters", json={"name": "SSE Sync Route", "is_mock": True})
            assert reg.status_code == 200
            cid = reg.json()["cluster_id"]
            created = next_event(q, loop, "CLUSTER_CREATED")
            assert created["cluster_id"] == cid

            assert client.delete(f"/api/v1/clusters/{cid}").status_code == 200
            deleted = next_event(q, loop, "CLUSTER_DELETED")
            assert deleted["cluster_id"] == cid
        finally:
            broadcaster.unsubscribe(q)


def test_publish_nowait_without_serving_loop_is_a_safe_noop():
    from app.api.telemetry_routes import EventBroadcaster

    assert EventBroadcaster(redis_url=None).publish_nowait({"event": "NOOP"}) is False
