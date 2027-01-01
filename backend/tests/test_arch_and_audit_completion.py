import asyncio
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.agent.push_agent import (
    execute_and_verify_remediation,
    load_action_public_keys,
    verify_action_ed25519,
)
from app.api.telemetry_routes import (
    broadcaster,
    stream_live_telemetry_events,
)
from app.core.cache import response_cache
from app.db.database import SessionLocal
from app.db.models import (
    ClusterDB,
    ClusterTokenDB,
    IncidentDB,
    IncidentEventDB,
    IncidentMemoryDB,
    RemediationActionDB,
    RemediationPolicyDB,
    TelemetrySnapshotDB,
)
from app.main import RateLimitMiddleware, app
from app.services.ai_gateway import _AI_CONFIG, call_copilot_chat, update_ai_config
from app.services.cost_radar import calculate_idle_cost_leaks
from app.services.security_audit import run_cluster_security_audit
from tests.action_keys import TEST_PUBLIC_KEY
from tests.agent_fakes import FakeCluster
from tests.git_fakes import repository


def _cleanup_cluster(db, cluster_id: str, sig: str | None = None):
    db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == cluster_id).delete()
    db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster_id).delete()
    db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster_id).delete()
    db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == cluster_id).delete()
    if sig:
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.error_signature == sig).delete()
    db.query(IncidentMemoryDB).filter(IncidentMemoryDB.cluster_id == cluster_id).delete()
    db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster_id).delete()
    db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id == cluster_id).delete()
    db.query(ClusterDB).filter(ClusterDB.id == cluster_id).delete()
    db.commit()


def test_sse_stream_filters_by_org_id():
    """SSE stream must drop events from other orgs and events with no org, and deliver matching org_id events."""

    async def _run():
        user = SimpleNamespace(org_id="org-alpha")
        resp = await stream_live_telemetry_events(max_events=2, user=user)

        async def _produce():
            await asyncio.sleep(0.05)
            await broadcaster._fanout_local({"event": "LEAK_TEST", "org_id": "org-beta"})
            await broadcaster._fanout_local({"event": "NO_ORG_LEAK_TEST"})  # used to reach every tenant
            await broadcaster._fanout_local({"event": "SAFE_TEST", "org_id": "org-alpha"})

        producer = asyncio.create_task(_produce())
        chunks = []
        async for chunk in resp.body_iterator:
            text = chunk.decode("utf-8") if isinstance(chunk, bytes) else chunk
            if text.startswith("data: "):
                chunks.append(json.loads(text[6:].strip()))
        await producer
        return chunks

    events = asyncio.run(_run())
    event_names = [e["event"] for e in events]
    assert event_names == ["CONNECTED", "SAFE_TEST"]


def test_action_signing_and_agent_verification():
    """Server signs pending actions with its Ed25519 key and the agent rejects unsigned or tampered tasks."""
    client = TestClient(app)
    db = SessionLocal()
    c_id = "cluster-hmac-test"
    raw_token = "tok_hmac_secret_987654"
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()

    try:
        _cleanup_cluster(db, c_id)
        db.add(ClusterDB(id=c_id, name="hmac-cluster", org_id="org-default"))
        db.add(
            ClusterTokenDB(
                cluster_id=c_id,
                token_hash=token_hash,
                token_prefix=raw_token[:8],
                is_revoked=False,
            )
        )
        db.add(
            RemediationActionDB(
                id="act-hmac-1",
                cluster_id=c_id,
                org_id="org-default",
                action_type="restart",
                pod_name="checkout-1",
                namespace="default",
                status="PENDING",
            )
        )
        db.commit()

        resp = client.post(
            "/api/v1/telemetry/push",
            headers={"X-Zelqora-Agent-Token": raw_token},
            json={
                "cluster_id": c_id,
                "cluster_name": "hmac-cluster",
                "agent_version": "1.1.0",
                "overall_status": "Healthy",
                "total_nodes": 1,
                "ready_nodes": 1,
                "total_pods": 1,
                "problematic_pods_count": 0,
                "issues": [],
            },
        )
        assert resp.status_code == 200
        pending = resp.json()["pending_actions"]
        assert len(pending) == 1
        task = pending[0]
        assert "signature" not in task  # the HMAC keyed on the token hash (which the database holds) is gone
        keys = load_action_public_keys(TEST_PUBLIC_KEY)
        assert verify_action_ed25519({**task, "pod_name": "evil-pod"}, raw_token, keys) is not None
        assert verify_action_ed25519(task, "tok_of_another_cluster", keys) is not None

        # Valid signed task executes kubectl on the pod's Deployment
        cluster = FakeCluster()
        cluster.workload("checkout", ns="default", pod_name="checkout-1")
        with patch("app.agent.push_agent.subprocess.run", cluster):
            ack_ok = execute_and_verify_remediation(task, cluster_name="hmac-cluster", target_push_url=None, token=raw_token)
        assert ack_ok["status"] == "COMPLETED"
        assert cluster.ran("rollout restart deployment/checkout -n default")

        # Tampered pod_name fails signature verification before touching subprocess
        tampered = dict(task, pod_name="evil-pod")
        with patch("app.agent.push_agent.subprocess.run") as mock_tamper_sub:
            ack_bad = execute_and_verify_remediation(
                tampered,
                cluster_name="hmac-cluster",
                target_push_url=None,
                token=raw_token,
            )
        assert ack_bad["status"] == "FAILED"
        assert "Ed25519 signature does not match" in ack_bad["stderr"]
        assert not mock_tamper_sub.called

        # A task without the server's signature fails verification too
        unsigned = {"action_id": "act-unsigned", "action_type": "restart", "pod_name": "checkout-1", "namespace": "default"}
        ack_unsigned = execute_and_verify_remediation(
            unsigned,
            cluster_name="hmac-cluster",
            target_push_url=None,
            token=raw_token,
        )
        assert ack_unsigned["status"] == "FAILED"
        assert "not signed with a key this agent trusts" in ack_unsigned["stderr"]
    finally:
        _cleanup_cluster(db, c_id)
        db.close()


