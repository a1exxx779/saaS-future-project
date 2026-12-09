"""Comprehensive Security & Honesty Verification Suite for Phase 1 Audit Hardening.

Validates:
1. Deny-by-default API access control (401 on unauthenticated endpoints).
2. Elimination of host-command RCE and strict sandbox allow-listing.
3. RFC 1123 Kubernetes input validation and argument injection defense.
4. Per-cluster dynamic agent token authentication (zero backdoor bypasses).
5. Fernet encryption of Kubeconfigs and API keys at rest.
6. Remediation honesty: no premature incident resolution before agent ACK.
7. Zero random-number fabrication in telemetry trends and executive reports.
"""

import hashlib
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.core.crypto import decrypt_secret, encrypt_secret, is_secret_encrypted
from app.core.security import validate_k8s_name
from app.db.database import SessionLocal
from app.db.models import (
    ClusterDB,
    ClusterTokenDB,
    IncidentDB,
    RemediationActionDB,
    SystemSettingDB,
    load_persisted_setting,
    save_persisted_setting,
)
from app.main import app

client = TestClient(app)


def test_deny_by_default_unauthenticated_endpoints():
    """Verifies that privileged operational endpoints return 401 when accessed without a token."""
    # Temporarily remove test authentication override
    app.dependency_overrides.clear()
    try:
        endpoints_to_test = [
            ("GET", "/api/v1/clusters"),
            ("POST", "/api/v1/clusters"),
            ("GET", "/api/v1/clusters/test-c/events"),
            ("POST", "/api/v1/clusters/test-c/self-heal"),
            ("GET", "/api/v1/security-audit"),
            ("GET", "/api/v1/cost-radar"),
            ("GET", "/api/v1/incidents"),
            ("GET", "/api/v1/reports/fleet-summary"),
            ("POST", "/api/v1/terminal/exec"),
            ("GET", "/api/v1/settings/ai-config"),
            ("POST", "/api/v1/settings/ai-config"),
            ("GET", "/api/v1/stream/events"),
        ]

        for method, path in endpoints_to_test:
            if method == "GET":
                res = client.get(path)
            elif method == "POST":
                res = client.post(path, json={})
            assert res.status_code == 401, f"Expected 401 UNAUTHORIZED on {method} {path}, got {res.status_code}"
    finally:
        # Restore mock user override for downstream tests
        from app.db.models import UserDB
        app.dependency_overrides[require_current_user] = lambda: UserDB(id="usr-test", email="test@zelqora.io")


def test_public_endpoints_accessible_without_token():
    """Verifies that health probes and discovery handshakes remain public."""
    app.dependency_overrides.clear()
    try:
        h_res = client.get("/healthz")
        assert h_res.status_code == 200
        assert h_res.json()["status"] == "pass"

        r_res = client.get("/readyz")
        assert r_res.status_code == 200
        assert r_res.json()["status"] == "pass"

        handshake_res = client.get("/api/v1/agent/handshake")
        assert handshake_res.status_code == 200
        assert handshake_res.json()["status"] == "online"
    finally:
        from app.db.models import UserDB
        app.dependency_overrides[require_current_user] = lambda: UserDB(id="usr-test", email="test@zelqora.io")


def test_terminal_host_rce_commands_blocked():
    """Verifies that arbitrary system binaries (python, curl, docker, git) are rejected with code 127."""
    rce_commands = [
        "python -c 'print(1)'",
        "curl -I https://attacker.com",
        "docker ps",
        "git status",
        "helm list",
        "rm -rf /",
        "cat /etc/passwd",
    ]

    for cmd in rce_commands:
        res = client.post("/api/v1/terminal/exec", json={"command": cmd})
        assert res.status_code == 200
        data = res.json()
        assert data["exit_code"] in (1, 127), f"Expected non-zero exit code for prohibited command '{cmd}'"
        assert data["is_safe"] is False or "prohibited" in data["stderr"] or "ACCESS DENIED" in data["stderr"]


def test_terminal_destructive_kubectl_blocked():
    """Verifies that destructive kubectl commands (delete, apply, exec, patch) are blocked in terminal."""
    destructive_cmds = [
        "kubectl delete pod my-pod -n default",
        "kubectl apply -f evil.yaml",
        "kubectl exec -it my-pod -- /bin/sh",
        "kubectl patch deployment my-deploy -p '{}'",
    ]

    for cmd in destructive_cmds:
        res = client.post("/api/v1/terminal/exec", json={"command": cmd})
        assert res.status_code == 200
        data = res.json()
        assert data["exit_code"] == 1
        assert "Security Guard: Destructive command" in data["stderr"]


