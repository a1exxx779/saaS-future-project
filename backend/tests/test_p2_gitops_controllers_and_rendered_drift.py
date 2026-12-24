"""Tests for P2-5: Argo CD / Flux v2 live API status and Kustomize / Helm rendered GitOps drift."""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token, get_password_hash
from app.db.audit_guard import purge_audit_logs_for_orgs
from app.db.database import SessionLocal
from app.db.models import ClusterDB, OrgSettingDB, UserDB
from app.main import app
from app.services.gitops_service import detect_gitops_drift_service
from tests.db_cleanup import ensure_orgs


def _seed_user(org_id: str, role: str = "admin") -> tuple[UserDB, str]:
    db = SessionLocal()
    ensure_orgs(db, org_id)
    u_id = f"usr-{uuid.uuid4().hex[:8]}"
    email = f"{u_id}@gitops.test"
    try:
        user = UserDB(
            id=u_id,
            email=email,
            hashed_password=get_password_hash("TestPass123!"),
            full_name=f"GitOps {role}",
            org_id=org_id,
            role=role,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        db.expunge(user)
    finally:
        db.close()
    tok = create_access_token({"sub": u_id, "email": email, "org_id": org_id, "role": role})
    return user, tok


class _FakeSyncResp:
    def __init__(self, status_code: int, text_body: str = ""):
        self.status_code = status_code
        self.text = text_body


def test_kustomize_rendered_manifest_detects_image_and_replica_drift(monkeypatch):
    org_id = f"org-kust-{uuid.uuid4().hex[:8]}"
    user, _ = _seed_user(org_id, role="admin")
    cls_id = f"cls-kust-{uuid.uuid4().hex[:8]}"

    kustomization_yaml = """
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
namespace: payments
namePrefix: prod-
resources:
  - deployment.yaml
images:
  - name: ghcr.io/acme/checkout
    newName: ghcr.io/acme/checkout-secure
    newTag: v2.4.1
replicas:
  - name: checkout
    count: 3
"""
    base_deployment_yaml = """
apiVersion: apps/v1
kind: Deployment
metadata:
  name: checkout
spec:
  replicas: 1
  template:
    spec:
      containers:
        - name: app
          image: ghcr.io/acme/checkout:v1.0.0
          resources:
            limits:
              cpu: "500m"
              memory: "512Mi"
"""

    def _fake_http_get(url: str, **kwargs):
        if url.endswith("/kustomization.yaml"):
            return _FakeSyncResp(200, kustomization_yaml)
        if url.endswith("/deployment.yaml"):
            return _FakeSyncResp(200, base_deployment_yaml)
        return _FakeSyncResp(404, "")

    # Keep URL validation hermetic: made-up hosts "resolve" to a public IP.
    monkeypatch.setattr(
        "app.core.egress._resolve_and_validate_addrinfo",
        lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", int(port)))],
    )

    db = SessionLocal()
    try:
        telemetry = {
            "workloads": [
                {
                    "namespace": "payments",
                    "pod_name": "prod-checkout-7b9d8c6f5-abcde",
                    "image": "ghcr.io/acme/checkout-secure:v2.3.0",
                    "ready": "1/1",
                }
            ],
            "issues": [],
            "security_findings": [],
        }
        db.add(
            ClusterDB(
                id=cls_id,
                org_id=org_id,
                name="eks-payments",
                provider="AWS EKS",
                total_pods=1,
                raw_telemetry_json=json.dumps(telemetry),
            )
        )
        db.commit()

        result = detect_gitops_drift_service(
            db,
            user=user,
            cluster_id=cls_id,
            branch="main",
            repo_url="https://github.com/acme/gitops-fleet",
            manifest_path="overlays/prod",
            http_get_fn=_fake_http_get,
            validator_fn=lambda u, **kw: u,
        )
        assert result["git_manifest_source"] == "KUSTOMIZE_RENDERED"
        drift_types = {d["drift_type"] for d in result["drifts"]}
        assert "GIT_IMAGE_MISMATCH (main)" in drift_types
        assert "GIT_REPLICA_DRIFT (main)" in drift_types
        img_drift = next(d for d in result["drifts"] if d["drift_type"] == "GIT_IMAGE_MISMATCH (main)")
        assert img_drift["git_value"] == "ghcr.io/acme/checkout-secure:v2.4.1"
        assert img_drift["render_engine"] == "kustomize"
        rep_drift = next(d for d in result["drifts"] if d["drift_type"] == "GIT_REPLICA_DRIFT (main)")
        assert rep_drift["git_value"] == "3"
        assert rep_drift["live_value"] == "1"
    finally:
        db.query(ClusterDB).filter(ClusterDB.id == cls_id).delete()
        db.query(UserDB).filter(UserDB.org_id == org_id).delete()
        db.commit()
        db.close()


def test_helm_rendered_manifest_detects_image_drift(monkeypatch):
    org_id = f"org-helm-{uuid.uuid4().hex[:8]}"
    user, _ = _seed_user(org_id, role="admin")
    cls_id = f"cls-helm-{uuid.uuid4().hex[:8]}"

    chart_yaml = "apiVersion: v2\nname: billing-api\nappVersion: 3.1.0\n"
    values_yaml = """
replicaCount: 2
image:
  repository: ghcr.io/acme/billing-api
  tag: v3.1.2
"""
    tmpl_deploy = """
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ .Chart.name }}
  namespace: billing
spec:
  replicas: {{ .Values.replicaCount }}
  template:
    spec:
      containers:
        - name: billing
          image: {{ .Values.image.repository }}:{{ .Values.image.tag }}
"""

    def _fake_http_get(url: str, **kwargs):
        if url.endswith("/Chart.yaml"):
            return _FakeSyncResp(200, chart_yaml)
        if url.endswith("/values.yaml"):
            return _FakeSyncResp(200, values_yaml)
        if url.endswith("/templates/deployment.yaml"):
            return _FakeSyncResp(200, tmpl_deploy)
        return _FakeSyncResp(404, "")

    # Keep URL validation hermetic: made-up hosts "resolve" to a public IP.
    monkeypatch.setattr(
        "app.core.egress._resolve_and_validate_addrinfo",
        lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", int(port)))],
    )

    db = SessionLocal()
    try:
        telemetry = {
            "workloads": [
                {
                    "namespace": "billing",
                    "pod_name": "billing-api-55d6f7b8-xyz12",
                    "image": "ghcr.io/acme/billing-api:v3.0.0",
                    "ready": "2/2",
                }
            ],
            "issues": [],
            "security_findings": [],
        }
        db.add(
            ClusterDB(
                id=cls_id,
                org_id=org_id,
                name="aks-billing",
                provider="Azure AKS",
                total_pods=2,
                raw_telemetry_json=json.dumps(telemetry),
            )
        )
        db.commit()

        result = detect_gitops_drift_service(
            db,
            user=user,
            cluster_id=cls_id,
            branch="release",
            repo_url="https://github.com/acme/helm-charts",
            manifest_path="charts/billing",
            http_get_fn=_fake_http_get,
            validator_fn=lambda u, **kw: u,
        )
        assert result["git_manifest_source"] == "HELM_RENDERED"
        assert len(result["drifts"]) == 1
        assert result["drifts"][0]["git_value"] == "ghcr.io/acme/billing-api:v3.1.2"
        assert result["drifts"][0]["render_engine"] == "helm"
    finally:
        db.query(ClusterDB).filter(ClusterDB.id == cls_id).delete()
        db.query(UserDB).filter(UserDB.org_id == org_id).delete()
        db.commit()
        db.close()


def test_argocd_and_flux_live_controller_config_verify_and_status(monkeypatch):
    org_id = f"org-ctrl-{uuid.uuid4().hex[:8]}"
    _, tok_admin = _seed_user(org_id, role="admin")
    _, tok_viewer = _seed_user(org_id, role="viewer")

    class _FakeAsyncResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    class _FakeAsyncClient:
        async def get(self, url: str, headers=None):
            if url.endswith("/api/v1/applications"):
                assert headers.get("Authorization") == "Bearer argo-live-secret-token"
                return _FakeAsyncResp(
                    200,
                    {
                        "items": [
                            {
                                "metadata": {"name": "checkout-prod", "namespace": "argocd"},
                                "spec": {
                                    "project": "payments",
                                    "source": {"repoURL": "https://github.com/acme/fleet", "path": "overlays/prod", "targetRevision": "main"},
                                    "destination": {"namespace": "payments"},
                                },
                                "status": {
                                    "sync": {"status": "OutOfSync", "revision": "abc1234567"},
                                    "health": {"status": "Degraded"},
                                    "resources": [{"kind": "Deployment", "name": "checkout", "status": "OutOfSync"}],
                                },
                            }
                        ]
                    },
                )
            if "/kustomizations" in url:
                assert headers.get("Authorization") == "Bearer flux-live-secret-token"
                return _FakeAsyncResp(
                    200,
                    {
                        "items": [
                            {
                                "metadata": {"name": "infra-core", "namespace": "flux-system"},
                                "spec": {"suspend": False},
                                "status": {
                                    "lastAppliedRevision": "main@sha1:99887766",
                                    "conditions": [{"type": "Ready", "status": "True", "message": "Applied revision"}],
                                },
                            }
                        ]
                    },
                )
            if "/helmreleases" in url:
                return _FakeAsyncResp(200, {"items": []})
            return _FakeAsyncResp(404, {})

    @asynccontextmanager
    async def _fake_client(url: str, **kwargs):
        yield _FakeAsyncClient()

    monkeypatch.setattr(
        "app.services.gitops_controllers_service.validate_outbound_url",
        lambda u, **kw: u if "169.254.169.254" not in u else (_ for _ in ()).throw(ValueError("blocked metadata IP")),
    )
    monkeypatch.setattr("app.services.gitops_controllers_service.safe_async_http_client", _fake_client)

    db = SessionLocal()
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        with TestClient(app) as client:
            # Viewer cannot view or modify controller config
            assert client.get("/api/v1/gitops/controllers/config", headers={"Authorization": f"Bearer {tok_viewer}"}).status_code == 403

            # SSRF guard blocks metadata IP and RFC-1123 guard blocks flux_namespace path traversal
            bad = client.put(
                "/api/v1/gitops/controllers/config",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={"argocd_enabled": True, "argocd_url": "http://169.254.169.254"},
            )
            assert bad.status_code == 400
            bad_ns = client.put(
                "/api/v1/gitops/controllers/config",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={"flux_enabled": True, "flux_url": "https://flux-api.acme.example", "flux_namespace": "../../secrets"},
            )
            assert bad_ns.status_code == 400

            # Save encrypted config
            save = client.put(
                "/api/v1/gitops/controllers/config",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={
                    "argocd_enabled": True,
                    "argocd_url": "https://argocd.acme.example",
                    "argocd_token": "argo-live-secret-token",
                    "flux_enabled": True,
                    "flux_url": "https://flux-api.acme.example",
                    "flux_token": "flux-live-secret-token",
                    "flux_namespace": "flux-system",
                },
            )
            assert save.status_code == 200
            body = save.json()
            assert body["has_argocd_token"] is True
            assert "argo-live-secret-token" not in body["masked_argocd_token"]

            raw = db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id, OrgSettingDB.key == "gitops_controllers").first()
            assert raw is not None and "argo-live-secret-token" not in raw.value_json

            # Verify live connectivity
            ver = client.post(
                "/api/v1/gitops/controllers/verify",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={},
            )
            assert ver.status_code == 200
            assert ver.json()["success"] is True

            # Live controller status (readable by viewer)
            live = client.get("/api/v1/gitops/controllers/live", headers={"Authorization": f"Bearer {tok_viewer}"})
            assert live.status_code == 200
            ld = live.json()
            assert ld["argocd_live"]["connected"] is True
            assert ld["argocd_live"]["out_of_sync_count"] == 1
            assert ld["argocd_live"]["applications"][0]["name"] == "checkout-prod"
            assert ld["argocd_live"]["applications"][0]["out_of_sync_resources"] == ["Deployment/checkout"]
            assert ld["flux_live"]["connected"] is True
            assert ld["flux_live"]["resources"][0]["name"] == "infra-core"
            assert ld["flux_live"]["resources"][0]["ready"] is True
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id).delete()
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.query(UserDB).filter(UserDB.org_id == org_id).delete()
        db.commit()
        db.close()


