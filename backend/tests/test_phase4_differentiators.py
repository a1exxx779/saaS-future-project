import asyncio
import hashlib
import json
import math
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.agent.push_agent import _extract_pod_security_findings, collect_cluster_telemetry
from app.db.database import SessionLocal
from app.db.models import (
    ClusterDB,
    ClusterTokenDB,
    IncidentDB,
    IncidentEventDB,
    IncidentMemoryDB,
    RemediationActionDB,
)
from app.main import app
from app.services.ai_gateway import (
    _AI_CONFIG,
    call_custom_ai_copilot,
    get_ai_config,
    is_custom_ai_ready,
    update_ai_config,
)
from app.services.ai_learning import (
    generate_error_signature,
    get_or_learn_diagnosis,
    lookup_learned_confidence,
)
from app.services.analysis_worker import get_cached_diagnosis, process_analysis_job
from app.services.cost_radar import calculate_idle_cost_leaks
from app.services.security_audit import run_cluster_security_audit


def test_agent_extracts_pss_and_best_practice_findings():
    """Agent should extract CRITICAL/HIGH/MEDIUM Pod Security Standards and best-practice findings from live PodSpecs."""
    pod = {
        "metadata": {"name": "risky-api-pod", "namespace": "production"},
        "spec": {
            "hostNetwork": True,
            "hostPID": True,
            "containers": [
                {
                    "name": "api",
                    "image": "nginx:latest",
                    "securityContext": {"privileged": True, "runAsUser": 0},
                    "resources": {"requests": {"cpu": "100m", "memory": "128Mi"}},
                }
            ],
        },
        "status": {"phase": "Running", "containerStatuses": []},
    }

    findings = _extract_pod_security_findings(
        "risky-api-pod",
        "production",
        pod["spec"],
        pod["spec"]["containers"],
    )
    check_ids = {f["check_id"]: f["severity"] for f in findings}
    assert check_ids["PSS-HOST-NET"] == "CRITICAL"
    assert check_ids["PSS-HOST-PID"] == "CRITICAL"
    assert check_ids["PSS-PRIVILEGED"] == "CRITICAL"
    assert check_ids["PSS-RUN-AS-NON-ROOT"] == "HIGH"
    assert check_ids["ZQ-RESOURCE-LIMITS"] == "MEDIUM"
    assert check_ids["ZQ-IMAGE-TAG"] == "MEDIUM"

    with (
        patch("app.agent.push_agent.run_kubectl_json") as mock_k8s,
        patch("app.agent.push_agent.fetch_pod_metrics", return_value={}),
    ):
        mock_k8s.side_effect = [
            {"items": [{"metadata": {"name": "node-1"}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}]},
            {"items": [pod]},
            {"items": []},  # jobs
            {"items": []},  # cronjobs
            {"items": []},  # services
            *[{"items": []}] * 5,  # Ingresses, HTTPRoutes, GRPCRoutes, Certificates and Gateways
        ]
        telemetry = collect_cluster_telemetry("prod-eks")

    assert "security_findings" in telemetry
    assert len(telemetry["security_findings"]) == 6


def test_security_audit_parses_raw_telemetry_and_critical_counts():
    """run_cluster_security_audit should count CRITICAL/HIGH/MEDIUM PSS findings from raw_telemetry_json."""
    raw_payload = {
        "security_findings": [
            {
                "pod_name": "priv-agent",
                "namespace": "kube-system",
                "severity": "CRITICAL",
                "check_id": "CIS-5.2.1",
                "category": "Privileged Container",
                "description": "Runs privileged.",
                "recommendation": "Disable privileged mode.",
            },
            {
                "pod_name": "web-api",
                "namespace": "default",
                "severity": "HIGH",
                "check_id": "CIS-5.2.6",
                "category": "Root User Execution",
                "description": "UID 0 allowed.",
                "recommendation": "Set runAsNonRoot: true.",
            },
            {
                "pod_name": "worker",
                "namespace": "default",
                "severity": "MEDIUM",
                "check_id": "PSS-IMG-TAG",
                "category": "Mutable Image Tag",
                "description": "Uses :latest.",
                "recommendation": "Pin SHA256 digest.",
            },
        ]
    }
    cluster = SimpleNamespace(
        name="eks-prod",
        total_pods=12,
        issues=[],
        raw_telemetry_json=json.dumps(raw_payload),
    )

    report = run_cluster_security_audit([cluster])
    assert report["critical_vulnerabilities"] == 1
    assert report["high_risks"] == 1
    assert report["medium_risks"] == 1
    assert report["total_findings"] == 3
    # Three distinct checks on one pod each: critical 10 + high 5 + medium 2.
    assert report["security_score"] == round(100 * math.exp(-(10 + 5 + 2) / 100)) == 84
    assert report["security_grade"] == "B"