def test_redis_rate_limiter_enforces_limit_and_falls_back():
    """RateLimitMiddleware should check Redis INCR/EXPIRE when configured and fall back to None on errors."""
    mw = RateLimitMiddleware(app)

    fake_redis = AsyncMock()
    fake_redis.incr = AsyncMock(side_effect=[1, 601])
    fake_redis.expire = AsyncMock(return_value=True)

    async def _run_redis():
        with (
            patch("app.config.settings.REDIS_URL", "redis://localhost:6379/0"),
            patch("redis.asyncio.from_url", return_value=fake_redis),
        ):
            first = await mw._is_redis_rate_limited("10.0.0.5", "api", 600, 60)
            second = await mw._is_redis_rate_limited("10.0.0.5", "api", 600, 60)
        return first, second

    first, second = asyncio.run(_run_redis())
    assert first is False
    assert second is True
    fake_redis.expire.assert_awaited_once()

    # Fallback on connection error returns None so in-memory limiter takes over
    failing_redis = AsyncMock()
    failing_redis.incr = AsyncMock(side_effect=RuntimeError("redis down"))
    mw._redis = None

    async def _run_fallback():
        with (
            patch("app.config.settings.REDIS_URL", "redis://localhost:6379/0"),
            patch("redis.asyncio.from_url", return_value=failing_redis),
        ):
            return await mw._is_redis_rate_limited("10.0.0.5", "api", 600, 60)

    assert asyncio.run(_run_fallback()) is None