@pytest.mark.parametrize("check_id", ["ZQ-IMAGE-TAG", "PSS-IMG-TAG"])
def test_an_image_without_a_fixed_version_is_drift_for_every_agent_version(check_id):
    """Agents from 1.8.0 report the finding as ZQ-IMAGE-TAG, older ones as PSS-IMG-TAG."""
    org_id = f"org-tag-{uuid.uuid4().hex[:8]}"
    user, _ = _seed_user(org_id, role="admin")
    finding = {
        "check_id": check_id,
        "pod_name": "web-6d4cf56db6-abcde",
        "namespace": "shop",
        "description": "Container 'web' uses mutable image 'nginx:latest'.",
    }
    db = SessionLocal()
    try:
        cluster = ClusterDB(
            id=f"cls-tag-{uuid.uuid4().hex[:8]}",
            org_id=org_id,
            name="eks-shop",
            provider="AWS EKS",
            total_pods=1,
            raw_telemetry_json=json.dumps({"workloads": [], "issues": [], "security_findings": [finding]}),
        )
        db.add(cluster)
        db.commit()
        drifts = detect_gitops_drift_service(db, user=user, cluster_id=cluster.id, branch="main")["drifts"]
        assert [(d["drift_type"], d["namespace"], d["deployment"]) for d in drifts] == [
            ("UNPINNED_IMAGE_DRIFT (main)", "shop", "web-6d4cf56db6-abcde")
        ]
    finally:
        db.close()
