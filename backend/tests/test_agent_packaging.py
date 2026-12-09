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
    rbac_yaml = (ROOT / "charts" / "zelqora-agent" / "templates" / "rbac.yaml").read_text(encoding="utf-8")
    values_yaml = (ROOT / "charts" / "zelqora-agent" / "values.yaml").read_text(encoding="utf-8")
    assert "profile: \"readonly\"" in values_yaml
    assert "remediation" in rbac_yaml
    assert "{{ .Release.Namespace }}" in rbac_yaml


def test_helm_namespaced_remediation_profile_grants_writes_per_namespace_only():
    templates = ROOT / "charts" / "zelqora-agent" / "templates"
    rbac_yaml = (templates / "rbac.yaml").read_text(encoding="utf-8")
    helpers = (templates / "_helpers.tpl").read_text(encoding="utf-8")
    values_yaml = (ROOT / "charts" / "zelqora-agent" / "values.yaml").read_text(encoding="utf-8")
    assert "remediationNamespaces: []" in values_yaml
    # Profiles are validated, and the namespaced profile needs valid namespace names
    assert '(list "readonly" "remediation" "remediation-namespaced")' in helpers
    assert "needs at least one namespace in rbac.remediationNamespaces" in helpers
    assert "is not a valid namespace name" in helpers
    # Writes are a Role + RoleBinding in each listed namespace; the ClusterRole only gets them for "remediation"
    namespaced = rbac_yaml.split('range (include "zelqora-agent.remediationNamespaces"', 1)[1]
    assert "kind: Role\n" in namespaced.replace("\r\n", "\n")
    assert "kind: RoleBinding" in namespaced
    assert "namespace: {{ . }}" in namespaced
    assert 'include "zelqora-agent.remediationRules"' in namespaced
    # A binding's roleRef is immutable: the ClusterRole keeps one name across profiles so `helm upgrade` can switch them
    cluster_role = rbac_yaml.split("kind: ClusterRole", 1)[1].split("---", 1)[0]
    assert "name: zelqora-agent\r\n" in cluster_role or "name: zelqora-agent\n" in cluster_role
    assert "zelqora-agent.profile" not in rbac_yaml.split("kind: ClusterRoleBinding", 1)[1].split("---", 1)[0]
    # The agent is told its profile so the server can refuse fixes it is not allowed to apply
    deploy_yaml = (templates / "deployment.yaml").read_text(encoding="utf-8")
    assert "name: RBAC_PROFILE" in deploy_yaml
    assert "name: REMEDIATION_NAMESPACES" in deploy_yaml


def test_helm_cluster_token_uses_secret_key_ref():
    deploy_yaml = (ROOT / "charts" / "zelqora-agent" / "templates" / "deployment.yaml").read_text(encoding="utf-8")
    secret_yaml = (ROOT / "charts" / "zelqora-agent" / "templates" / "secret.yaml").read_text(encoding="utf-8")
    assert "secretKeyRef:" in deploy_yaml
    assert "value: {{ .Values.clusterToken" not in deploy_yaml
    assert "kind: Secret" in secret_yaml
    assert "zelqora-agent.tokenSecretName" in secret_yaml


def test_agent_chart_is_named_and_versioned_as_the_release():
    """v4 item 8: the chart is published as zelqora-agent with version == appVersion == the ZELQORA release."""
    import json

    import yaml

    chart_path = ROOT / "charts" / "zelqora-agent" / "Chart.yaml"
    chart = yaml.safe_load(chart_path.read_text(encoding="utf-8"))
    assert chart["name"] == "zelqora-agent"
    assert str(chart["version"]) == str(chart["appVersion"])
    # release-please bumps both lines; a line without the marker would fall behind the release.
    marked = [ln for ln in chart_path.read_text(encoding="utf-8").splitlines() if "x-release-please-version" in ln]
    assert any(ln.startswith("version:") for ln in marked) and any(ln.startswith("appVersion:") for ln in marked)
    manifest = json.loads((ROOT / ".github" / "release-please-manifest.json").read_text(encoding="utf-8"))
    assert str(chart["appVersion"]) == manifest["."]
    config = json.loads((ROOT / ".github" / "release-please-config.json").read_text(encoding="utf-8"))
    paths = [f["path"] for f in config["packages"]["."]["extra-files"]]
    assert "charts/zelqora-agent/Chart.yaml" in paths
    assert not (ROOT / "charts" / "k8s-pulse-agent").exists()
