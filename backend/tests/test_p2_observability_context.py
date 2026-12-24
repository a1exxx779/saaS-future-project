"""Tests for P2-2: Tenant-scoped Prometheus (PromQL) & Loki (LogQL) observability context integration."""

from __future__ import annotations

import asyncio
import inspect
import json
import uuid

from fastapi.testclient import TestClient

from app.core.security import create_access_token, get_password_hash
from app.db.database import SessionLocal
from app.db.models import ClusterDB, UserDB
from app.main import app
from app.services import observability_context_service
from app.services.ai_diagnosis import MAX_LOG_CHARS, build_user_prompt
from app.services.analysis_worker import process_analysis_job
from app.services.observability_context_service import (
    fetch_pod_observability_context,
    sanitize_label_value,
    update_observability_context_config,
    with_observability,
)
from app.services.remediation_service import run_autonomous_ai_cluster_scan_service
from tests.db_cleanup import ensure_orgs, purge_clusters


def _seed_org_user(org_id: str, role: str = "admin") -> str:
    db = SessionLocal()
    ensure_orgs(db, org_id)
    u_id = f"usr-{uuid.uuid4().hex[:8]}"
    email = f"{u_id}@zelqora.test"
    try:
        db.add(
            UserDB(
                id=u_id,
                email=email,
                hashed_password=get_password_hash("TestPass123!"),
                full_name="Obs Context Admin",
                org_id=org_id,
                role=role,
            )
        )
        db.commit()
    finally:
        db.close()
    return create_access_token({"sub": u_id, "email": email, "org_id": org_id, "role": role})


class _MockHttpResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


class _FakeObsAsyncClient:
    def __init__(self, timeout=None, follow_redirects=False):
        self.calls: list[tuple[str, dict]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url: str, params: dict | None = None, headers: dict | None = None):
        q = (params or {}).get("query", "")
        self.calls.append((url, dict(params or {})))
        if "/loki/api/v1/query_range" in url or "/loki/api/v1/labels" in url:
            return _MockHttpResponse(
                200,
                {
                    "status": "success",
                    "data": {
                        "resultType": "streams",
                        "result": [
                            {
                                "stream": {"namespace": "payments", "pod": "billing-api-7f"},
                                "values": [
                                    ["1700000002000000000", "FATAL: OutOfMemoryError in heap allocation"],
                                    ["1700000001000000000", "WARN: High GC pause detected (1420ms)"],
                                ],
                            }
                        ],
                    },
                },
            )
        if "/api/v1/query" in url:
            if "container_cpu_usage_seconds_total" in q:
                val = "0.425"
            elif "container_memory_working_set_bytes" in q:
                val = "512.75"
            elif "kube_pod_container_status_restarts_total" in q:
                val = "4"
            else:
                val = "1"
            return _MockHttpResponse(
                200,
                {"status": "success", "data": {"resultType": "vector", "result": [{"metric": {}, "value": [1700000000, val]}]}},
            )
        return _MockHttpResponse(404, {"status": "error"})


class _TwoContainerPod(_FakeObsAsyncClient):
    """Prometheus for a pod with two containers. The kubelet also reports the pod's own total, with no container name."""

    SERIES = {
        "container_cpu_usage_seconds_total": {"app": 0.3, "proxy": 0.1, "": 0.4},
        "container_memory_working_set_bytes": {"app": 200 * 1048576, "proxy": 56 * 1048576, "": 256 * 1048576},
        "kube_pod_container_status_restarts_total": {"app": 2, "proxy": 1},  # no series for the pod itself
    }

    async def get(self, url: str, params: dict | None = None, headers: dict | None = None):
        query = (params or {})["query"]
        series = next(values for name, values in self.SERIES.items() if name in query)
        total = sum(value for container, value in series.items() if container or 'container!=""' not in query)
        value = total / 1048576 if "/ 1048576" in query else total
        return _MockHttpResponse(200, {"status": "success", "data": {"result": [{"metric": {}, "value": [1, str(value)]}]}})


def test_the_pods_own_total_isnt_added_to_its_containers(monkeypatch):
    monkeypatch.setattr(observability_context_service, "validate_outbound_url", lambda url, **_: url)
    monkeypatch.setattr("app.core.egress.validate_outbound_url", lambda url, **_: url)
    metrics = asyncio.run(observability_context_service.query_prometheus_pod_metrics(
        prometheus_url="https://prom.example.com", namespace="shop", pod_name="web-1", client_cls=_TwoContainerPod))
    assert (metrics["cpu_cores_rate"], metrics["memory_working_set_mb"], metrics["restarts_delta"]) == (0.4, 256.0, 3.0)


