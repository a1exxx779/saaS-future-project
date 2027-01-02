"""Regression tests for Pre-P3 PR B (Audit v4): agent closed-loop ACK cluster_id, Helm RBAC, backup/restore, audit v2 hashing, packaging, and OpenCost routing."""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.security import create_access_token, get_password_hash
from app.db.audit_guard import audit_maintenance_window, purge_audit_logs_for_orgs
from app.db.database import SessionLocal
from app.db.models import (
    AuditLogDB,
    ClusterDB,
    ClusterTokenDB,
    IncidentMemoryDB,
    RemediationActionDB,
    RemediationPolicyDB,
    UserDB,
)
from app.main import app
from app.services.audit import (
    AUDIT_HASH_V2_PREFIX,
    GENESIS_HASH,
    compute_audit_entry_hash,
    record_audit_event,
    verify_org_audit_chain,
)
from tests.action_keys import AGENT_TOKEN, signed
from tests.agent_fakes import FakeCluster
from tests.db_cleanup import ensure_orgs

ROOT = Path(__file__).resolve().parents[2]


def _seed_admin(org_id: str) -> tuple[UserDB, str]:
    db = SessionLocal()
    ensure_orgs(db, org_id)
    u_id = f"usr-{uuid.uuid4().hex[:8]}"
    email = f"{u_id}@prb.test"
    try:
        user = UserDB(
            id=u_id,
            email=email,
            hashed_password=get_password_hash("TestPass123!"),
            full_name="PR B Admin",
            org_id=org_id,
            role="admin",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        db.expunge(user)
    finally:
        db.close()
    return user, create_access_token({"sub": u_id, "email": email, "org_id": org_id, "role": "admin"})


def _seed_agent_cluster(org_id: str, name: str) -> tuple[str, str]:
    c_id = f"cluster-{uuid.uuid4().hex[:8]}"
    token = f"zq_live_{uuid.uuid4().hex}"
    db = SessionLocal()
    ensure_orgs(db, org_id)
    try:
        db.add(ClusterDB(id=c_id, name=name, org_id=org_id, is_mock=False, connection_mode="agent-push"))
        db.add(
            ClusterTokenDB(
                cluster_id=c_id,
                token_hash=hashlib.sha256(token.encode()).hexdigest(),
                token_prefix=token[:12],
                is_revoked=False,
            )
        )
        db.commit()
    finally:
        db.close()
    return c_id, token


def test_c2a_push_and_ack_resolve_cluster_from_token_when_cluster_id_omitted():
    org_id = f"org-prb-{uuid.uuid4().hex[:6]}"
    c_id, token = _seed_agent_cluster(org_id, "Prod EKS Fleet")
    _, other_token = _seed_agent_cluster(org_id, "Other Fleet")
    action_id = f"act-{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        db.add(
            RemediationActionDB(
                id=action_id,
                cluster_id=c_id,
                org_id=org_id,
                action_type="restart",
                pod_name="payment-api-7b89f5d69-x92kl",
                namespace="production",
                status="DISPATCHED",
            )
        )
        db.commit()

        with TestClient(app) as client:
            # Legacy agent push without cluster_id (name slug != registered id) is bound to the token's cluster
            push = client.post(
                "/api/v1/telemetry/push",
                headers={"X-Zelqora-Agent-Token": token},
                json={"cluster_name": "Prod EKS Fleet", "overall_status": "Healthy", "pvcs": [{"name": "data-0"}]},
            )
            assert push.status_code == 200, push.text
            assert push.json()["cluster_id"] == c_id

            # ACK without cluster_id previously returned 403 (cluster-prod-eks-fleet != cluster-xxxx)
            ack = client.post(
                "/api/v1/telemetry/remediation-ack",
                headers={"X-Zelqora-Agent-Token": token},
                json={
                    "action_id": action_id,
                    "cluster_name": "Prod EKS Fleet",
                    "pod_name": "payment-api-7b89f5d69-x92kl",
                    "namespace": "production",
                    "status": "COMPLETED",
                    "verified": True,
                },
            )
            assert ack.status_code == 200, ack.text
            assert ack.json()["cluster_id"] == c_id
            assert ack.json()["action_status"] == "COMPLETED"

            # Explicit mismatched cluster_id is still rejected
            bad = client.post(
                "/api/v1/telemetry/remediation-ack",
                headers={"X-Zelqora-Agent-Token": other_token},
                json={"action_id": action_id, "cluster_id": c_id, "pod_name": "payment-api-7b89f5d69-x92kl"},
            )
            assert bad.status_code == 403

            # Cross-cluster action ownership is still enforced when cluster_id is omitted
            cross = client.post(
                "/api/v1/telemetry/remediation-ack",
                headers={"X-Zelqora-Agent-Token": other_token},
                json={"action_id": action_id, "pod_name": "payment-api-7b89f5d69-x92kl"},
            )
            assert cross.status_code == 403

        db.expire_all()
        act = db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).first()
        assert act is not None and act.status == "COMPLETED"
        stored = json.loads(db.query(ClusterDB).filter(ClusterDB.id == c_id).first().raw_telemetry_json or "{}")
        assert stored.get("pvcs") == [{"name": "data-0"}]
    finally:
        db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).delete()
        db.commit()
        db.close()


