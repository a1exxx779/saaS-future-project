from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_validate_mock_cluster():
    """Validating a mock/demo cluster should always return ok: True."""
    payload = {
        "name": "Demo Mock Cluster",
        "provider": "Azure AKS",
        "is_mock": True,
    }
    response = client.post("/api/v1/clusters/validate", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["code"] == "MOCK_VALID"


def test_validate_empty_kubeconfig_live():
    """Validating a live cluster with empty kubeconfig should return ok: False."""
    payload = {
        "name": "Live Cluster No Kubeconfig",
        "provider": "Azure AKS",
        "kubeconfig_content": "",
        "is_mock": False,
    }
    response = client.post("/api/v1/clusters/validate", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is False
    assert data["code"] == "EMPTY_KUBECONFIG"


def test_validate_invalid_yaml_kubeconfig():
    """Validating non-YAML or incomplete kubeconfig should return ok: False with INVALID_YAML/INVALID_SCHEMA."""
    payload = {
        "name": "Invalid YAML Cluster",
        "provider": "AWS EKS",
        "kubeconfig_content": "this is just some random plain text",
        "is_mock": False,
    }
    response = client.post("/api/v1/clusters/validate", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is False
    assert data["code"] in ["INVALID_YAML", "INVALID_SCHEMA"]


def test_validate_unreachable_api_server():
    """Validating unreachable IP (e.g. 192.0.2.1 unreachable test IP) should fail pre-flight probe."""
    fake_kubeconfig = """apiVersion: v1
clusters:
- cluster:
    server: https://192.0.2.1:6443
    insecure-skip-tls-verify: true
  name: unreachable-cluster
contexts:
- context:
    cluster: unreachable-cluster
    user: admin
  name: unreachable-ctx
current-context: unreachable-ctx
kind: Config
preferences: {}
users:
- name: admin
  user:
    token: fake-token
"""
    payload = {
        "name": "Unreachable Cluster",
        "provider": "Google GKE",
        "kubeconfig_content": fake_kubeconfig,
        "is_mock": False,
    }
    response = client.post("/api/v1/clusters/validate", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is False
    assert data["code"] in ["UNREACHABLE", "SSL_ERROR"]


def test_register_cluster_empty_kubeconfig_rejected():
    """POST /clusters with is_mock=False and empty kubeconfig should be rejected with 400."""
    payload = {
        "name": "Rejected Empty Live Cluster",
        "provider": "Bare-Metal / On-Prem",
        "kubeconfig_content": "",
        "is_mock": False,
    }
    response = client.post("/api/v1/clusters", json=payload)
    assert response.status_code == 400
    assert "Kubeconfig content is required" in response.json()["detail"]


def test_register_cluster_unreachable_probe_rejected():
    """POST /clusters with is_mock=False and unreachable server should be rejected with 422."""
    fake_kubeconfig = """apiVersion: v1
clusters:
- cluster:
    server: https://192.0.2.1:6443
    insecure-skip-tls-verify: true
  name: unreachable-cluster
contexts:
- context:
    cluster: unreachable-cluster
    user: admin
  name: unreachable-ctx
current-context: unreachable-ctx
kind: Config
preferences: {}
users:
- name: admin
  user:
    token: fake-token
"""
    payload = {
        "name": "Rejected Unreachable Cluster",
        "provider": "Bare-Metal / On-Prem",
        "kubeconfig_content": fake_kubeconfig,
        "is_mock": False,
    }
    response = client.post("/api/v1/clusters", json=payload)
    assert response.status_code == 422
    assert "Pre-flight probe failed" in response.json()["detail"]


def test_register_explicit_mock_cluster_succeeds():
    """POST /clusters with is_mock=True should succeed immediately."""
    payload = {
        "name": "Valid Explicit Demo Cluster",
        "provider": "Google GKE",
        "kubeconfig_content": "",
        "is_mock": True,
    }
    response = client.post("/api/v1/clusters", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Valid Explicit Demo Cluster"
    assert data["overall_status"] == "Healthy"