def test_auto_change_tracking_on_push_and_gitops_drift_and_version():
    """Telemetry push should detect image changes across pushes, report agent_version, and feed GitOps drift."""
    client = TestClient(app)
    db = SessionLocal()
    c_id = "cluster-change-diff-test"
    raw_token = "tok_change_diff_4455"

    try:
        _cleanup_cluster(db, c_id)
        db.add(ClusterDB(id=c_id, name="change-cluster", org_id="org-default"))
        db.add(
            ClusterTokenDB(
                cluster_id=c_id,
                token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                token_prefix=raw_token[:8],
                is_revoked=False,
            )
        )
        db.commit()

        # Push 1: initial image tag + argocd/flux-system namespaces
        r1 = client.post(
            "/api/v1/telemetry/push",
            headers={"X-Zelqora-Agent-Token": raw_token},
            json={
                "cluster_id": c_id,
                "cluster_name": "change-cluster",
                "agent_version": "1.1.0",
                "overall_status": "Healthy",
                "total_nodes": 2,
                "ready_nodes": 2,
                "total_pods": 5,
                "problematic_pods_count": 0,
                "namespaces": [{"namespace": "argocd", "pod_count": 2}, {"namespace": "flux-system", "pod_count": 2}],
                "workloads": [{"namespace": "prod", "pod_name": "billing-api-7d9c4b8a1f-abcde", "image": "ghcr.io/zelqora/billing:v1.0.0"}],
                "issues": [],
            },
        )
        assert r1.status_code == 200
        assert r1.json()["agent_version"] == "1.1.0"
        c_row = db.query(ClusterDB).filter(ClusterDB.id == c_id).first()
        assert json.loads(c_row.raw_telemetry_json)["agent_version"] == "1.1.0"

        # Push 2: upgraded image tag on replacement pod triggers automatic CHANGE_TRACKED event
        r2 = client.post(
            "/api/v1/telemetry/push",
            headers={"X-Zelqora-Agent-Token": raw_token},
            json={
                "cluster_id": c_id,
                "cluster_name": "change-cluster",
                "agent_version": "1.1.0",
                "overall_status": "Healthy",
                "total_nodes": 2,
                "ready_nodes": 2,
                "total_pods": 5,
                "problematic_pods_count": 0,
                "namespaces": [{"namespace": "argocd", "pod_count": 2}, {"namespace": "flux-system", "pod_count": 2}],
                "workloads": [{"namespace": "prod", "pod_name": "billing-api-6c2f1d9b4a-fghij", "image": "ghcr.io/zelqora/billing:v1.2.0"}],
                "issues": [],
            },
        )
        assert r2.status_code == 200

        chg = (
            db.query(IncidentEventDB)
            .filter(IncidentEventDB.cluster_id == c_id, IncidentEventDB.event_type == "CHANGE_TRACKED")
            .first()
        )
        assert chg is not None
        assert "image_update: ghcr.io/zelqora/billing:v1.0.0 -> ghcr.io/zelqora/billing:v1.2.0" in chg.details

        drift_resp = client.get(f"/api/v1/gitops/drift?cluster_id={c_id}")
        assert drift_resp.status_code == 200
        # A change seen in the cluster isn't drift from Git; it is listed with the cluster's changes.
        assert drift_resp.json()["drifts"] == []
        changes_resp = client.get(f"/api/v1/clusters/{c_id}/changes")
        assert changes_resp.status_code == 200 and "billing:v1.2.0" in changes_resp.text

        ctrl_resp = client.get("/api/v1/integrations/gitops/controllers")
        assert ctrl_resp.status_code == 200
        match = [c for c in ctrl_resp.json()["controllers"] if c["cluster_id"] == c_id]
        assert match and match[0]["argocd"]["namespace_detected"] is True
        assert match[0]["flux"]["namespace_detected"] is True
    finally:
        _cleanup_cluster(db, c_id)
        db.close()


def test_incident_ownership_pagerduty_opsgenie_and_tenant_export():
    """Incident assignment, PagerDuty/Opsgenie webhooks, and /system/export backup bundle must work end-to-end."""
    client = TestClient(app)
    db = SessionLocal()
    c_id = "cluster-integ-export-test"

    try:
        _cleanup_cluster(db, c_id)
        db.add(ClusterDB(id=c_id, name="integ-cluster", org_id="org-default"))
        inc = IncidentDB(
            id="inc-assign-1",
            cluster_id=c_id,
            org_id="org-default",
            cluster_name="integ-cluster",
            issue_type="CrashLoopBackOff",
            namespace="default",
            pod_name="auth-pod-1",
            status="ACTIVE",
            message="Crash loop",
        )
        db.add(inc)
        db.add(RemediationPolicyDB(cluster_id=c_id, org_id="org-default", mode="approve", max_actions_per_hour=5))
        db.commit()

        assign_resp = client.patch(
            "/api/v1/incidents/inc-assign-1/assign",
            json={"assigned_to": "oncall-alice@zelqora.io"},
        )
        assert assign_resp.status_code == 200
        assert assign_resp.json()["assigned_to"] == "oncall-alice@zelqora.io"

        detail_resp = client.get("/api/v1/incidents/inc-assign-1")
        assert detail_resp.status_code == 200
        assert detail_resp.json()["assigned_to"] == "oncall-alice@zelqora.io"
        assert "oncall-alice@zelqora.io" in detail_resp.json()["postmortem_markdown"]

        list_resp = client.get("/api/v1/incidents")
        assert list_resp.status_code == 200
        listed = [item for item in list_resp.json() if item["id"] == "inc-assign-1"]
        assert listed and listed[0]["assigned_to"] == "oncall-alice@zelqora.io"

        # PagerDuty trigger -> resolve lifecycle
        pd_trig = client.post(
            "/api/v1/integrations/pagerduty/webhook",
            json={
                "event_action": "trigger",
                "cluster_id": c_id,
                "payload": {
                    "summary": "High error rate on cart-svc",
                    "severity": "critical",
                    "component": "cart-svc",
                    "custom_details": {"pod": "cart-pod-1", "namespace": "shop"},
                },
            },
        )
        assert pd_trig.status_code == 200
        assert len(pd_trig.json()["created_incidents"]) == 1

        pd_res = client.post(
            "/api/v1/integrations/pagerduty/webhook",
            json={
                "event_action": "resolve",
                "cluster_id": c_id,
                "payload": {
                    "component": "cart-svc",
                    "custom_details": {"pod": "cart-pod-1", "namespace": "shop"},
                },
            },
        )
        assert pd_res.status_code == 200
        assert len(pd_res.json()["resolved_incidents"]) == 1

        # Opsgenie Create -> Close lifecycle
        og_create = client.post(
            "/api/v1/integrations/opsgenie/webhook",
            json={
                "action": "Create",
                "cluster_id": c_id,
                "alert": {
                    "message": "Redis latency spike",
                    "priority": "P1",
                    "entity": "redis-master",
                    "details": {"pod": "redis-0", "namespace": "cache"},
                },
            },
        )
        assert og_create.status_code == 200
        assert len(og_create.json()["created_incidents"]) == 1

        og_close = client.post(
            "/api/v1/integrations/opsgenie/webhook",
            json={
                "action": "Close",
                "cluster_id": c_id,
                "alert": {
                    "entity": "redis-master",
                    "details": {"pod": "redis-0", "namespace": "cache"},
                },
            },
        )
        assert og_close.status_code == 200
        assert len(og_close.json()["resolved_incidents"]) == 1

        export_resp = client.get("/api/v1/system/export")
        assert export_resp.status_code == 200
        bundle = export_resp.json()
        assert bundle["org_id"] == "org-default"
        assert any(c["id"] == c_id for c in bundle["clusters"])
        assert any(i["id"] == "inc-assign-1" for i in bundle["incidents"])
        assert any(p["cluster_id"] == c_id for p in bundle["policies"])
    finally:
        _cleanup_cluster(db, c_id)
        db.close()