def test_c2a_agent_ack_payload_includes_cluster_id_and_payload_slicing(monkeypatch):
    from app.agent import push_agent

    captured: list[dict] = []

    cluster = FakeCluster()
    cluster.workload("api", ns="default", pod_name="api-1")
    cluster.pod("api-2", ns="default", labels={"app": "api"}, owner={"kind": "ReplicaSet", "name": "api-7b89f5d69", "controller": True})

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _fake_urlopen(req, timeout=None):
        captured.append(json.loads(req.data.decode("utf-8")))
        return _Resp()

    monkeypatch.setattr(push_agent.subprocess, "run", cluster)
    monkeypatch.setattr(push_agent.urllib.request, "urlopen", _fake_urlopen)

    ack = push_agent.execute_and_verify_remediation(
        signed({"action_id": "act-1", "action_type": "delete", "pod_name": "api-1", "namespace": "default"}),
        "Prod",
        "https://zelqora.example.com/api/v1/telemetry/push",
        AGENT_TOKEN,
        cluster_id="cluster-abc12345",
    )
    assert ack["cluster_id"] == "cluster-abc12345"
    assert ack["status"] == "COMPLETED"
    assert captured and captured[0]["cluster_id"] == "cluster-abc12345"

    # Falls back to task-provided cluster_id (server includes it in pending_actions)
    captured.clear()
    ack2 = push_agent.execute_and_verify_remediation(
        signed({"action_id": "act-2", "action_type": "delete", "pod_name": "api-2", "namespace": "default", "cluster_id": "cluster-from-task"}),
        "Prod",
        "https://zelqora.example.com/api/v1/telemetry/push",
        AGENT_TOKEN,
    )
    assert ack2["cluster_id"] == "cluster-from-task"

    # Agent slices oversized lists to the server's pydantic max_length bounds
    src = (ROOT / "backend" / "app" / "agent" / "push_agent.py").read_text(encoding="utf-8")
    for frag in ('nodes[:500]', 'issues[:1000]', 'namespaces[:500]', 'workloads[:2000]', 'pvcs[:1000]'):
        assert frag in src


