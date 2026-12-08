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
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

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
    assert "helm lint charts/k8s-pulse-agent" in ci_yml
    assert "/remediation-status" in ci_yml
    assert "test_p2_audit_hash_chain_and_backup.py" in ci_yml
    assert "test_pre_p3_pr_a_security_and_tenancy.py" in ci_yml
    assert "github.event_name == 'push'" in ci_yml

    e2e_spec = (ROOT / "e2e" / "api_and_ui.spec.js").read_text(encoding="utf-8")
    assert "pod_name: 'payment-processor-7b89f5d69-x92kl'" in e2e_spec
    assert "await page.goto('/showcase')" in e2e_spec
    assert "await page.goto('/organization')" in e2e_spec
    assert "await page.goto('/audit')" in e2e_spec