def test_post_audit_fixes_security_cost_ollama_and_scan_policy():
    """Verifies ClusterDB security issue extraction, EKS telemetry inference, keyless Ollama, and scan policy gating."""
    client = TestClient(app)
    db = SessionLocal()
    c_id = "cluster-post-audit-test"
    orig_cfg = dict(_AI_CONFIG)

    try:
        _cleanup_cluster(db, c_id)
        raw_telemetry = json.dumps(
            {
                "agent_version": "1.1.0",
                "nodes": [
                    {
                        "name": "ip-10-0-1-12",
                        "status": "Ready",
                        "role": "worker",
                        "kubelet_version": "v1.29.3-eks-ae9a62a",
                        "cpu_capacity": "4",
                        "memory_capacity": "16Gi",
                        "container_runtime": "containerd://1.7.1",
                    }
                ],
                "namespaces": [
                    {
                        "namespace": "payments",
                        "pod_count": 4,
                        "cpu_request_cores": 4.0,
                        "cpu_usage_cores": 1.0,
                        "memory_request_mb": 256.0,
                        "memory_usage_mb": 128.0,
                    }
                ],
                "workloads": [
                    {
                        "namespace": "payments",
                        "pod_name": "checkout-worker-0",
                        "image": "ghcr.io/zelqora/checkout:v1",
                    }
                ],
                "issues": [
                    {
                        "pod_name": "checkout-worker-0",
                        "namespace": "payments",
                        "status": "OOMKilled",
                        "message": "Container killed with exit 137",
                    }
                ],
                "security_findings": [
                    {
                        "pod_name": "checkout-worker-0",
                        "namespace": "payments",
                        "severity": "CRITICAL",
                        "check_id": "CIS-5.2.1",
                        "category": "Privileged Container",
                    }
                ],
            }
        )
        cluster_row = ClusterDB(
            id=c_id,
            name="post-audit-cluster",
            org_id="org-default",
            provider="Outbound Agent",
            total_pods=4,
            raw_telemetry_json=raw_telemetry,
        )
        db.add(cluster_row)
        db.add(RemediationPolicyDB(cluster_id=c_id, org_id="org-default", mode="approve", max_actions_per_hour=5))
        db.commit()
        db.refresh(cluster_row)

        # 1. Security audit extracts BOTH PSS findings and raw_telemetry issues on a real ClusterDB row + UI keys
        sec_report = run_cluster_security_audit([cluster_row])
        assert sec_report["critical_vulnerabilities"] == 1
        assert sec_report["high_risks"] == 1
        assert sec_report["high_severity_count"] == 1
        assert sec_report["critical_severity_count"] == 1

        # 2. Cost radar infers AWS EKS from nodes[].kubelet_version when provider is "Outbound Agent"
        cost_report = calculate_idle_cost_leaks([cluster_row])
        assert cost_report["total_leaks_found"] == 1
        assert cost_report["leaks"][0]["provider"] == "AWS EKS"

        # 3. Keyless Ollama works for /settings/ai-config/models, /settings/ai-config/verify, and call_copilot_chat
        update_ai_config(
            enabled=True,
            provider="ollama",
            base_url="http://localhost:11434/v1",
            api_key="",
            model_name="llama3.2",
        )
        mock_http = AsyncMock()
        mock_http.get = AsyncMock(return_value=MagicMock(status_code=200, json=lambda: {"data": [{"id": "llama3.2"}]}))
        mock_http.post = AsyncMock(
            side_effect=[
                MagicMock(status_code=200, json=lambda: {"choices": [{"message": {"content": "PONG"}}]}),
                MagicMock(status_code=200, json=lambda: {"choices": [{"message": {"content": "Ollama SRE reply"}}]}),
            ]
        )
        ctx = AsyncMock()
        ctx.__aenter__.return_value = mock_http
        ctx.__aexit__.return_value = False

        with patch("app.services.ai_gateway.httpx.AsyncClient", return_value=ctx):
            models_resp = client.post(
                "/api/v1/settings/ai-config/models",
                json={"api_key": "", "base_url": "http://localhost:11434/v1", "provider": "ollama"},
            )
            assert models_resp.status_code == 200
            assert models_resp.json()["success"] is True

            verify_resp = client.post(
                "/api/v1/settings/ai-config/verify",
                json={"api_key": "", "base_url": "http://localhost:11434/v1", "model_name": "llama3.2"},
            )
            assert verify_resp.status_code == 200
            assert verify_resp.json()["success"] is True

            chat_res = asyncio.run(
                call_copilot_chat(
                    [{"role": "user", "content": "Why is checkout-worker OOM?"}],
                    {"total_clusters": 1, "total_pods": 4, "crashing_pods": []},
                )
            )
            assert chat_res["content"] == "Ollama SRE reply"
            assert "Ollama" in chat_res["provider"]

        # 4. /clusters/{id}/ai-scan routes through remediation_policy.py (mode="approve" -> PENDING_APPROVAL + org_id)
        _AI_CONFIG["enabled"] = False
        scan_resp = client.post(f"/api/v1/clusters/{c_id}/ai-scan?auto_heal=true")
        assert scan_resp.status_code == 200
        scan_data = scan_resp.json()
        assert scan_data["issues_scanned"] == 1
        assert scan_data["actions_queued"][0]["status"] == "PENDING_APPROVAL"
        queued_act = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == c_id).first()
        assert queued_act is not None
        assert queued_act.status == "PENDING_APPROVAL"
        assert queued_act.org_id == "org-default"

        # 5. ClusterOverview preserves agent_version, security_findings, and workload image
        response_cache.invalidate_cluster(c_id, "org-default")
        cluster_resp = client.get(f"/api/v1/clusters/{c_id}")
        assert cluster_resp.status_code == 200
        cluster_data = cluster_resp.json()
        assert cluster_data["agent_version"] == "1.1.0"
        assert len(cluster_data["security_findings"]) == 1
        assert cluster_data["workloads"][0]["image"] == "ghcr.io/zelqora/checkout:v1"

        # 6. Executive fleet-summary uses real security_score and cost_radar idle waste
        rpt_resp = client.get("/api/v1/reports/fleet-summary?format=json")
        assert rpt_resp.status_code == 200
        rpt = rpt_resp.json()
        expected_sec = float(
            run_cluster_security_audit(db.query(ClusterDB).filter(ClusterDB.org_id == "org-default").all())["security_score"]
        )
        assert rpt["executive_summary"]["security_compliance_score_pct"] == expected_sec
        row_match = [r for r in rpt["clusters_breakdown"] if r["cluster_id"] == c_id]
        assert row_match and row_match[0]["idle_cost_detected_usd"] == 94.5
    finally:
        update_ai_config(
            enabled=orig_cfg.get("enabled", False),
            provider=orig_cfg.get("provider", "groq"),
            base_url=orig_cfg.get("base_url", "https://api.groq.com/openai/v1"),
            api_key=orig_cfg.get("api_key", ""),
            model_name=orig_cfg.get("model_name", "openai/gpt-oss-120b"),
            auto_heal=orig_cfg.get("auto_heal", True),
        )
        _AI_CONFIG["api_key"] = orig_cfg.get("api_key", "")
        response_cache.invalidate_cluster(c_id, "org-default")
        _cleanup_cluster(db, c_id)
        db.close()