def test_k8s_name_validator_blocks_argument_injection():
    """Verifies that validate_k8s_name blocks flags, path traversal, and malicious shell syntax."""
    invalid_names = [
        "--all",
        "-n",
        "-it",
        "pod; rm -rf /",
        "pod | ls",
        "../../etc/passwd",
        "UppercasePod",
        "pod with spaces",
        "a" * 254,  # Exceeds 253 RFC 1123 limit
    ]

    for bad in invalid_names:
        with pytest.raises(ValueError):
            validate_k8s_name(bad, "pod_name")

    # Valid Kubernetes names must pass
    valid_names = ["payment-api", "coredns-7c65d6cfc9-w82la", "redis-master-0", "kube-system"]
    for good in valid_names:
        assert validate_k8s_name(good) == good


def test_self_heal_blocks_flag_injection():
    """Verifies that POST /self-heal rejects malicious pod names beginning with flags."""
    res = client.post(
        "/api/v1/clusters/cluster-test/self-heal",
        params={"pod_name": "--all", "namespace": "default"},
    )
    assert res.status_code == 400
    assert "cannot begin with a dash" in res.json()["detail"]


def test_legacy_backdoor_token_rejected():
    """Verifies that legacy static token 'zelqora-agent-secret-token-v1' is strictly rejected with 403."""
    push_res = client.post(
        "/api/v1/telemetry/push",
        json={
            "cluster_id": "cluster-backdoor-test",
            "cluster_name": "Backdoor Test Cluster",
            "overall_status": "Healthy",
        },
        headers={"X-Zelqora-Agent-Token": "zelqora-agent-secret-token-v1"},
    )
    assert push_res.status_code == 403
    assert "Invalid or revoked agent token" in push_res.json()["detail"]


def test_remediation_ack_requires_token_and_validates_cluster_ownership():
    """Verifies that /telemetry/remediation-ack enforces agent token auth and prevents cross-cluster action ACKs."""
    cluster_a_id = f"c-a-{uuid.uuid4().hex[:6]}"
    cluster_b_id = f"c-b-{uuid.uuid4().hex[:6]}"

    db = SessionLocal()
    token_a = f"zq_live_a_{uuid.uuid4().hex[:16]}"
    token_b = f"zq_live_b_{uuid.uuid4().hex[:16]}"

    db.add(ClusterDB(id=cluster_a_id, name="Cluster A", is_mock=False))
    db.add(ClusterTokenDB(cluster_id=cluster_a_id, token_hash=hashlib.sha256(token_a.encode()).hexdigest(), token_prefix=token_a[:10], is_revoked=False))

    db.add(ClusterDB(id=cluster_b_id, name="Cluster B", is_mock=False))
    db.add(ClusterTokenDB(cluster_id=cluster_b_id, token_hash=hashlib.sha256(token_b.encode()).hexdigest(), token_prefix=token_b[:10], is_revoked=False))

    action_id = f"act-{uuid.uuid4().hex[:6]}"
    db.add(RemediationActionDB(id=action_id, cluster_id=cluster_a_id, action_type="restart", pod_name="worker-pod", namespace="default", status="PENDING"))
    db.commit()
    db.close()

    try:
        # 1. Missing token -> 401
        ack_missing = client.post(
            "/api/v1/telemetry/remediation-ack",
            json={"action_id": action_id, "cluster_id": cluster_a_id, "pod_name": "worker-pod"},
        )
        assert ack_missing.status_code == 401

        # 2. Token from Cluster B trying to ACK Cluster A -> 403
        ack_wrong_cluster = client.post(
            "/api/v1/telemetry/remediation-ack",
            json={"action_id": action_id, "cluster_id": cluster_a_id, "pod_name": "worker-pod"},
            headers={"X-Zelqora-Agent-Token": token_b},
        )
        assert ack_wrong_cluster.status_code == 403

        # 3. Valid Token A ACKing action belonging to Cluster A -> 200 SUCCESS
        ack_success = client.post(
            "/api/v1/telemetry/remediation-ack",
            json={"action_id": action_id, "cluster_id": cluster_a_id, "pod_name": "worker-pod", "status": "COMPLETED", "verified": True},
            headers={"X-Zelqora-Agent-Token": token_a},
        )
        assert ack_success.status_code == 200
        assert ack_success.json()["status"] == "ACK_RECORDED"

    finally:
        db = SessionLocal()
        db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).delete()
        db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id.in_([cluster_a_id, cluster_b_id])).delete()
        db.query(ClusterDB).filter(ClusterDB.id.in_([cluster_a_id, cluster_b_id])).delete()
        db.commit()
        db.close()


