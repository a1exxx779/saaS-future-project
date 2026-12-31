"""UI item 10: the Nodes, Pods and Namespaces pages sort and filter the whole fleet, not only the page that is shown.

What a cluster that stopped reporting last said may no longer be true: its nodes and pods are "offline", never ready.
"""

import pytest

from tests.test_v5_light_cluster_list import _get, _telemetry, client, org  # noqa: F401  (org is a fixture)


def _node(name, status="Ready", **more):
    return {"name": name, "status": status, "role": "worker", "kubelet_version": "v1.31.2", "cpu_capacity": "4", "memory_capacity": "16Gi", **more}


def _pod(name, status="Pending", restarts=0, **more):
    return {"pod_name": name, "namespace": "shop", "status": status, "restart_count": restarts, **more}


def _names(path):
    return [i.get("name") or i["pod_name"] for i in _get(path)["items"]]


@pytest.fixture
def fleet(org):  # noqa: F811
    """Two clusters that report and one that stopped."""
    org(_telemetry(
        nodes=0, issues=[_pod("web-10", restarts=3, node_name="node-2"), _pod("web-9", "OOMKilled", 12)],
    ) | {"nodes": [
        _node("node-10", kubelet_version="v1.9.0", cpu_capacity="3920m", memory_capacity="65842936Ki"),
        _node("node-2", "NotReady", cpu_capacity="16", memory_capacity="8Gi"),
    ]}, name="beta")
    org(_telemetry(issues=[_pod("api-1", "CrashLoopBackOff", 7)]) | {"nodes": [
        _node("edge", cpu_capacity="", memory_capacity="N/A", role="control-plane"),
    ]}, name="alpha")
    org(_telemetry(issues=[_pod("old-1", "CrashLoopBackOff", 40)]) | {"nodes": [_node("gone")]}, name="silent", age_seconds=600)


@pytest.mark.parametrize("query,names", [
    ("", ["node-10", "node-2", "edge", "gone"]),  # as before: the order of the cluster list
    ("sort=state", ["node-2", "gone", "node-10", "edge"]),  # the worst first
    ("sort=node", ["edge", "gone", "node-2", "node-10"]),  # 2 before 10
    ("sort=node&order=desc", ["node-10", "node-2", "gone", "edge"]),
    ("sort=cluster", ["edge", "node-10", "node-2", "gone"]),
    ("sort=version", ["node-10", "node-2", "edge", "gone"]),  # v1.9 before v1.31
    ("sort=cpu", ["node-10", "gone", "node-2", "edge"]),  # not reported: last
    ("sort=cpu&order=desc", ["node-2", "gone", "node-10", "edge"]),
    ("sort=memory&order=desc", ["node-10", "gone", "node-2", "edge"]),
    ("sort=role&limit=1", ["edge"]),
    ("sort=node&limit=2&offset=2", ["node-2", "node-10"]),
    ("state=not_ready", ["node-2"]),
    ("state=ready&sort=node", ["edge", "node-10"]),
    ("state=offline", ["gone"]),
    ("q=BETA&sort=node", ["node-2", "node-10"]),
    ("q=control-plane", ["edge"]),
    ("q=notready", ["node-2"]),
    ("q=nothing-like-it", []),
])
def test_nodes_are_sorted_filtered_and_searched(fleet, query, names):
    assert _names(f"/fleet/nodes?{query}") == names


@pytest.mark.parametrize("query,names", [
    ("sort=state", ["web-9", "api-1", "outbound-daemon", "old-1", "web-10"]),
    ("sort=restarts&order=desc", ["old-1", "web-9", "api-1", "web-10", "outbound-daemon"]),
    ("sort=pod", ["api-1", "old-1", "outbound-daemon", "web-9", "web-10"]),
    ("sort=node&limit=1", ["web-10"]),  # the only one placed on a node
    ("sort=node&order=desc&limit=1", ["web-10"]),
    ("sort=status&limit=2", ["api-1", "old-1"]),
    ("state=critical", ["web-9", "api-1"]),
    ("state=warning", ["web-10"]),
    ("state=offline", ["outbound-daemon", "old-1"]),
    ("state=critical&q=alpha", ["api-1"]),
    ("sort=pod&q=keeps%20crashing", []),
    ("sort=pod&q=keeps%20crashing&q_types=CrashLoopBackOff", ["api-1", "old-1"]),  # the page's words for it
    ("sort=pod&q=web&q_types=CrashLoopBackOff", ["api-1", "old-1", "web-9", "web-10"]),
    ("sort=pod&q_types=CrashLoopBackOff&limit=2", ["api-1", "old-1"]),  # nothing without a search
])
def test_failing_pods_are_sorted_and_filtered(fleet, query, names):
    assert _names(f"/fleet/failing-pods?{query}") == names


