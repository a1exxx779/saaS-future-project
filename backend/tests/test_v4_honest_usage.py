"""Issue #75, item 26 part E: CPU and memory usage are measured or unknown, never estimated from requests; requests
are what pods request; the history, terminal and cost report only use measured usage."""

import json
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.agent import push_agent as agent_mod
from app.api.terminal_routes import execute_sre_command
from app.db.database import SessionLocal
from app.db.models import ClusterDB, TelemetrySnapshotDB
from app.k8s.collector import K8sClusterCollector
from app.main import app
from app.services.cost_radar import calculate_idle_cost_leaks
from app.services.usage import drop_estimated_usage, usage_percent
from tests.db_cleanup import purge_clusters

client = TestClient(app)

KUBECONFIG = """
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


@pytest.fixture
def cluster():
    reg = client.post("/api/v1/clusters", json={"name": f"parte-{uuid.uuid4().hex[:6]}", "is_mock": True})
    assert reg.status_code == 200, reg.text
    data = reg.json()
    with SessionLocal() as db:
        org = db.query(ClusterDB).filter(ClusterDB.id == data["cluster_id"]).first().org_id
    yield {"id": data["cluster_id"], "token": data["agent_token"], "org": org}
    with SessionLocal() as db:
        purge_clusters(db, data["cluster_id"])


# --- The kubeconfig collector -------------------------------------------------------------------------------------


def _pod(name, ns, cpu=None, memory=None):
    requests = {k: v for k, v in (("cpu", cpu), ("memory", memory)) if v}
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, namespace=ns),
        spec=SimpleNamespace(node_name="node-1", containers=[SimpleNamespace(resources=SimpleNamespace(requests=requests, limits={}))]),
        status=SimpleNamespace(container_statuses=[]),
    )


def _collect(tmp_path, pods, metrics):
    kc_file = tmp_path / "config"
    kc_file.write_text(KUBECONFIG)
    with patch("kubernetes.config.load_kube_config"), patch("kubernetes.client.CoreV1Api") as core_cls, patch(
        "kubernetes.client.AppsV1Api"
    ), patch("kubernetes.client.CustomObjectsApi") as custom_cls:
        core = MagicMock()
        core.list_node.return_value = SimpleNamespace(items=[])
        core.list_pod_for_all_namespaces.return_value = SimpleNamespace(items=pods)
        core_cls.return_value = core
        custom = MagicMock()
        if isinstance(metrics, Exception):
            custom.list_cluster_custom_object.side_effect = metrics
        else:
            custom.list_cluster_custom_object.return_value = metrics
        custom_cls.return_value = custom
        overview = K8sClusterCollector(kubeconfig_path=str(kc_file), is_mock=False).get_cluster_overview("c-parte", "Part E")
    return {ns.namespace: ns for ns in overview.namespaces}


PODS = [_pod("api-1", "shop", cpu="500m", memory="512Mi"), _pod("job-1", "shop")]


def test_the_collector_reports_measured_usage_and_true_requests(tmp_path):
    metrics = {
        "items": [
            {"metadata": {"namespace": "shop", "name": "api-1"}, "containers": [{"usage": {"cpu": "120000000n", "memory": "204800Ki"}}]},
            {"metadata": {"namespace": "shop", "name": "job-1"}, "containers": [{"usage": {"cpu": "30m", "memory": "100Mi"}}]},
        ]
    }
    shop = _collect(tmp_path, PODS, metrics)["shop"]
    assert (shop.cpu_request_cores, shop.memory_request_mb) == (0.5, 512.0)  # job-1 requests nothing: no invented 0.15/128
    assert shop.pods_without_requests == 1
    assert (shop.cpu_usage_cores, shop.memory_usage_mb) == (0.15, 300.0)


def test_without_metrics_server_the_collector_reports_usage_as_unknown(tmp_path):
    shop = _collect(tmp_path, PODS, RuntimeError("the server could not find the requested resource"))["shop"]
    assert (shop.cpu_usage_cores, shop.memory_usage_mb) == (None, None)
    assert (shop.cpu_request_cores, shop.memory_request_mb, shop.pods_without_requests) == (0.5, 512.0, 1)


# --- The agent ---------------------------------------------------------------------------------------------------


def _agent_telemetry(monkeypatch, pod_metrics):
    pods = {
        "items": [
            {
                "metadata": {"name": "api-1", "namespace": "shop"},
                "spec": {"containers": [{"name": "app", "image": "api:1", "resources": {"requests": {"cpu": "500m", "memory": "512Mi"}}}]},
                "status": {"phase": "Running", "containerStatuses": [{"name": "app", "ready": True, "restartCount": 0, "state": {"running": {}}}]},
            },
            {
                "metadata": {"name": "job-1", "namespace": "shop"},
                "spec": {"containers": [{"name": "app", "image": "job:1"}]},
                "status": {"phase": "Running", "containerStatuses": [{"name": "app", "ready": True, "restartCount": 0, "state": {"running": {}}}]},
            },
        ]
    }

    def _fake_kubectl(args):
        return pods if args == ["get", "pods", "-A"] else {"items": []}

    monkeypatch.setenv("ZELQORA_TRIVY_SCAN", "false")
    with patch.object(agent_mod, "run_kubectl_json", side_effect=_fake_kubectl), patch.object(
        agent_mod, "fetch_pod_metrics", return_value=pod_metrics
    ), patch.object(agent_mod, "collect_deployment_revisions", return_value=[]), patch.object(
        agent_mod, "collect_pvc_claims", return_value=[]
    ), patch.object(agent_mod, "collect_configmap_hashes", return_value=[]):
        return agent_mod.collect_cluster_telemetry("parte")


def test_the_agent_reports_measured_usage(monkeypatch):
    tel = _agent_telemetry(monkeypatch, {("shop", "api-1"): {"app": (0.12, 256.0)}, ("shop", "job-1"): {"app": (0.03, 100.0)}})
    shop = next(ns for ns in tel["namespaces"] if ns["namespace"] == "shop")
    assert (shop["cpu_request_cores"], shop["memory_request_mb"], shop["pods_without_requests"]) == (0.5, 512.0, 1)
    assert (shop["cpu_usage_cores"], shop["memory_usage_mb"]) == (0.15, 356.0)
    api = next(w for w in tel["workloads"] if w["pod_name"] == "api-1")
    job = next(w for w in tel["workloads"] if w["pod_name"] == "job-1")
    assert api["memory_pct"] == 50 and job["memory_pct"] is None  # job-1 requests no memory: no share to show


def test_without_metrics_server_the_agent_reports_usage_as_unknown(monkeypatch):
    tel = _agent_telemetry(monkeypatch, {})
    shop = next(ns for ns in tel["namespaces"] if ns["namespace"] == "shop")
    assert (shop["cpu_usage_cores"], shop["memory_usage_mb"]) == (None, None)
    assert (shop["cpu_request_cores"], shop["memory_request_mb"]) == (0.5, 512.0)
    assert all(w["memory_pct"] is None and not w["isWarning"] for w in tel["workloads"])
    assert tel["agent_version"] == "1.23.0"


# --- Pushes from older agents ------------------------------------------------------------------------------------

# What agent 1.4.0 sent without metrics-server: usage at 0.08/0.15 of the CPU request and half the memory request.
ESTIMATED = [
    {"namespace": "shop", "pod_count": 3, "cpu_request_cores": 0.75, "memory_request_mb": 640.0, "cpu_usage_cores": 0.4, "memory_usage_mb": 320.0},
    {"namespace": "batch", "pod_count": 1, "cpu_request_cores": 0.15, "memory_request_mb": 128.0, "cpu_usage_cores": 0.08, "memory_usage_mb": 64.0},
]
MEASURED = [{"namespace": "shop", "pod_count": 3, "cpu_request_cores": 0.75, "memory_request_mb": 640.0, "cpu_usage_cores": 0.21, "memory_usage_mb": 410.0}]


def test_an_old_agents_estimate_is_dropped():
    namespaces = json.loads(json.dumps(ESTIMATED))
    workloads = [{"pod_name": "api-1", "memory_pct": 50, "isWarning": False, "status": "Running"}]
    assert drop_estimated_usage("1.4.0", namespaces, workloads) is True
    assert all(ns["cpu_usage_cores"] is None and ns["memory_usage_mb"] is None for ns in namespaces)
    assert workloads[0]["memory_pct"] is None
    assert namespaces[0]["cpu_request_cores"] == 0.75  # requests stay


def test_an_old_agents_measured_usage_is_kept():
    namespaces = json.loads(json.dumps(MEASURED))
    assert drop_estimated_usage("1.4.0", namespaces, []) is False
    assert namespaces[0]["cpu_usage_cores"] == 0.21


def test_a_current_agents_usage_is_never_second_guessed():
    namespaces = json.loads(json.dumps(ESTIMATED))
    assert drop_estimated_usage("1.5.0", namespaces, []) is False
    assert namespaces[0]["cpu_usage_cores"] == 0.4


def test_usage_percent_counts_only_measured_namespaces():
    assert usage_percent(MEASURED) == (28.0, 64.1)
    unmeasured = [{"namespace": "x", "cpu_request_cores": 4.0, "memory_request_mb": 1000.0, "cpu_usage_cores": None, "memory_usage_mb": None}]
    assert usage_percent(unmeasured) == (None, None)
    assert usage_percent(MEASURED + unmeasured) == (28.0, 64.1)


def _push(cluster, namespaces, agent_version):
    payload = {
        "cluster_id": cluster["id"],
        "cluster_name": "parte",
        "agent_version": agent_version,
        "problematic_pods_count": 0,
        "issues": [],
        "namespaces": namespaces,
        "workloads": [{"namespace": "shop", "pod_name": "api-1", "memory_pct": 50, "isWarning": False}],
    }
    res = client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": cluster["token"]})
    assert res.status_code == 200, res.text


def test_a_push_with_an_old_agents_estimate_stores_and_charts_no_usage(cluster):
    _push(cluster, ESTIMATED, "1.4.0")
    with SessionLocal() as db:
        stored = json.loads(db.query(ClusterDB).filter(ClusterDB.id == cluster["id"]).first().raw_telemetry_json)
        snap = db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == cluster["id"]).one()
        assert (snap.cpu_used, snap.mem_used) == (None, None)
    assert all(ns["cpu_usage_cores"] is None for ns in stored["namespaces"])
    assert stored["workloads"][0]["memory_pct"] is None
    trends = client.get(f"/api/v1/clusters/{cluster['id']}/trends").json()
    assert trends["source"] == "telemetry_snapshots"
    assert (trends["points"][0]["cpu_usage_pct"], trends["points"][0]["memory_usage_pct"]) == (None, None)
    assert "cpu_cores" not in trends["points"][0]  # derived from nothing: removed


def test_a_push_with_measured_usage_is_charted(cluster):
    _push(cluster, MEASURED, "1.5.0")
    trends = client.get(f"/api/v1/clusters/{cluster['id']}/trends").json()
    assert (trends["points"][0]["cpu_usage_pct"], trends["points"][0]["memory_usage_pct"]) == (28.0, 64.1)


def test_a_cluster_without_history_gets_none(cluster):
    trends = client.get(f"/api/v1/clusters/{cluster['id']}/trends").json()
    assert (trends["source"], trends["points"]) == ("none", [])


# --- The cost report ---------------------------------------------------------------------------------------------


def _cluster_with(namespaces):
    return SimpleNamespace(name="c1", provider="Generic", raw_telemetry_json=json.dumps({"namespaces": namespaces}))


def test_the_cost_report_gives_no_advice_without_measured_usage():
    report = calculate_idle_cost_leaks([_cluster_with([{**ESTIMATED[0], "cpu_request_cores": 8.0, "memory_request_mb": 8192.0, "cpu_usage_cores": None, "memory_usage_mb": None}])])
    assert report["leaks"] == []
    assert report["unmeasured_namespaces"] == [{"cluster_name": "c1", "namespace": "shop"}]


def test_the_cost_reports_command_shows_each_pods_use():
    ns = {"namespace": "shop", "cpu_request_cores": 8.0, "cpu_usage_cores": 1.0, "memory_request_mb": 8192.0, "memory_usage_mb": 1024.0}
    report = calculate_idle_cost_leaks([_cluster_with([ns])])
    commands = sorted(leak["kubectl_cleanup_cmd"] for leak in report["leaks"])
    assert commands == ["kubectl top pods -n shop --sort-by=cpu", "kubectl top pods -n shop --sort-by=memory"]
    assert all("set resources" not in leak["kubectl_cleanup_cmd"] for leak in report["leaks"])
    assert report["unmeasured_namespaces"] == []


def test_the_fleet_report_says_how_many_namespaces_it_could_not_count(cluster):
    _push(cluster, ESTIMATED, "1.4.0")
    summary = client.get("/api/v1/reports/fleet-summary").json()["executive_summary"]
    assert summary["idle_cost_unmeasured_namespaces"] >= 2
    markdown = client.get("/api/v1/reports/fleet-summary?format=markdown")
    assert markdown.status_code == 200
    assert "without measured usage" in markdown.text


# --- The terminal ------------------------------------------------------------------------------------------------


def test_the_terminal_diagnosis_says_usage_was_not_measured(cluster):
    _push(cluster, ESTIMATED, "1.4.0")
    with SessionLocal() as db:
        out, _, code = execute_sre_command(f"diagnose-cluster {cluster['id']}", db, org_id=cluster["org"])
    assert code == 0
    test2 = next(line for line in out.splitlines() if line.startswith("[2/5]"))
    assert "[N/A]" in test2 and "usage not measured" in test2


def test_the_terminal_top_shows_unknown_rather_than_invented_figures(cluster):
    with SessionLocal() as db:
        row = db.query(ClusterDB).filter(ClusterDB.id == cluster["id"]).first()
        row.raw_telemetry_json = json.dumps({"nodes": [{"name": "node-a"}]})
        db.commit()
        out, _, _ = execute_sre_command("kubectl top nodes", db, cluster_id=cluster["id"], org_id=cluster["org"])
    assert "node-a" in out and "<unknown>" in out
    assert "worker-01" not in out and "28%" not in out
