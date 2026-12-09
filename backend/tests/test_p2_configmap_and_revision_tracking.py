"""Tests for P2-6: ConfigMap SHA-256 hash, Deployment revision, and PodSpec template change tracking."""

from __future__ import annotations

import hashlib
import json
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.agent.push_agent import (
    _compute_pod_template_hash,
    _extract_pod_configmap_refs,
    collect_configmap_hashes,
    collect_deployment_revisions,
)
from app.core.security import create_access_token, get_password_hash
from app.db.database import SessionLocal
from app.db.models import ClusterDB, ClusterTokenDB, IncidentEventDB, TelemetrySnapshotDB, UserDB
from app.main import app
from tests.db_cleanup import ensure_orgs


def _seed_admin_and_cluster() -> tuple[str, str, str, str, str]:
    org_id = f"org-chg-{uuid.uuid4().hex[:8]}"
    u_id = f"usr-{uuid.uuid4().hex[:8]}"
    email = f"{u_id}@chg.test"
    c_id = f"cls-chg-{uuid.uuid4().hex[:8]}"
    raw_agent_tok = f"zq_agent_{uuid.uuid4().hex}"
    tok_hash = hashlib.sha256(raw_agent_tok.encode("utf-8")).hexdigest()

    db = SessionLocal()
    ensure_orgs(db, org_id)
    try:
        db.add(
            UserDB(
                id=u_id,
                email=email,
                hashed_password=get_password_hash("TestPass123!"),
                full_name="Change Admin",
                org_id=org_id,
                role="admin",
                is_active=True,
            )
        )
        db.add(
            ClusterDB(
                id=c_id,
                org_id=org_id,
                name="eks-change-test",
                provider="AWS EKS",
                connection_mode="agent-push",
            )
        )
        db.add(ClusterTokenDB(cluster_id=c_id, token_hash=tok_hash))
        db.commit()
    finally:
        db.close()

    jwt_tok = create_access_token({"sub": u_id, "email": email, "org_id": org_id, "role": "admin"})
    return org_id, u_id, c_id, raw_agent_tok if jwt_tok else "", jwt_tok


def test_agent_extracts_configmap_refs_hashes_without_leaking_values_and_deployment_revisions():
    pod_spec = {
        "serviceAccountName": "checkout-sa",
        "volumes": [
            {"name": "cfg-vol", "configMap": {"name": "checkout-config"}},
            {"name": "proj-vol", "projected": {"sources": [{"configMap": {"name": "feature-flags"}}]}},
        ],
        "containers": [
            {
                "name": "checkout",
                "image": "ghcr.io/acme/checkout:v1.0.0",
                "envFrom": [{"configMapRef": {"name": "shared-env"}}],
                "env": [
                    {"name": "DB_PASSWORD", "value": "super-secret-plaintext-pwd"},
                    {"name": "REGION", "valueFrom": {"configMapKeyRef": {"name": "region-cfg", "key": "aws_region"}}},
                ],
                "resources": {"limits": {"cpu": "500m", "memory": "512Mi"}},
            }
        ],
    }

    refs = _extract_pod_configmap_refs(pod_spec)
    assert refs == ["checkout-config", "feature-flags", "region-cfg", "shared-env"]

    h1 = _compute_pod_template_hash(pod_spec, pod_spec["containers"])
    assert len(h1) == 12
    assert "super-secret-plaintext-pwd" not in h1

    # Changing an env var mutates the irreversible template hash
    pod_spec["containers"][0]["env"][0]["value"] = "rotated-password-v2"
    h2 = _compute_pod_template_hash(pod_spec, pod_spec["containers"])
    assert h1 != h2

    # Mock kubectl get deployments & configmaps
    dep_json = {
        "items": [
            {
                "metadata": {
                    "name": "checkout",
                    "namespace": "payments",
                    "generation": 5,
                    "annotations": {"deployment.kubernetes.io/revision": "5"},
                },
                "spec": {"replicas": 3, "template": {"spec": pod_spec}},
                "status": {"updatedReplicas": 3, "readyReplicas": 3},
            }
        ]
    }
    cm_json = {
        "items": [
            {
                "metadata": {"name": "checkout-config", "namespace": "payments", "resourceVersion": "1042"},
                "data": {"API_TIMEOUT": "30s", "SECRET_URL": "https://internal.sensitive"},
            },
            {
                "metadata": {"name": "kube-root-ca.crt", "namespace": "payments", "resourceVersion": "1"},
                "data": {"ca.crt": "CERTDATA"},
            },
        ]
    }

    class _Proc:
        def __init__(self, payload: dict):
            self.returncode = 0
            self.stdout = json.dumps(payload)
            self.stderr = ""

    with patch("app.agent.push_agent.subprocess.run", side_effect=[_Proc(dep_json), _Proc(cm_json)]):
        deps = collect_deployment_revisions()
        cms = collect_configmap_hashes({("payments", "checkout-config")})

    assert len(deps) == 1
    assert deps[0]["name"] == "checkout"
    assert deps[0]["revision"] == "5"
    assert "checkout-config" in deps[0]["configmap_refs"]

    # kube-root-ca.crt skipped; raw ConfigMap data values are NEVER present in exported dict
    assert len(cms) == 1
    assert cms[0]["name"] == "checkout-config"
    assert cms[0]["key_count"] == 2
    assert len(cms[0]["data_hash"]) == 12
    serialized_cm = json.dumps(cms[0])
    assert "internal.sensitive" not in serialized_cm

    # Referenced ConfigMaps are prioritized even if >200 unrelated ConfigMaps appear earlier alphabetically
    many_items = [
        {"metadata": {"name": f"aaa-unreferenced-{i:03d}", "namespace": "kube-system"}, "data": {"k": str(i)}}
        for i in range(210)
    ] + [
        {"metadata": {"name": "zzz-critical-referenced", "namespace": "payments"}, "data": {"PORT": "8443"}}
    ]
    with patch("app.agent.push_agent.subprocess.run", return_value=_Proc({"items": many_items})):
        capped_cms = collect_configmap_hashes({("payments", "zzz-critical-referenced")})
    assert len(capped_cms) == 200
    assert capped_cms[0]["name"] == "zzz-critical-referenced"