def test_cost_radar_provider_pricing_and_memory_waste():
    """Cost radar should differentiate AWS/AKS/GKE pricing and flag memory over-provisioning from raw telemetry."""
    raw_telemetry = json.dumps(
        {
            "namespaces": [
                {
                    "namespace": "payments",
                    "cpu_request_cores": 4.0,
                    "cpu_usage_cores": 1.0,
                    "memory_request_mb": 8192.0,
                    "memory_usage_mb": 2048.0,
                }
            ]
        }
    )
    aws_cluster = SimpleNamespace(name="aws-cluster", provider="AWS EKS", namespaces=[], raw_telemetry_json=raw_telemetry)
    aks_cluster = SimpleNamespace(name="aks-cluster", provider="Azure AKS", namespaces=[], raw_telemetry_json=raw_telemetry)
    gke_cluster = SimpleNamespace(name="gke-cluster", provider="Google GKE", namespaces=[], raw_telemetry_json=raw_telemetry)

    aws_report = calculate_idle_cost_leaks([aws_cluster])
    aks_report = calculate_idle_cost_leaks([aks_cluster])
    gke_report = calculate_idle_cost_leaks([gke_cluster])

    assert aws_report["total_leaks_found"] == 2
    types = {leak["resource_type"] for leak in aws_report["leaks"]}
    assert types == {"Over-Provisioned CPU Allocation", "Over-Provisioned Memory Allocation"}
    assert all(leak["provider"] == "AWS EKS" for leak in aws_report["leaks"])
    assert aks_report["leaks"][0]["provider"] == "Azure AKS"
    assert gke_report["leaks"][0]["provider"] == "Google GKE"

    # AWS EKS ($31.5/core, $4.2/GB) > Azure AKS ($29.0/core, $3.9/GB) > Google GKE ($28.5/core, $3.8/GB)
    assert aws_report["total_monthly_waste_usd"] > aks_report["total_monthly_waste_usd"] > gke_report["total_monthly_waste_usd"]


def test_ai_learning_does_not_inflate_success_count_on_read():
    """Calling get_or_learn_diagnosis twice must not inflate success_count or emit hardcoded 4.2s MTTR."""
    db = SessionLocal()
    try:
        sig = generate_error_signature("OOMKilled", "Exit code 137")
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.error_signature == sig).delete()
        db.commit()

        d1 = get_or_learn_diagnosis(db, "orders-pod-1", "prod", "OOMKilled", "Exit code 137", org_id="org-default")
        assert d1["is_learned"] is False

        d2 = get_or_learn_diagnosis(db, "orders-pod-2", "prod", "OOMKilled", "Exit code 137", org_id="org-default")
        assert d2["is_learned"] is True
        assert "4.2s MTTR" not in d2["learned_insight"]

        mem = db.query(IncidentMemoryDB).filter(IncidentMemoryDB.error_signature == sig).first()
        assert mem is not None
        assert mem.success_count == 1
    finally:
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.error_signature == "SIG_OOM_EXIT_137_MEMORY_EXHAUSTED").delete()
        db.commit()
        db.close()