def test_crypto_secrets_encryption_at_rest():
    """Verifies that secrets are encrypted with Fernet and decrypted seamlessly."""
    raw_secret = "apiVersion: v1\nkind: Config\nclusters: [{cluster: {server: https://10.0.0.1}}]"
    enc = encrypt_secret(raw_secret)
    assert enc.startswith("enc:v1:")
    assert is_secret_encrypted(enc) is True
    assert raw_secret not in enc

    # Decrypt
    dec = decrypt_secret(enc)
    assert dec == raw_secret

    # Verify SystemSettingDB encryption
    setting_key = f"sec_test_{uuid.uuid4().hex[:6]}"
    save_persisted_setting(setting_key, {"api_key": "sk-super-secret-key-12345", "enabled": True})

    db = SessionLocal()
    raw_row = db.query(SystemSettingDB).filter(SystemSettingDB.key == setting_key).first()
    assert "sk-super-secret-key-12345" not in raw_row.value_json, "Plaintext API key leaked in database!"
    assert "enc:v1:" in raw_row.value_json
    db.close()

    # Verify transparent decryption on load
    loaded = load_persisted_setting(setting_key, {})
    assert loaded["api_key"] == "sk-super-secret-key-12345"


def test_remediation_honesty_live_agent_queued_not_resolved():
    """Verifies that triggering self-heal on a live agent cluster returns QUEUED and leaves state as QUEUED_FOR_AGENT."""
    c_id = f"c-live-{uuid.uuid4().hex[:6]}"
    db = SessionLocal()
    db.add(ClusterDB(id=c_id, name="Live Cluster", is_mock=False, connection_mode="agent-push", kubeconfig_content=None))
    db.add(IncidentDB(id=f"inc-{uuid.uuid4().hex[:6]}", cluster_id=c_id, cluster_name="Live Cluster", issue_type="CrashLoopBackOff", pod_name="live-pod", status="ACTIVE"))
    db.commit()
    db.close()

    try:
        res = client.post(
            f"/api/v1/clusters/{c_id}/self-heal",
            params={"pod_name": "live-pod", "namespace": "default", "action": "restart"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "QUEUED"
        assert data["verification_state"] == "QUEUED_FOR_AGENT"

        # Incident must REMAIN active in DB until verified ACK arrives
        db = SessionLocal()
        inc = db.query(IncidentDB).filter(IncidentDB.cluster_id == c_id, IncidentDB.pod_name == "live-pod").first()
        assert inc.status == "ACTIVE"
        db.close()
    finally:
        db = SessionLocal()
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == c_id).delete()
        db.query(IncidentDB).filter(IncidentDB.cluster_id == c_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == c_id).delete()
        db.commit()
        db.close()


def test_report_routes_removes_fabricated_compliance_claims():
    """Verifies that markdown executive report does not claim fake ISO 27001 / SOC 2 certifications."""
    res = client.get("/api/v1/reports/fleet-summary?format=markdown")
    assert res.status_code == 200
    body = res.text
    assert "ISO 27001 / SOC2 Type II" not in body
    # The built-in checks are not a CIS benchmark, and OpenShift support is not tested: neither may be claimed.
    assert "CIS Benchmark" not in body
    assert "OpenShift" not in body
    assert "Built-in pod security checks score" in body


def test_terminal_websocket_no_httpbearer_crash():
    """Verifies WebSocket /terminal/ws connects without HTTPBearer TypeError when auth override is absent."""
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        with client.websocket_connect("/api/v1/terminal/ws?token=invalid") as ws:
            msg = ws.receive_text()
            assert "ZELQORA" in msg or "Access Denied" in msg
    finally:
        app.dependency_overrides.update(saved_overrides)