def test_label_sanitization_prevents_promql_and_logql_injection():
    assert sanitize_label_value('prod",pod=~".*') == "prodpod."
    assert sanitize_label_value("payments-ns_01") == "payments-ns_01"
    assert sanitize_label_value("") == "default"


def test_observability_context_settings_tenant_isolation_and_ssrf_guard():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        org_a = f"org-{uuid.uuid4().hex[:8]}"
        org_b = f"org-{uuid.uuid4().hex[:8]}"
        tok_a = _seed_org_user(org_a, role="admin")
        tok_b = _seed_org_user(org_b, role="admin")

        with TestClient(app) as client:
            # SSRF private/metadata URL is rejected with 400
            bad_res = client.post(
                "/api/v1/settings/observability-context",
                headers={"Authorization": f"Bearer {tok_a}"},
                json={
                    "prometheus_enabled": True,
                    "prometheus_url": "http://169.254.169.254/prometheus",
                },
            )
            assert bad_res.status_code == 400

            # Org A saves valid Prometheus & Loki config with bearer tokens
            save_a = client.post(
                "/api/v1/settings/observability-context",
                headers={"Authorization": f"Bearer {tok_a}"},
                json={
                    "prometheus_enabled": True,
                    "prometheus_url": "https://prometheus.example.com",
                    "prometheus_auth_token": "prom_secret_token_123456",
                    "loki_enabled": True,
                    "loki_url": "https://loki.example.com",
                    "loki_auth_token": "loki_secret_token_654321",
                    "query_window_minutes": 20,
                    "max_log_lines": 40,
                },
            )
            assert save_a.status_code == 200, save_a.text
            body_a = save_a.json()
            assert body_a["prometheus_enabled"] is True
            assert body_a["prometheus_token_configured"] is True
            assert body_a["masked_prometheus_token"] == "prom...3456"
            assert body_a["loki_enabled"] is True
            assert body_a["loki_token_configured"] is True
            assert body_a["masked_loki_token"] == "loki...4321"
            assert body_a["query_window_minutes"] == 20

            # Org B does not see Org A's Prometheus/Loki URLs or tokens
            get_b = client.get(
                "/api/v1/settings/observability-context",
                headers={"Authorization": f"Bearer {tok_b}"},
            )
            assert get_b.status_code == 200
            body_b = get_b.json()
            assert body_b["prometheus_enabled"] is False
            assert body_b["prometheus_url"] == ""
            assert body_b["prometheus_token_configured"] is False
            assert body_b["loki_enabled"] is False
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


# As long as the prompt's limit for a log, so that anything added to it would push its first line out.
OWN_LOG = "own first line\n" + "x" * (MAX_LOG_CHARS - 15)


def _assert_prompt_has_everything_once(copilot_kwargs, ctx):
    """What the model reads: the pod's own log in full, and each Loki line and Prometheus value once."""
    known = inspect.signature(build_user_prompt).parameters
    prompt = build_user_prompt(**{k: v for k, v in copilot_kwargs.items() if k in known})
    assert "own first line" in prompt and "BackOff: restarting" in prompt
    lines = ctx["loki_log_tail"].splitlines()
    assert len(lines) == 2 and "OutOfMemoryError" in ctx["loki_log_tail"]
    assert [prompt.count(line) for line in lines] == [1, 1]
    assert prompt.count("512.75") == 1 and prompt.count("0.425") == 1


def test_the_built_in_diagnosis_reads_loki_and_prometheus_too():
    ctx = {"loki_log_tail": "from loki", "event_annotations": ["[Prometheus 15m] restarts_delta=4"], "prompt_block": "for the AI"}
    events = ["BackOff"]
    assert with_observability("own", events, ctx) == ("own\nfrom loki", ["BackOff", "[Prometheus 15m] restarts_delta=4"])
    assert events == ["BackOff"]  # the caller's list, which the AI is given, stays as it was
    assert with_observability(None, [], ctx)[0] == "from loki"
    assert with_observability("own", events, None) == ("own", events)
    assert len(with_observability("y" * 3000, [], ctx)[0]) == 2000


