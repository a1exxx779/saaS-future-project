"""Tests verifying single-source-of-truth agent packaging, Helm RBAC profiles, and dead-stub cleanup."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_agent_single_source_of_truth():
    canonical = (ROOT / "agent" / "main.py").read_text(encoding="utf-8")
    backend_copy = (ROOT / "backend" / "app" / "agent" / "push_agent.py").read_text(encoding="utf-8")
    assert canonical == backend_copy, "agent/main.py and backend/app/agent/push_agent.py have drifted!"


def test_dead_agent_and_ingest_stubs_removed():
    assert not (ROOT / "backend" / "agent.py").exists()
    assert not (ROOT / "backend" / "app" / "api" / "ingest.py").exists()


def test_agent_supports_helm_canonical_env_vars():
    canonical = (ROOT / "agent" / "main.py").read_text(encoding="utf-8")
    for env_name in ("SAAS_URL", "CLUSTER_TOKEN", "CLUSTER_NAME", "CLUSTER_ID", "POLL_INTERVAL"):
        assert env_name in canonical


def test_helm_rbac_supports_readonly_and_remediation_profiles():
    rbac_yaml = (ROOT / "charts" / "k8s-pulse-agent" / "templates" / "rbac.yaml").read_text(encoding="utf-8")
    values_yaml = (ROOT / "charts" / "k8s-pulse-agent" / "values.yaml").read_text(encoding="utf-8")
    assert "profile: \"readonly\"" in values_yaml
    assert "remediation" in rbac_yaml
    assert "{{ .Release.Namespace }}" in rbac_yaml


def test_helm_cluster_token_uses_secret_key_ref():
    deploy_yaml = (ROOT / "charts" / "k8s-pulse-agent" / "templates" / "deployment.yaml").read_text(encoding="utf-8")
    secret_yaml = (ROOT / "charts" / "k8s-pulse-agent" / "templates" / "secret.yaml").read_text(encoding="utf-8")
    assert "secretKeyRef:" in deploy_yaml
    assert "value: {{ .Values.clusterToken" not in deploy_yaml
    assert "kind: Secret" in secret_yaml
    assert "k8s-pulse-agent-secret" in secret_yaml