def test_c3_helm_rbac_grants_logs_pvcs_replicasets_and_pod_patch():
    rbac = (ROOT / "charts" / "zelqora-agent" / "templates" / "rbac.yaml").read_text(encoding="utf-8")
    assert '"pods/log"' in rbac
    assert '"persistentvolumeclaims"' in rbac
    assert '"replicasets"' in rbac
    assert 'resources: ["services"]\n    verbs: ["get", "list"]' in rbac.replace("\r\n", "\n")  # read only, in every profile
    assert 'apiGroups: ["networking.k8s.io"]\n    resources: ["ingresses"]\n    verbs: ["get", "list"]' in rbac.replace("\r\n", "\n")
    assert 'apiGroups: ["gateway.networking.k8s.io"]\n    resources: ["httproutes", "grpcroutes"]\n    verbs: ["get", "list"]' in rbac.replace("\r\n", "\n")
    assert 'apiGroups: ["cert-manager.io"]\n    resources: ["certificates"]\n    verbs: ["get", "list"]' in rbac.replace("\r\n", "\n")
    assert 'apiGroups: ["gateway.networking.k8s.io"]\n    resources: ["gateways"]\n    verbs: ["get", "list"]' in rbac.replace("\r\n", "\n")
    assert '"secrets"' not in rbac
    # The write verbs live in one helper, used by the cluster-wide and the namespaced remediation profiles
    assert 'include "zelqora-agent.remediationRules"' in rbac.split('"remediation" }}', 1)[1].split("{{- end }}", 1)[0]
    helpers = (ROOT / "charts" / "zelqora-agent" / "templates" / "_helpers.tpl").read_text(encoding="utf-8")
    remediation_block = helpers.split('define "zelqora-agent.remediationRules"', 1)[1].split("{{- end }}", 1)[0]
    assert '"delete", "patch"' in remediation_block
    assert '"replicasets"' in remediation_block

    deploy = (ROOT / "charts" / "zelqora-agent" / "templates" / "deployment.yaml").read_text(encoding="utf-8")
    assert "runAsNonRoot: true" in deploy
    assert "allowPrivilegeEscalation: false" in deploy
    assert "readOnlyRootFilesystem: true" in deploy

    secret = (ROOT / "charts" / "zelqora-agent" / "templates" / "secret.yaml").read_text(encoding="utf-8")
    assert "if not .Values.clusterTokenSecretName" in secret


def test_h9_h10_backend_dockerfile_git_and_nginx_proxy_hardening():
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "git" in dockerfile and "ca-certificates" in dockerfile

    nginx = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "client_max_body_size 6m;" in nginx
    # Plain requests never ask for an upgrade: nothing uses a WebSocket since the terminal was removed.
    assert 'proxy_set_header Connection "";' in nginx
    assert "$http_upgrade" not in nginx and 'proxy_set_header Connection "upgrade";' not in nginx
    assert "location = /agent.py" in nginx


def test_h4_audit_v2_hash_includes_created_at_and_mixed_v1_chain_verifies():
    org_id = f"org-v2-{uuid.uuid4().hex[:6]}"
    db = SessionLocal()
    ensure_orgs(db, org_id)
    try:
        # Legacy v1 genesis row (as written by pre-PR-B code / Alembic 009 backfill)
        legacy_id = f"aud-{uuid.uuid4().hex[:10]}"
        legacy_hash = compute_audit_entry_hash(
            entry_id=legacy_id,
            org_id=org_id,
            actor_id="u1",
            actor_email="u1@x.io",
            action="AUTH_LOGIN",
            target="session",
            result="SUCCESS",
            ip_address="10.0.0.1",
            details="legacy",
            prev_hash=GENESIS_HASH,
        )
        db.add(
            AuditLogDB(
                id=legacy_id,
                org_id=org_id,
                actor_id="u1",
                actor_email="u1@x.io",
                action="AUTH_LOGIN",
                target="session",
                result="SUCCESS",
                ip_address="10.0.0.1",
                details="legacy",
                prev_hash=GENESIS_HASH,
                entry_hash=legacy_hash,
            )
        )
        db.commit()

        e2 = record_audit_event(db, action="POLICY_UPDATE", org_id=org_id, actor_id="u1", details="a|b", ip_address="10.0.0.2")
        e3 = record_audit_event(db, action="POLICY_UPDATE", org_id=org_id, actor_id="u1", details="c")
        assert e2 is not None and e3 is not None
        assert e2.prev_hash == legacy_hash
        assert e2.entry_hash.startswith(AUDIT_HASH_V2_PREFIX)
        assert e3.prev_hash == e2.entry_hash

        ver = verify_org_audit_chain(db, org_id)
        assert ver["valid"] is True, ver
        assert ver["verified_records"] == 3

        # Tampering created_at on a v2 row is now detected (v1 ignored created_at entirely)
        with audit_maintenance_window(db, reason="test: simulate owner-level created_at tampering"):
            db.execute(
                text("UPDATE audit_logs SET created_at = :ts WHERE id = :id"),
                {"ts": "2001-01-01 00:00:00.000000", "id": e2.id},
            )
        db.expire_all()
        tampered = verify_org_audit_chain(db, org_id)
        assert tampered["valid"] is False
        assert tampered["reason"] == "ENTRY_HASH_MISMATCH"
        assert tampered["broken_at_id"] == e2.id
    finally:
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.commit()
        db.close()


