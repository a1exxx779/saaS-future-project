"""Step 18 tests: explicit Unreachable direct-mode behavior and >=80% coverage on collector, poller, and notifier."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import ConnectTimeoutError, MaxRetryError, NewConnectionError, SSLError

from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB
from app.k8s.collector import K8sClusterCollector, validate_kubeconfig_connection
from app.services.ai_gateway import _AI_CONFIG
from app.services.alerting import Alert, _cooldown, _in_cooldown
from app.services.notifier import (
    detect_webhook_type,
    dispatch_webhook_notification,
    send_discord_alert,
    send_msteams_alert,
    send_slack_alert,
)
from app.services.poller import ClusterPollerService
from tests.db_cleanup import purge_clusters

VALID_KUBECONFIG_YAML = """
apiVersion: v1
clusters:
- cluster:
    server: https://10.0.0.1:6443
  name: prod
contexts:
- context:
    cluster: prod
    user: admin
  name: prod-ctx
current-context: prod-ctx
users:
- name: admin
  user:
    token: fake
"""


def test_collector_direct_mode_never_falls_back_to_mock():
    # Empty kubeconfig with is_mock=False must return Unreachable, NOT mock nodes
    c1 = K8sClusterCollector(kubeconfig_str="", is_mock=False)
    assert c1.is_mock is False
    ov1 = c1.get_cluster_overview("c-direct-1", "Direct Cluster")
    assert ov1.overall_status == "Unreachable"
    assert ov1.total_nodes == 0
    assert len(ov1.issues) == 1
    assert ov1.issues[0].status == "Unreachable"

    # Invalid kubeconfig that fails client init must return Unreachable with error
    with patch("kubernetes.config.load_kube_config", side_effect=RuntimeError("Invalid kubeconfig cert")):
        c2 = K8sClusterCollector(kubeconfig_str=VALID_KUBECONFIG_YAML, is_mock=False)
        assert c2.is_mock is False
        ov2 = c2.get_cluster_overview("c-direct-2", "Broken Direct")
        assert ov2.overall_status == "Unreachable"
        assert "Invalid kubeconfig cert" in ov2.issues[0].message

    # Agent-push placeholder returns clean awaiting-heartbeat overview
    c3 = K8sClusterCollector(kubeconfig_str="agent-push", is_mock=False)
    ov3 = c3.get_cluster_overview("c-agent", "Agent Cluster")
    assert ov3.overall_status == "Healthy"
    assert ov3.total_nodes == 0


def test_validate_kubeconfig_connection_all_branches():
    assert validate_kubeconfig_connection("")["code"] == "EMPTY_KUBECONFIG"
    assert validate_kubeconfig_connection("just-a-string")["code"] == "INVALID_YAML"
    assert validate_kubeconfig_connection("foo: bar")["code"] == "INVALID_SCHEMA"
    assert validate_kubeconfig_connection(":::invalid:\n\t[")["code"] == "YAML_PARSE_ERROR"

    with patch("kubernetes.config.load_kube_config"), patch("kubernetes.client.VersionApi") as mock_v:
        mock_v.return_value.get_code.return_value = SimpleNamespace(git_version="v1.30.1")
        ok_res = validate_kubeconfig_connection(VALID_KUBECONFIG_YAML)
        assert ok_res["ok"] is True
        assert ok_res["code"] == "CONNECTED"

    # The errors the Kubernetes client really raises: an HTTP status from the API server, or urllib3's own.
    for error, expected_code in [
        (ApiException(status=401, reason="Unauthorized"), "UNAUTHORIZED"),
        (ApiException(status=403, reason="Forbidden"), "FORBIDDEN"),
        (ApiException(status=500, reason="Internal Server Error"), "UNREACHABLE"),
        (_max_retry(SSLError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")), "SSL_ERROR"),
        (_max_retry(NewConnectionError(None, "Connection refused")), "UNREACHABLE"),
        (RuntimeError("Invalid kube-config file"), "UNREACHABLE"),
    ]:
        with patch("kubernetes.config.load_kube_config"), patch("kubernetes.client.VersionApi") as mock_v:
            mock_v.return_value.get_code.side_effect = error
            res = validate_kubeconfig_connection(VALID_KUBECONFIG_YAML)
            assert res["ok"] is False
            assert res["code"] == expected_code, (error, res)


def _max_retry(reason):
    return MaxRetryError(None, "/version", reason=reason)


def test_a_timeout_is_unreachable_whatever_digits_its_text_contains():
    """A connection error's text includes an object's memory address; "401"/"403" in it is not an HTTP status."""
    for address in ("0x7f3a2c403e50", "0x000001C0401B1BE0", "0x7f00deadbeef"):
        timeout = ConnectTimeoutError(
            f"<urllib3.connection.HTTPSConnection object at {address}>",
            "Connection to 192.0.2.1 timed out. (connect timeout=4)",
        )
        with patch("kubernetes.config.load_kube_config"), patch("kubernetes.client.VersionApi") as mock_v:
            mock_v.return_value.get_code.side_effect = _max_retry(timeout)
            res = validate_kubeconfig_connection(VALID_KUBECONFIG_YAML)
        assert address in res["error"]  # the text is still shown, as before
        assert res["code"] == "UNREACHABLE", res


def test_collector_live_overview_and_runtime_error(tmp_path):
    kc_file = tmp_path / "config"
    kc_file.write_text(VALID_KUBECONFIG_YAML)

    fake_node = SimpleNamespace(
        metadata=SimpleNamespace(
            name="node-1",
            labels={"node-role.kubernetes.io/control-plane": ""},
            creation_timestamp=datetime.now(timezone.utc),
        ),
        status=SimpleNamespace(
            conditions=[SimpleNamespace(type="Ready", status="True")],
            node_info=SimpleNamespace(kubelet_version="v1.30.0", container_runtime_version="containerd://1.7"),
            capacity={"cpu": "4", "memory": "16Gi"},
        ),
    )

    fake_pod_crash = SimpleNamespace(
        metadata=SimpleNamespace(name="api-1", namespace="prod"),
        spec=SimpleNamespace(
            node_name="node-1",
            containers=[
                SimpleNamespace(
                    resources=SimpleNamespace(requests={"cpu": "250m", "memory": "256Mi"}, limits={"cpu": "500m", "memory": "512Mi"})
                )
            ],
        ),
        status=SimpleNamespace(
            container_statuses=[
                SimpleNamespace(
                    name="main",
                    restart_count=7,
                    state=SimpleNamespace(
                        waiting=SimpleNamespace(reason="CrashLoopBackOff", message="Back-off"),
                        terminated=SimpleNamespace(exit_code=137, reason="OOMKilled", message="OOM"),
                    ),
                )
            ]
        ),
    )

    fake_pod_restarts = SimpleNamespace(
        metadata=SimpleNamespace(name="worker-1", namespace="prod"),
        spec=SimpleNamespace(node_name="node-1", containers=[]),
        status=SimpleNamespace(
            container_statuses=[
                SimpleNamespace(
                    name="worker",
                    restart_count=6,
                    state=SimpleNamespace(waiting=None, terminated=None),
                )
            ]
        ),
    )

    with patch("kubernetes.config.load_kube_config"), patch("kubernetes.client.CoreV1Api") as mock_core_cls:
        mock_core = MagicMock()
        mock_core.list_node.return_value = SimpleNamespace(items=[fake_node])
        mock_core.list_pod_for_all_namespaces.return_value = SimpleNamespace(items=[fake_pod_crash, fake_pod_restarts])
        mock_core.read_namespaced_pod_log.side_effect = [RuntimeError("no prev"), "live log line"]
        mock_core_cls.return_value = mock_core

        col = K8sClusterCollector(kubeconfig_path=str(kc_file), is_mock=False)
        ov = col.get_cluster_overview("c-live", "Live K8s")
        assert ov.total_nodes == 1
        assert ov.ready_nodes == 1
        assert ov.total_pods == 2
        assert len(ov.issues) == 2
        assert ov.overall_status in ("Warning", "Critical")

        # Simulate API drop during collection -> explicit Unreachable
        mock_core.list_node.side_effect = RuntimeError("TCP reset")
        ov_err = col.get_cluster_overview("c-live", "Live K8s")
        assert ov_err.overall_status == "Unreachable"
        assert "TCP reset" in ov_err.issues[0].message


def test_notifier_all_channels_and_cooldown():
    _cooldown.clear()
    assert detect_webhook_type("") == "slack"
    assert detect_webhook_type("https://outlook.office.com/webhook/abc") == "teams"
    assert detect_webhook_type("https://discord.com/api/webhooks/123") == "discord"
    assert detect_webhook_type("https://hooks.slack.com/services/T0/B0/X") == "slack"

    alert = Alert(org_id="org-default", cluster_id="c1", cluster_name="c1", event="incident", severity="CRITICAL", issue_type="OOMKilled", summary="s", pod_name="pod-a")
    assert _in_cooldown(alert) is False
    assert _in_cooldown(alert) is True
    _cooldown.clear()

    async def _run():
        assert await dispatch_webhook_notification("", "c1", "OOM", "CRITICAL", "sum") is False
        assert await send_slack_alert("", "c1", "OOM", "CRITICAL", "sum", []) is False
        assert await send_msteams_alert("", "c1", "OOM", "CRITICAL", "sum") is False
        assert await send_discord_alert("", "c1", "OOM", "CRITICAL", "sum") is False

        mock_resp = MagicMock(status_code=200)
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=mock_resp)):
            for persona in ["devops_witty", "executive", "standard"]:
                ok = await dispatch_webhook_notification(
                    "https://hooks.slack.com/services/1",
                    "c1",
                    "OOMKilled",
                    "CRITICAL",
                    "Pod crashed",
                    details=["d1"],
                    persona=persona,
                    pod_name="api-1",
                    is_test=True,
                )
                assert ok is True

            ok_teams = await dispatch_webhook_notification(
                "https://outlook.office.com/webhook/1",
                "c1",
                "OOMKilled",
                "WARNING",
                "Teams summary",
                pod_name="api-1",
                namespace="prod",
                is_test=True,
            )
            assert ok_teams is True

            ok_discord = await dispatch_webhook_notification(
                "https://discord.com/api/webhooks/1",
                "c1",
                "OOMKilled",
                "INFO",
                "Discord summary",
                is_test=True,
            )
            assert ok_discord is True

        # Network error paths
        with patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=RuntimeError("net down"))):
            assert await send_slack_alert("https://hooks.slack.com/1", "c", "E", "CRITICAL", "s", [], is_test=True) is False
            assert await send_msteams_alert("https://office.com/1", "c", "E", "CRITICAL", "s", is_test=True) is False
            assert await send_discord_alert("https://discord.com/1", "c", "E", "CRITICAL", "s", is_test=True) is False

    asyncio.run(_run())


def test_poller_service_lifecycle_and_evaluation():
    db = SessionLocal()
    cid_stale = "c-poller-stale"
    cid_active = "c-poller-active"
    orig_enabled = _AI_CONFIG.get("enabled")
    orig_auto = _AI_CONFIG.get("auto_heal")
    _AI_CONFIG["enabled"] = True
    _AI_CONFIG["auto_heal"] = True

    try:
        purge_clusters(db, cid_stale, cid_active)

        stale_ts = (datetime.now(timezone.utc) - timedelta(seconds=240)).strftime("%Y-%m-%d %H:%M:%S UTC")
        db.add(
            ClusterDB(
                id=cid_stale,
                owner_id="usr-test-runner",
                org_id="org-default",
                name="Stale Agent Cluster",
                connection_mode="agent-push",
                is_mock=False,
                overall_status="Healthy",
                last_telemetry_pushed_at=stale_ts,
            )
        )

        raw_telemetry = {
            "nodes": [
                {
                    "name": "n1",
                    "status": "Ready",
                    "role": "worker",
                    "kubelet_version": "v1.30",
                    "cpu_capacity": "4",
                    "memory_capacity": "8Gi",
                    "container_runtime": "containerd",
                }
            ],
            "issues": [{"pod_name": "crash-pod", "namespace": "default", "status": "CrashLoopBackOff", "restart_count": 3, "message": "Crashing"}],
            "namespaces": [{"namespace": "default", "pod_count": 2, "cpu_request_cores": 0.5, "memory_request_mb": 256.0}],
        }
        db.add(
            ClusterDB(
                id=cid_active,
                owner_id="usr-test-runner",
                org_id="org-default",
                name="Active Poll Cluster",
                connection_mode="direct",
                is_mock=True,
                overall_status="Warning",
                raw_telemetry_json=json.dumps(raw_telemetry),
            )
        )
        db.commit()

        poller = ClusterPollerService(poll_interval_seconds=30)
        poller.scheduler = MagicMock()
        poller.start()
        assert poller.is_running is True
        poller.stop()
        assert poller.is_running is False

        scheduled = []
        with patch("app.services.poller.schedule_alerts", side_effect=lambda alerts: scheduled.extend(alerts)):
            asyncio.run(poller.poll_all_clusters())
            # The stale agent turned Offline (one agent_offline alert); the direct cluster opened an incident.
            mine = {(a.cluster_id, a.event, a.severity) for a in scheduled if a.cluster_id in (cid_stale, cid_active)}
            assert mine == {(cid_stale, "agent_offline", "CRITICAL"), (cid_active, "incident", "CRITICAL")}
            assert all(a.org_id == "org-default" for a in scheduled if a.cluster_id in (cid_stale, cid_active))

            # Now clear issues on cid_active to test incident resolution in poller
            c_act = db.query(ClusterDB).filter(ClusterDB.id == cid_active).first()
            raw_telemetry["issues"] = []
            c_act.raw_telemetry_json = json.dumps(raw_telemetry)
            db.commit()
            asyncio.run(poller.poll_all_clusters())

        db.expire_all()
        c_st = db.query(ClusterDB).filter(ClusterDB.id == cid_stale).first()
        assert c_st.overall_status == "Offline"
        resolved_inc = db.query(IncidentDB).filter(IncidentDB.cluster_id == cid_active, IncidentDB.pod_name == "crash-pod").first()
        assert resolved_inc is not None
        assert resolved_inc.status == "RESOLVED"
    finally:
        _AI_CONFIG["enabled"] = orig_enabled
        _AI_CONFIG["auto_heal"] = orig_auto
        purge_clusters(db, cid_stale, cid_active)
        db.close()