def test_fetch_pod_observability_context_and_worker_enrichment(monkeypatch):
    org_id = f"org-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as setup_db:
        ensure_orgs(setup_db, org_id)
    monkeypatch.setattr("app.services.observability_context_service.validate_outbound_url", lambda u, **kw: u)
    monkeypatch.setattr("app.core.egress.validate_outbound_url", lambda u, **kw: u)

    update_observability_context_config(
        org_id=org_id,
        prometheus_enabled=True,
        prometheus_url="https://prometheus.example.com",
        prometheus_auth_token="prom_tok_abc12345678",
        loki_enabled=True,
        loki_url="https://loki.example.com",
        loki_auth_token="loki_tok_xyz12345678",
        query_window_minutes=15,
        max_log_lines=25,
        validator_fn=lambda u, **kw: u,
    )

    ctx = asyncio.run(
        fetch_pod_observability_context(
            org_id=org_id,
            namespace="payments",
            pod_name="billing-api-7f",
            client_cls=_FakeObsAsyncClient,
        )
    )
    assert ctx["enabled"] is True
    assert ctx["prometheus"]["ok"] is True
    assert ctx["prometheus"]["cpu_cores_rate"] == 0.425
    assert ctx["prometheus"]["memory_working_set_mb"] == 512.75
    assert ctx["prometheus"]["restarts_delta"] == 4.0
    assert ctx["loki"]["ok"] is True
    assert ctx["loki"]["line_count"] == 2
    assert "OutOfMemoryError" in ctx["loki_log_tail"]
    assert "Prometheus Time-Series" in ctx["prompt_block"]
    assert "Loki Historical Logs" in ctx["prompt_block"]

    # Verify analysis_worker enriches diagnosis with Prometheus & Loki context
    c_id = f"cls-{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        db.add(
            ClusterDB(
                id=c_id,
                name="obs-worker-cluster",
                org_id=org_id,
                raw_telemetry_json=json.dumps(
                    {
                        "issues": [
                            {
                                "pod_name": "billing-api-7f",
                                "namespace": "payments",
                                "status": "CrashLoopBackOff",
                                "restart_count": 4,
                                "message": "Back-off restarting failed container",
                                "log_tail": OWN_LOG,
                                "recent_events": ["BackOff: restarting"],
                            }
                        ]
                    }
                ),
            )
        )
        db.commit()

        captured_kwargs: dict = {}

        async def _fake_copilot(**kwargs):
            captured_kwargs.update(kwargs)
            return {
                "root_cause": "JVM heap OOM confirmed via Loki logs and Prometheus 512.75MB working set",
                "action_type": "scale_memory",
                "suggested_action": "Scale memory limit",
                "kubectl_fix_cmd": "kubectl set resources deployment/billing-api -n payments --limits=memory=1024Mi",
                "blast_radius": ["billing-api"],
                "confidence_score": 0.98,
                "ai_provider": "Custom AI + Prometheus/Loki",
            }

        monkeypatch.setattr("app.services.analysis_worker.is_custom_ai_ready", lambda **kw: True)
        monkeypatch.setattr("app.services.analysis_worker.call_custom_ai_copilot", _fake_copilot)
        monkeypatch.setattr(
            "app.services.observability_context_service.httpx.AsyncClient",
            _FakeObsAsyncClient,
        )

        res = asyncio.run(
            process_analysis_job(
                {
                    "cluster_id": c_id,
                    "cluster_name": "obs-worker-cluster",
                    "org_id": org_id,
                    "issues": [
                        {
                            "pod_name": "billing-api-7f",
                            "namespace": "payments",
                            "status": "CrashLoopBackOff",
                            "restart_count": 4,
                            "message": "Back-off restarting failed container",
                            "log_tail": OWN_LOG,
                            "recent_events": ["BackOff: restarting"],
                        }
                    ],
                },
                db=db,
            )
        )
        assert res["diagnosed_count"] == 1
        _assert_prompt_has_everything_once(captured_kwargs, ctx)

        # The scan an operator starts builds its prompt the same way.
        captured_kwargs.clear()
        monkeypatch.setattr("app.services.remediation_service.is_custom_ai_ready", lambda **kw: True)
        monkeypatch.setattr("app.services.remediation_service.call_custom_ai_copilot", _fake_copilot)
        operator = UserDB(id="usr-obs", email="obs@zelqora.test", org_id=org_id, role="admin")
        asyncio.run(run_autonomous_ai_cluster_scan_service(db, cluster_id=c_id, user=operator, auto_heal=False))
        _assert_prompt_has_everything_once(captured_kwargs, ctx)
    finally:
        purge_clusters(db, c_id)
        db.close()