def test_c4_backup_export_import_with_memories_dupes_allowlists_and_audit_fields():
    org_id = f"org-bkp-{uuid.uuid4().hex[:6]}"
    _, tok = _seed_admin(org_id)
    c_id = f"cls-bkp-{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        db.add(ClusterDB(id=c_id, name="bkp-aks", org_id=org_id, provider="Azure AKS"))
        db.add(
            RemediationPolicyDB(
                cluster_id=c_id,
                org_id=org_id,
                mode="approve",
                allowed_actions_json=json.dumps(["restart", "rollback"]),
                allowed_namespaces_json=json.dumps(["payments"]),
                max_actions_per_hour=3,
            )
        )
        db.add(
            IncidentMemoryDB(
                org_id=org_id,
                cluster_id=c_id,
                error_signature="OOMKilled:pay-api",
                root_cause="Heap growth",
                suggested_action="scale_memory",
                kubectl_fix_cmd="kubectl set resources deployment/pay-api --limits=memory=1Gi",
                confidence_score=87,
            )
        )
        db.commit()
        record_audit_event(db, action="CLUSTER_REGISTER", org_id=org_id, actor_id="u", ip_address="10.1.1.1", details="seed")

        with TestClient(app) as client:
            exp = client.get("/api/v1/system/export", headers={"Authorization": f"Bearer {tok}"})
            assert exp.status_code == 200, exp.text
            bundle = exp.json()
            assert bundle["counts"]["learned_memories"] == 1
            mem = bundle["learned_memories"][0]
            assert mem["suggested_action"] == "scale_memory"
            assert mem["kubectl_fix_cmd"].startswith("kubectl set resources")
            assert bundle["policies"][0]["allowed_actions"] == ["restart", "rollback"]
            assert bundle["policies"][0]["allowed_namespaces"] == ["payments"]
            seeded_log = next(lg for lg in bundle["audit_logs"] if lg["action"] == "CLUSTER_REGISTER")
            assert seeded_log["ip_address"] == "10.1.1.1" and seeded_log["details"] == "seed"

            # Simulate data loss, then import with duplicated entries + legacy memory field aliases & float confidence
            db.query(IncidentMemoryDB).filter(IncidentMemoryDB.cluster_id == c_id).delete()
            db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == c_id).delete()
            db.commit()
            legacy_mem = {
                "cluster_id": c_id,
                "error_signature": "CrashLoop:worker",
                "root_cause": "Bad config",
                "recommended_action": "rollback",
                "kubectl_cmd": "kubectl rollout undo deployment/worker",
                "confidence_score": 0.9,
            }
            bundle["learned_memories"] = bundle["learned_memories"] * 2 + [legacy_mem]
            bundle["policies"] = bundle["policies"] * 2
            bundle["clusters"] = bundle["clusters"] * 2

            imp = client.post("/api/v1/system/import", headers={"Authorization": f"Bearer {tok}"}, json=bundle)
            assert imp.status_code == 200, imp.text
            counts = imp.json()["restored_counts"]
            assert counts["clusters"] == 1
            assert counts["policies"] == 1
            assert counts["learned_memories"] == 2

        db.expire_all()
        pol = db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == c_id).first()
        assert json.loads(pol.allowed_actions_json) == ["restart", "rollback"]
        assert json.loads(pol.allowed_namespaces_json) == ["payments"]
        restored = {m.error_signature: m for m in db.query(IncidentMemoryDB).filter(IncidentMemoryDB.cluster_id == c_id).all()}
        assert restored["OOMKilled:pay-api"].confidence_score == 87
        assert restored["CrashLoop:worker"].suggested_action == "rollback"
        assert restored["CrashLoop:worker"].kubectl_fix_cmd == "kubectl rollout undo deployment/worker"
        assert restored["CrashLoop:worker"].confidence_score == 90
        assert restored["CrashLoop:worker"].org_id == org_id
        assert verify_org_audit_chain(db, org_id)["valid"] is True
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.cluster_id == c_id).delete()
        db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == c_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == c_id).delete()
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.query(UserDB).filter(UserDB.org_id == org_id).delete()
        db.commit()
        db.close()