def test_failing_pods_and_purge_multitenant_isolation():
    """The fleet's failing pods and manual purge_expired_metrics must remain strictly scoped to the caller's org_id."""
    import uuid
    from datetime import datetime, timedelta, timezone

    from app.api.auth import require_current_user
    from app.db.models import UserDB
    from app.services.metrics_trend import purge_expired_metrics

    db = SessionLocal()
    sfx = uuid.uuid4().hex[:6]
    c_alpha = f"c-term-alpha-{sfx}"
    c_beta = f"c-term-beta-{sfx}"
    old_ts = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    try:
        db.add(
            ClusterDB(
                id=c_alpha,
                org_id="org-alpha",
                name=f"alpha-term-{sfx}",
                raw_telemetry_json=json.dumps({
                    "issues": [{"pod_name": f"alpha-pod-{sfx}", "namespace": "default", "status": "CrashLoopBackOff"}]
                }),
                is_mock=False,
            )
        )
        db.add(
            ClusterDB(
                id=c_beta,
                org_id="org-beta",
                name=f"beta-secret-{sfx}",
                raw_telemetry_json=json.dumps({
                    "issues": [{"pod_name": f"beta-secret-pod-{sfx}", "namespace": "default", "status": "OOMKilled"}]
                }),
                is_mock=False,
            )
        )
        db.add(TelemetrySnapshotDB(cluster_id=c_alpha, org_id="org-alpha", ts=old_ts, nodes=1, pods_total=2, issues_count=1))
        db.add(TelemetrySnapshotDB(cluster_id=c_beta, org_id="org-beta", ts=old_ts, nodes=1, pods_total=2, issues_count=1))
        db.commit()

        # conftest puts the default user back after each test
        app.dependency_overrides[require_current_user] = lambda: UserDB(id="usr-alpha", email="a@alpha.io", org_id="org-alpha", role="admin")
        listed = TestClient(app).get("/api/v1/fleet/failing-pods", params={"limit": 200})
        assert listed.status_code == 200
        assert f"alpha-pod-{sfx}" in listed.text
        assert f"beta-secret-pod-{sfx}" not in listed.text

        purged = purge_expired_metrics(db, retention_days=7, org_id="org-alpha")
        assert purged >= 1
        assert db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == c_alpha).count() == 0
        assert db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == c_beta).count() == 1
    finally:
        _cleanup_cluster(db, c_alpha)
        _cleanup_cluster(db, c_beta)
        db.close()