def test_telemetry_push_tracks_configmap_deployment_revision_template_and_image_changes():
    org_id, u_id, c_id, agent_tok, jwt_tok = _seed_admin_and_cluster()
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    db = SessionLocal()
    try:
        with TestClient(app) as client:
            # Push 1: baseline snapshot
            push1 = {
                "cluster_id": c_id,
                "cluster_name": "eks-change-test",
                "overall_status": "Healthy",
                "total_nodes": 2,
                "ready_nodes": 2,
                "total_pods": 2,
                "problematic_pods_count": 0,
                "workloads": [
                    {
                        "namespace": "payments",
                        "pod_name": "checkout-7b89f5d69-abc12",
                        "image": "ghcr.io/acme/checkout:v1.0.0",
                        "deployment_revision": "4",
                        "configmap_refs": ["checkout-config"],
                        "pod_template_hash": "aabbccddeeff",
                        "ready": "2/2",
                    }
                ],
                "deployments": [
                    {"name": "checkout", "namespace": "payments", "revision": "4", "configmap_refs": ["checkout-config"]}
                ],
                "configmaps": [
                    {"name": "checkout-config", "namespace": "payments", "data_hash": "111122223333", "key_count": 3}
                ],
                "issues": [],
            }
            r1 = client.post("/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": agent_tok}, json=push1)
            assert r1.status_code == 200

            # Push 2: ConfigMap hash changed + Deployment revision bumped + PodSpec template changed (same image!)
            push2 = {
                **push1,
                "workloads": [
                    {
                        "namespace": "payments",
                        "pod_name": "checkout-6c99a1b22-xyz99",
                        "image": "ghcr.io/acme/checkout:v1.0.0",
                        "deployment_revision": "5",
                        "configmap_refs": ["checkout-config"],
                        "pod_template_hash": "998877665544",
                        "ready": "2/2",
                    }
                ],
                "deployments": [
                    {"name": "checkout", "namespace": "payments", "revision": "5", "configmap_refs": ["checkout-config"]}
                ],
                "configmaps": [
                    {"name": "checkout-config", "namespace": "payments", "data_hash": "ffffeeeedddd", "key_count": 3}
                ],
            }
            r2 = client.post("/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": agent_tok}, json=push2)
            assert r2.status_code == 200

            # Query structured changes endpoint
            chg_res = client.get(f"/api/v1/clusters/{c_id}/changes", headers={"Authorization": f"Bearer {jwt_tok}"})
            assert chg_res.status_code == 200
            changes = chg_res.json()["changes"]
            types_by_row = {c["change_type"]: c for c in changes}

            assert "deployment_revision" in types_by_row
            assert types_by_row["deployment_revision"]["previous_value"] == "rev 4"
            assert types_by_row["deployment_revision"]["new_value"] == "rev 5"
            assert types_by_row["deployment_revision"]["revision"] == "5"
            assert types_by_row["deployment_revision"]["pod_name"] == "checkout"

            assert "configmap_update" in types_by_row
            assert "checkout-config" in types_by_row["configmap_update"]["previous_value"]
            assert types_by_row["configmap_update"]["pod_name"] == "checkout"

            assert "spec_template_update" in types_by_row
            assert types_by_row["spec_template_update"]["previous_value"] == "sha256:aabbccddeeff"
            assert types_by_row["spec_template_update"]["new_value"] == "sha256:998877665544"

            # Verify exact workload diagnosis cache eviction does not collide with prefix-sharing sibling workloads
            from app.services.analysis_worker import _DIAGNOSIS_CACHE
            from app.services.change_tracking_service import _invalidate_diagnosis_cache_for_workload

            _DIAGNOSIS_CACHE[f"{c_id}:checkout-6c99a1b22-xyz99:CrashLoopBackOff:1"] = {"root_cause": "stale"}
            _DIAGNOSIS_CACHE[f"{c_id}:checkout-gateway-11223344-abcde:CrashLoopBackOff:1"] = {"root_cause": "keep"}
            _invalidate_diagnosis_cache_for_workload(c_id, "checkout")
            assert f"{c_id}:checkout-6c99a1b22-xyz99:CrashLoopBackOff:1" not in _DIAGNOSIS_CACHE
            assert f"{c_id}:checkout-gateway-11223344-abcde:CrashLoopBackOff:1" in _DIAGNOSIS_CACHE
            _DIAGNOSIS_CACHE.pop(f"{c_id}:checkout-gateway-11223344-abcde:CrashLoopBackOff:1", None)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == c_id).delete()
        db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == c_id).delete()
        db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id == c_id).delete()
        db.query(ClusterDB).filter(ClusterDB.id == c_id).delete()
        db.query(UserDB).filter(UserDB.id == u_id).delete()
        db.commit()
        db.close()