def test_m5_opencost_overrides_cloud_list_rates_and_unmapped_aws_region_falls_back():
    from app.services.cloud_pricing_service import STATIC_PROVIDER_RATES, fetch_aws_live_rates
    from app.services.cost_radar import calculate_idle_cost_leaks

    opencost_rate = {
        "cpu_core_usd": 10.0,
        "mem_gb_usd": 1.0,
        "storage_gb_usd": 0.05,
        "label": "OpenCost / Custom FinOps",
        "source": "LIVE_API",
    }
    rates = {k: dict(v) for k, v in STATIC_PROVIDER_RATES.items()}
    rates["opencost"] = opencost_rate
    aks_cluster = SimpleNamespace(
        name="aks-prod",
        provider="Azure AKS",
        raw_telemetry_json=json.dumps(
            {"namespaces": [{"namespace": "analytics", "cpu_request_cores": 4.0, "cpu_usage_cores": 1.0}]}
        ),
    )
    report = calculate_idle_cost_leaks([aks_cluster], provider_rates=rates, pricing_source="LIVE_CLOUD_PRICING_API")
    cpu_leak = next(lk for lk in report["leaks"] if lk["resource_type"] == "Over-Provisioned CPU Allocation")
    assert cpu_leak["provider"] == "OpenCost / Custom FinOps"
    assert cpu_leak["monthly_waste_usd"] == 30.0  # (4.0 - 1.0) * $10 (not Azure's $29 list rate)

    # Without OpenCost, AKS still uses the Azure list rate
    report_static = calculate_idle_cost_leaks([aks_cluster], provider_rates=dict(STATIC_PROVIDER_RATES))
    assert report_static["leaks"][0]["provider"] == "Azure AKS"

    # Unmapped AWS region never silently prices with us-east-1 (returns None -> static fallback)
    assert asyncio.run(fetch_aws_live_rates("me-central-1", "AKIA_TEST", "secret")) is None


def test_m4_cluster_overview_dto_exposes_pvcs():
    from app.models.schemas import ClusterOverview

    ov = ClusterOverview(
        cluster_id="c1",
        name="c1",
        provider="AKS",
        overall_status="Healthy",
        total_nodes=1,
        ready_nodes=1,
        total_pods=1,
        problematic_pods_count=0,
        last_checked_at="now",
        pvcs=[{"name": "data-0", "phase": "Bound"}],
    )
    assert ov.pvcs == [{"name": "data-0", "phase": "Bound"}]
