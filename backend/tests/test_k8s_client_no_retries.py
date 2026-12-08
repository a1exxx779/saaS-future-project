"""Kubernetes API clients must not inherit urllib3's default 3 retries.

With the default, a pre-flight probe against an unreachable API server blocked for 4 x its 4 s timeout (16 s) before
the user saw an error, and every direct-mode collector call multiplied its timeout the same way.
"""

import pytest

from app.k8s import collector

KUBECONFIG = """apiVersion: v1
clusters:
- cluster:
    server: https://192.0.2.1:6443
    insecure-skip-tls-verify: true
  name: c
contexts:
- context:
    cluster: c
    user: admin
  name: ctx
current-context: ctx
kind: Config
preferences: {}
users:
- name: admin
  user:
    token: fake-token
"""


class _Captured(Exception):
    pass


@pytest.fixture
def captured_configs(monkeypatch):
    from kubernetes import client

    seen = []

    def fake_api_client(configuration=None, *args, **kwargs):
        seen.append(configuration)
        raise _Captured("client construction captured")

    monkeypatch.setattr(client, "ApiClient", fake_api_client)
    return seen


def test_probe_client_disables_retries(captured_configs):
    result = collector.validate_kubeconfig_connection(KUBECONFIG)
    assert result["ok"] is False
    assert len(captured_configs) == 1
    assert captured_configs[0].retries == 0


def test_collector_client_disables_retries(captured_configs):
    c = collector.K8sClusterCollector(kubeconfig_str=KUBECONFIG, is_mock=False)
    assert len(captured_configs) == 1
    assert captured_configs[0].retries == 0
    assert c.connection_error  # the captured failure is surfaced, not raised