def test_remediation_ack_updates_learning_and_records_before_after_evidence():
    """POST /telemetry/remediation-ack should store [Before -> After] evidence and update IncidentMemoryDB."""
    client = TestClient(app)
    db = SessionLocal()
    c_id = "cluster-phase4-rl-test"
    raw_token = "tok_phase4_rl_secret_12345"
    sig = generate_error_signature("CrashLoopBackOff", message="panic in main")
    try:
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.error_signature == sig).delete()
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == c_id).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == c_id).delete()
        db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id == c_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == c_id).delete()
        db.commit()

        cluster = ClusterDB(id=c_id, name="phase4-rl-cluster", org_id="org-default", provider="AWS EKS")
        tok = ClusterTokenDB(
            cluster_id=c_id,
            token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
            token_prefix=raw_token[:8],
            is_revoked=False,
        )
        inc = IncidentDB(
            cluster_id=c_id,
            org_id="org-default",
            cluster_name="phase4-rl-cluster",
            issue_type="CrashLoopBackOff",
            namespace="default",
            pod_name="checkout-api-1",
            status="ACTIVE",
            message="panic in main",
        )
        act = RemediationActionDB(
            id="act-phase4-1",
            cluster_id=c_id,
            org_id="org-default",
            action_type="restart",
            pod_name="checkout-api-1",
            namespace="default",
            status="DISPATCHED",
            reason="panic in main",
        )
        mem = IncidentMemoryDB(
            org_id="org-default",
            cluster_id=c_id,
            error_signature=sig,
            pod_name="checkout-api-1",
            namespace="default",
            root_cause="Startup panic",
            suggested_action="Restart deployment",
            kubectl_fix_cmd="kubectl rollout restart deployment/checkout-api -n default",
            success_count=1,
            fail_count=0,
            confidence_score=94,
        )
        db.add_all([cluster, tok, inc, act, mem])
        db.commit()

        resp = client.post(
            "/api/v1/telemetry/remediation-ack",
            headers={"X-Zelqora-Agent-Token": raw_token},
            json={
                "action_id": "act-phase4-1",
                "cluster_id": c_id,
                "cluster_name": "phase4-rl-cluster",
                "pod_name": "checkout-api-1",
                "namespace": "default",
                "action_type": "restart",
                "status": "COMPLETED",
                "verified": True,
                "rolled_back": False,
                "post_heal_pod_status": "Running",
                "verification_details": "Pod passed readiness probe.",
            },
        )
        assert resp.status_code == 200

        db.expire_all()
        updated_act = db.query(RemediationActionDB).filter(RemediationActionDB.id == "act-phase4-1").first()
        assert updated_act is not None
        assert updated_act.status == "COMPLETED"
        assert "[Before -> After: CrashLoopBackOff -> Running]" in (updated_act.verification_details or "")

        updated_mem = db.query(IncidentMemoryDB).filter(IncidentMemoryDB.error_signature == sig).first()
        assert updated_mem is not None
        assert updated_mem.success_count == 2
        assert updated_mem.fail_count == 0

        # Also test failed/rolled-back feedback decrements ratio via fail_count
        act2 = RemediationActionDB(
            id="act-phase4-2",
            cluster_id=c_id,
            org_id="org-default",
            action_type="restart",
            pod_name="checkout-api-1",
            namespace="default",
            status="DISPATCHED",
            reason="CrashLoopBackOff: panic in main",
        )
        db.add(act2)
        db.commit()

        resp2 = client.post(
            "/api/v1/telemetry/remediation-ack",
            headers={"X-Zelqora-Agent-Token": raw_token},
            json={
                "action_id": "act-phase4-2",
                "cluster_id": c_id,
                "cluster_name": "phase4-rl-cluster",
                "pod_name": "checkout-api-1",
                "namespace": "default",
                "action_type": "restart",
                "status": "FAILED",
                "verified": False,
                "rolled_back": True,
                "post_heal_pod_status": "CrashLoopBackOff",
                "verification_details": "Rolled back after health check timeout.",
            },
        )
        assert resp2.status_code == 200
        db.expire_all()
        updated_mem2 = db.query(IncidentMemoryDB).filter(IncidentMemoryDB.error_signature == sig).first()
        assert updated_mem2.fail_count == 1
        assert updated_mem2.confidence_score < 99
    finally:
        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == c_id).delete()
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.error_signature == sig).delete()
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == c_id).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == c_id).delete()
        db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id == c_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == c_id).delete()
        db.commit()
        db.close()