def test_the_counts_follow_the_search_but_not_the_chosen_state(fleet):
    nodes = _get("/fleet/nodes?state=not_ready")
    assert (nodes["total"], nodes["counts"]) == (1, {"not_ready": 1, "offline": 1, "ready": 2})
    assert _get("/fleet/nodes?q=beta&state=offline")["counts"] == {"not_ready": 1, "offline": 0, "ready": 1}
    assert _get("/fleet/failing-pods?limit=1")["counts"] == {"critical": 2, "offline": 2, "warning": 1}


def test_a_node_gives_its_size_as_numbers_or_none_when_it_was_not_reported(fleet):
    sizes = {n["name"]: (n["cpu_cores"], n["memory_mb"] and round(n["memory_mb"])) for n in _get("/fleet/nodes")["items"]}
    assert sizes == {"node-10": (3.92, 64300), "node-2": (16, 8192), "edge": (None, None), "gone": (4, 16384)}


def test_a_late_agent_is_not_a_failing_pod_and_its_pods_still_count(org):  # noqa: F811
    org(_telemetry(issues=[_pod("api-1", "CrashLoopBackOff")]), age_seconds=60)
    assert {p["pod_name"]: p["state"] for p in _get("/fleet/failing-pods")["items"]} == {"outbound-daemon": "offline", "api-1": "critical"}
    assert _get("/fleet/nodes")["counts"] == {"not_ready": 0, "offline": 0, "ready": 2}


@pytest.mark.parametrize("query,names", [
    ("", ["web-10", "web-9", "batch", "old"]),  # as before: the order of the cluster list
    ("sort=namespace&order=asc", ["batch", "old", "web-9", "web-10"]),  # 9 before 10
    ("sort=cluster&order=desc", ["old", "web-10", "web-9", "batch"]),
    ("sort=pods&order=desc", ["old", "web-9", "batch", "web-10"]),
    ("sort=cpu", ["web-10", "web-9", "batch", "old"]),  # the largest first unless asked otherwise; not measured: last
    ("sort=cpu&order=asc", ["web-9", "web-10", "batch", "old"]),
    ("sort=cpu_requested&order=asc", ["batch", "web-10", "web-9", "old"]),
    ("sort=memory&order=desc", ["web-9", "web-10", "batch", "old"]),
    ("sort=memory_requested&order=desc&limit=1", ["old"]),
    ("sort=namespace&limit=2&offset=2", ["web-9", "web-10"]),
    ("q=WEB&sort=namespace", ["web-9", "web-10"]),
    ("q=silent", ["old"]),
    ("q=nothing-like-it", []),
])
def test_namespaces_are_sorted_and_searched(org, query, names):  # noqa: F811
    def ns(name, pods, cpu, cpu_req, mem, mem_req):
        return {"namespace": name, "pod_count": pods, "cpu_usage_cores": cpu, "cpu_request_cores": cpu_req, "memory_usage_mb": mem, "memory_request_mb": mem_req}

    org(_telemetry(namespaces=[ns("web-10", 1, 2.5, 1, 100, 200), ns("web-9", 5, 0, 2, 900, 100)]), name="beta")
    org(_telemetry(namespaces=[ns("batch", 3, None, 0, None, 0)]), name="alpha")
    org(_telemetry(namespaces=[ns("old", 9, None, 4, None, 512)]), name="silent", age_seconds=600)
    assert [n["namespace"] for n in _get(f"/fleet/namespaces?{query}")["items"]] == names


@pytest.mark.parametrize("path", ["namespaces?sort=secret", "namespaces?order=up", "nodes?sort=secret", "nodes?state=broken", "nodes?order=up", "failing-pods?sort=log_tail", "failing-pods?state=ready"])
def test_only_known_sortings_and_states_are_taken(org, path):  # noqa: F811
    assert client.get(f"/api/v1/fleet/{path}").status_code == 422