def test_self_heal_endpoint_respects_remediation_policy_approve_and_off():
    """POST /clusters/{id}/self-heal must delegate to policy engine (approve -> PENDING_APPROVAL)."""
    import uuid

    db = SessionLocal()
    client = TestClient(app)
    c_id = f"c-pol-heal-{uuid.uuid4().hex[:6]}"
    try:
        db.add(ClusterDB(id=c_id, org_id="org-default", name="PolicyHealCluster", connection_mode="agent-push", is_mock=False))
        db.add(
            RemediationPolicyDB(
                cluster_id=c_id,
                org_id="org-default",
                mode="approve",
                allowed_actions_json=json.dumps(["restart", "scale_memory"]),
                allowed_namespaces_json=json.dumps(["*"]),
                max_actions_per_hour=5,
            )
        )
        db.commit()

        resp = client.post(
            f"/api/v1/clusters/{c_id}/self-heal",
            params={"pod_name": "api-pod-7b89f5d69-abcde", "namespace": "default", "action": "restart"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "PENDING_APPROVAL"
        assert body["verification_state"] == "PENDING_APPROVAL"
        assert body["remote_agent_queued"] is False
        act = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == c_id).first()
        assert act is not None
        assert act.status == "PENDING_APPROVAL"
    finally:
        _cleanup_cluster(db, c_id)
        db.close()


def test_metrics_bearer_token_and_cost_security_metadata(monkeypatch):
    """Verifies optional METRICS_BEARER_TOKEN guard on /metrics, orphaned PVC billing, and security scanner_mode."""
    client = TestClient(app)

    monkeypatch.setenv("METRICS_BEARER_TOKEN", "scrape-secret-99")
    assert client.get("/metrics").status_code == 401
    ok_res = client.get("/metrics", headers={"Authorization": "Bearer scrape-secret-99"})
    assert ok_res.status_code == 200
    assert "zelqora_active_clusters" in ok_res.text

    pvc_cluster = SimpleNamespace(
        name="pvc-audit-cluster",
        provider="AWS EKS",
        total_pods=3,
        raw_telemetry_json=json.dumps({
            "namespaces": [],
            "pvcs": [
                {"name": "orphaned-db-vol", "namespace": "prod", "phase": "Available", "capacity_gb": 50.0, "is_orphaned": True}
            ],
            "security_findings": [
                {
                    "pod_name": "api",
                    "namespace": "prod",
                    "severity": "CRITICAL",
                    "check_id": "TRIVY_CVE",
                    "category": "Container Image CVE (Trivy)",
                    "description": "CVE-2026-0001",
                    "recommendation": "Upgrade OpenSSL",
                }
            ],
        }),
    )
    cost_res = calculate_idle_cost_leaks([pvc_cluster])
    assert cost_res["pricing_source"] == "CLOUD_LIST_RATES"
    assert len(cost_res["orphaned_pvcs"]) == 1
    assert cost_res["orphaned_pvcs"][0]["name"] == "orphaned-db-vol"
    assert cost_res["total_monthly_waste_usd"] == 5.0

    sec_res = run_cluster_security_audit([pvc_cluster])
    assert sec_res["scanner_mode"] == "PSS_RBAC_AND_TRIVY"
    assert sec_res["critical_vulnerabilities"] == 1


def test_gitops_live_manifest_diff_with_mocked_raw_yaml():
    """GET /api/v1/gitops/drift compares live workloads against fetched YAML Deployment manifests."""
    import uuid

    db = SessionLocal()
    client = TestClient(app)
    c_id = f"c-git-live-{uuid.uuid4().hex[:6]}"
    yaml_manifest = """
apiVersion: apps/v1
kind: Deployment
metadata:
  name: payment-api
  namespace: prod
spec:
  replicas: 2
  template:
    spec:
      containers:
        - name: app
          image: ghcr.io/zelqora/payment-api:v2.0.0
"""
    try:
        db.add(
            ClusterDB(
                id=c_id,
                org_id="org-default",
                name="GitOpsLiveCluster",
                total_pods=2,
                raw_telemetry_json=json.dumps({
                    "nodes": [],
                    "issues": [],
                    "workloads": [
                        {"namespace": "prod", "pod_name": "payment-api-7b89f5d69-x92kl", "image": "ghcr.io/zelqora/payment-api:v1.9.0"}
                    ],
                }),
                is_mock=False,
            )
        )
        db.commit()

        with patch("app.services.gitops_service.open_repository", repository({"apps/prod/deployment.yaml": yaml_manifest})):
            res = client.get(
                f"/api/v1/gitops/drift?cluster_id={c_id}&repo_url=https://github.com/acme/fleet-manifests&manifest_path=apps/prod/deployment.yaml&branch=main"
            )
        assert res.status_code == 200
        data = res.json()
        assert data["git_manifest_source"] == "LIVE_GIT_FETCH"
        assert any(
            d["deployment"] == "payment-api" and "GIT_IMAGE_MISMATCH" in d["drift_type"]
            for d in data["drifts"]
        )
    finally:
        _cleanup_cluster(db, c_id)
        db.close()


def test_agent_download_serves_standalone_agent_and_copilot_org_scoping():
    """Verifies standalone push_agent.py download, k8s webhook RBAC/tenant isolation, and Copilot org scoping."""
    import uuid

    from app.api.auth import require_current_user
    from app.db.models import UserDB

    client = TestClient(app)

    # 1. GET /agent.py serves the full standalone push_agent.py rather than the 12-line root wrapper
    script_res = client.get("/agent.py")
    assert script_res.status_code == 200
    assert len(script_res.text) > 10000
    assert "AGENT_VERSION" in script_res.text
    chk_res = client.get("/api/v1/agent/checksum")
    assert chk_res.status_code == 200
    assert script_res.headers.get("X-Agent-SHA256") == chk_res.json()["sha256"]

    db = SessionLocal()
    org_a_cid = f"c-org-a-{uuid.uuid4().hex[:6]}"
    org_b_cid = f"c-org-b-{uuid.uuid4().hex[:6]}"
    sig_a = f"SIG_ALPHA_{uuid.uuid4().hex[:6]}"
    sig_b = f"SIG_BETA_{uuid.uuid4().hex[:6]}"
    viewer_a = UserDB(id="u-view-a", email="view-a@zelqora.io", hashed_password="x", role="viewer", org_id="org-alpha")
    op_a = UserDB(id="u-op-a", email="op-a@zelqora.io", hashed_password="x", role="operator", org_id="org-alpha")

    try:
        db.add_all(
            [
                ClusterDB(
                    id=org_a_cid,
                    org_id="org-alpha",
                    name="AlphaProdCluster",
                    overall_status="Degraded",
                    total_pods=12,
                    raw_telemetry_json=json.dumps(
                        {
                            "issues": [
                                {"pod_name": "alpha-api-0", "namespace": "alpha-ns", "status": "CrashLoopBackOff"}
                            ]
                        }
                    ),
                ),
                ClusterDB(
                    id=org_b_cid,
                    org_id="org-beta",
                    name="BetaSecretCluster",
                    overall_status="Critical",
                    total_pods=99,
                    raw_telemetry_json=json.dumps(
                        {
                            "issues": [
                                {"pod_name": "beta-secret-0", "namespace": "beta-ns", "status": "OOMKilled"}
                            ]
                        }
                    ),
                ),
                IncidentMemoryDB(
                    org_id="org-alpha",
                    cluster_id=org_a_cid,
                    error_signature=sig_a,
                    pod_name="alpha-api-0",
                    namespace="alpha-ns",
                    root_cause="Alpha crash",
                    suggested_action="Restart",
                    kubectl_fix_cmd="kubectl rollout restart deployment/alpha -n alpha-ns",
                    confidence_score=91,
                ),
                IncidentMemoryDB(
                    org_id="org-beta",
                    cluster_id=org_b_cid,
                    error_signature=sig_b,
                    pod_name="beta-secret-0",
                    namespace="beta-ns",
                    root_cause="Beta leak",
                    suggested_action="Scale",
                    kubectl_fix_cmd="kubectl set resources deployment/beta --limits=memory=2Gi -n beta-ns",
                    confidence_score=88,
                ),
            ]
        )
        db.commit()

        # 2. Webhook RBAC + tenant check
        webhook_payload = {
            "cluster_id": org_b_cid,
            "cluster_name": "BetaSecretCluster",
            "event_reason": "OOMKilled",
            "message": "Pod exceeded limit",
            "namespace": "beta-ns",
            "pod_name": "beta-secret-0",
            "severity": "CRITICAL",
        }
        app.dependency_overrides[require_current_user] = lambda: viewer_a
        assert client.post("/api/v1/k8s/events-webhook", json=webhook_payload).status_code == 403

        app.dependency_overrides[require_current_user] = lambda: op_a
        assert client.post("/api/v1/k8s/events-webhook", json=webhook_payload).status_code == 404
        ok_hook = client.post(
            "/api/v1/k8s/events-webhook",
            json={**webhook_payload, "cluster_id": org_a_cid, "cluster_name": "AlphaProdCluster"},
        )
        assert ok_hook.status_code == 200
        assert ok_hook.json()["org_id"] == "org-alpha"

        # 3. Copilot learning-stats scoped to org-alpha only
        stats_res = client.get("/api/v1/copilot/learning-stats")
        assert stats_res.status_code == 200
        sigs = [p["signature"] for p in stats_res.json()["patterns"]]
        assert sig_a in sigs
        assert sig_b not in sigs

        # 4. Copilot chat without fleet_context auto-populates org-alpha telemetry only
        captured_ctx = {}

        async def _fake_chat(messages, fleet_context=None, db=None, org_id=None, **kwargs):
            captured_ctx.update(fleet_context or {})
            return {"role": "assistant", "content": "ok", "provider": "Built-in"}

        with patch("app.services.ai_gateway.call_copilot_chat", side_effect=_fake_chat):
            chat_res = client.post(
                "/api/v1/copilot/chat",
                json={"messages": [{"role": "user", "content": "What is failing in my fleet?"}]},
            )
        assert chat_res.status_code == 200
        assert captured_ctx["total_clusters"] == 1
        assert captured_ctx["total_pods"] == 12
        assert "AlphaProdCluster" in captured_ctx["clusters_summary"]
        assert "BetaSecretCluster" not in captured_ctx["clusters_summary"]
        assert any(p["pod_name"] == "alpha-api-0" for p in captured_ctx["crashing_pods"])
        assert not any(p["pod_name"] == "beta-secret-0" for p in captured_ctx["crashing_pods"])
    finally:
        app.dependency_overrides.clear()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == org_a_cid).delete()
        _cleanup_cluster(db, org_a_cid, sig=sig_a)
        _cleanup_cluster(db, org_b_cid, sig=sig_b)
        db.close()