def test_analysis_worker_uses_learned_confidence():
    """Deterministic fallback in analysis_worker should apply learned historical confidence from IncidentMemoryDB."""
    db = SessionLocal()
    c_id = "cluster-phase4-worker-test"
    sig = generate_error_signature("CrashLoopBackOff", message="segfault panic")
    saved_cfg = dict(_AI_CONFIG)
    try:
        _AI_CONFIG["enabled"] = False
        _AI_CONFIG["api_key"] = ""

        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == c_id).delete()
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == c_id).delete()
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.error_signature == sig).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == c_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == c_id).delete()
        db.commit()

        issues = [
            {
                "pod_name": "worker-pod-99",
                "namespace": "default",
                "status": "CrashLoopBackOff",
                "restart_count": 4,
                "message": "segfault panic",
            }
        ]
        db.add(
            ClusterDB(
                id=c_id,
                name="worker-test",
                org_id="org-default",
                raw_telemetry_json=json.dumps({"issues": issues}),
            )
        )
        db.add(
            IncidentMemoryDB(
                org_id="org-default",
                cluster_id=c_id,
                error_signature=sig,
                pod_name="worker-pod-1",
                namespace="default",
                root_cause="Crash panic",
                suggested_action="Restart deployment",
                kubectl_fix_cmd="kubectl rollout restart deployment/worker -n default",
                success_count=3,
                fail_count=1,
                confidence_score=75,
            )
        )
        db.commit()

        learned = lookup_learned_confidence(db, "CrashLoopBackOff", None, "segfault panic", org_id="org-default")
        assert learned is not None and learned["confidence_score"] == 75

        result = asyncio.run(
            process_analysis_job(
                {"cluster_id": c_id, "cluster_name": "worker-test", "org_id": "org-default", "issues": issues},
                db=db,
            )
        )
        assert result["diagnosed_count"] == 1

        cached = get_cached_diagnosis(c_id, "worker-pod-99", "CrashLoopBackOff", 4)
        assert cached is not None
        assert "seen before (3x)" in cached["ai_provider"]
        assert cached["confidence_score"] == 0.75

        cluster = db.query(ClusterDB).filter(ClusterDB.id == c_id).first()
        enriched = json.loads(cluster.raw_telemetry_json)["issues"][0]
        assert "seen before (3x)" in enriched["ai_provider"]
        assert enriched["confidence_score"] == 0.75
    finally:
        _AI_CONFIG.clear()
        _AI_CONFIG.update(saved_cfg)
        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == c_id).delete()
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == c_id).delete()
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.error_signature == sig).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == c_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == c_id).delete()
        db.commit()
        db.close()


def test_ollama_airgapped_mode_works_without_api_key():
    """Air-gapped Ollama mode should be considered ready without an API key and omit Authorization headers."""
    saved_cfg = dict(_AI_CONFIG)
    try:
        with patch("app.services.ai_gateway.save_persisted_setting"):
            cfg = update_ai_config(
                enabled=True,
                provider="ollama",
                base_url="",
                api_key="",
                model_name="",
            )
        assert cfg["provider"] == "ollama"
        assert cfg["base_url"] == "http://localhost:11434/v1"
        assert cfg["model_name"] == "llama3.2"
        assert cfg["ready"] is True
        assert cfg["api_key_configured"] is True
        assert get_ai_config()["ollama_local_mode"] is True
        assert is_custom_ai_ready() is True

        captured_headers = {}
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "root_cause": "Local Ollama RCA: OOM on heap spike",
                                "action_type": "scale_memory",
                                "suggested_action": "Increase memory limit",
                                "kubectl_fix_cmd": "kubectl set resources deployment/api -n default --limits=memory=1Gi",
                                "blast_radius": ["api"],
                                "severity": "CRITICAL",
                                "confidence_score": 91,
                            }
                        )
                    }
                }
            ]
        }

        async def _fake_post(url, headers=None, json=None):
            captured_headers.update(headers or {})
            return mock_response

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.post = _fake_post

        with patch("app.services.ai_gateway.httpx.AsyncClient", return_value=mock_client):
            result = asyncio.run(
                call_custom_ai_copilot(
                    pod_name="api-0",
                    namespace="default",
                    status="OOMKilled",
                )
            )

        assert result is not None
        assert "Authorization" not in captured_headers
        assert result["ai_provider"] == "Ollama (llama3.2)"
        assert result["action_type"] == "scale_memory"
    finally:
        _AI_CONFIG.clear()
        _AI_CONFIG.update(saved_cfg)
