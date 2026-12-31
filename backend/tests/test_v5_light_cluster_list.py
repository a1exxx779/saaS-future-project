"""Audit v5 item 4: GET /clusters returns a summary per cluster, and a cluster's pods load when it is opened.

- 500 clusters of 200 pods answer in under 1 MB (it was 26.5 MB, most of it healthy pods only the cluster window shows).
- The live events carry the same summary, never the new cluster's agent token.
- /fleet/failing-pods, /fleet/nodes and /fleet/namespaces give the fleet pages one page at a time, for the
  signed-in organization only.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app.api.telemetry_routes as tr
from app.core.cache import response_cache
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.main import app
from app.services.cluster_overview import live_cluster_data, overview_from_telemetry
from tests.db_cleanup import ensure_orgs, purge_clusters
from tests.test_v4_clusters_pagination import _new_org, _sign_in_as

client = TestClient(app)
HEAVY = {"nodes", "issues", "namespaces", "workloads", "deployments", "configmaps", "security_findings", "pvcs"}
NOT_FIXABLE = {"pod_name": "web-6d9f7c8b5-aaaaa", "namespace": "shop", "status": "Pending", "restart_count": 0,
               "last_reason": "Unschedulable", "log_tail": "secretless log " * 50, "owner_kind": "Deployment", "owner_name": "web"}
FIXABLE = {"pod_name": "api-7c9d8f6b5-bbbbb", "namespace": "shop", "status": "OOMKilled", "restart_count": 4,
           "last_reason": "OOMKilled", "owner_kind": "Deployment", "owner_name": "api"}
DEPLOYMENTS = [{"namespace": "shop", "name": n, "replicas": 2, "ready_replicas": 1, "revision": "2"} for n in ("web", "api")]


def _telemetry(pods=3, issues=(NOT_FIXABLE, FIXABLE), nodes=2, namespaces=None):
    return {
        "agent_version": "1.11.0",
        "nodes": [{"name": f"node-{i}", "status": "Ready", "kubelet_version": "v1.31.2"} for i in range(nodes)],
        "issues": list(issues),
        "namespaces": namespaces if namespaces is not None else [{"namespace": "shop", "pod_count": pods, "cpu_usage_cores": 1.5}],
        "workloads": [
            {"namespace": "shop", "pod_name": f"api-{i}-7c9d8f6b5-x{i:04d}", "image": f"registry.example.com/team/api-{i}:1.4.{i}",
             "configmap_refs": [f"api-{i}-config"], "pod_template_hash": "7c9d8f6b5", "deployment_revision": "4"}
            for i in range(pods)
        ],
        "deployments": DEPLOYMENTS,
    }


@pytest.fixture
def org():
    prev = dict(app.dependency_overrides)
    response_cache.clear()
    org_id = _new_org()
    _sign_in_as(org_id)
    seeded = []

    def add(telemetry=None, name=None, into=None, age_seconds=0, **columns):
        cid = f"cluster-light-{uuid.uuid4().hex[:10]}"
        pushed = (datetime.now(timezone.utc) - timedelta(seconds=age_seconds)).isoformat()
        with SessionLocal() as db:
            ensure_orgs(db, into or org_id)
            values = dict(overall_status="Warning", total_nodes=2, ready_nodes=2, total_pods=3, problematic_pods_count=2)
            db.add(ClusterDB(
                id=cid, name=name or cid, org_id=into or org_id, provider="EKS", connection_mode="agent-push",
                kubeconfig_content="agent-push", is_mock=False, last_telemetry_pushed_at=pushed,
                created_at=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=len(seeded)),
                raw_telemetry_json=json.dumps(telemetry or _telemetry()), **{**values, **columns},
            ))
            db.commit()
        seeded.append(cid)
        response_cache.clear()
        return cid

    add.org_id = org_id
    yield add
    with SessionLocal() as db:
        purge_clusters(db, *seeded)
    response_cache.clear()
    app.dependency_overrides.clear()
    app.dependency_overrides.update(prev)


def _get(path):
    res = client.get(f"/api/v1{path}")
    assert res.status_code == 200, res.text
    return res.json()


# --------------------------------------------------------------------------- the list


def test_500_clusters_of_200_pods_answer_in_under_1_mb(org):
    """Every cluster has failing pods: the largest the list gets."""
    org()  # its organization
    telemetry = json.dumps(_telemetry(pods=200))
    now = datetime.now(timezone.utc).isoformat()
    ids = [f"cluster-light-{uuid.uuid4().hex[:10]}" for _ in range(499)]
    with SessionLocal() as db:
        db.add_all([
            ClusterDB(id=cid, name=f"production-eu-west-{i:03d}", org_id=org.org_id, provider="Azure AKS", connection_mode="agent-push",
                      kubeconfig_content="agent-push", is_mock=False, overall_status="Critical", total_nodes=5, ready_nodes=5,
                      total_pods=200, problematic_pods_count=2, last_telemetry_pushed_at=now, raw_telemetry_json=telemetry)
            for i, cid in enumerate(ids)
        ])
        db.commit()
    try:
        res = client.get("/api/v1/clusters?limit=500")
        assert res.status_code == 200 and len(res.json()) == 500
        assert all(c["top_issue"] for c in res.json())
        assert len(res.content) < 1_000_000
    finally:
        with SessionLocal() as db:
            purge_clusters(db, *ids)


def test_the_list_has_no_pods_nodes_or_namespaces_and_the_cluster_has_them_all(org):
    cid = org()
    [listed] = _get("/clusters")
    assert not HEAVY & set(listed) and "agent_token" not in listed
    assert (listed["cluster_id"], listed["total_pods"], listed["problematic_pods_count"], listed["agent_version"]) == (cid, 3, 2, "1.11.0")
    detail = _get(f"/clusters/{cid}")
    assert detail["agent_update"]["state"] == "outdated" and detail["agent_update"]["missing"]
    assert listed["agent_update"] == {**detail["agent_update"], "missing": []}  # the sentences come with the cluster
    assert HEAVY <= set(detail)
    assert (len(detail["workloads"]), len(detail["issues"]), len(detail["nodes"])) == (3, 2, 2)


def test_a_cluster_whose_agent_never_reported_has_no_report_time(org):
    """It said "now", as if the cluster had just been checked (UI item 6)."""
    cid = org()
    assert _get("/clusters")[0]["last_checked_at"].endswith(" UTC")
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.id == cid).update({"raw_telemetry_json": None, "last_telemetry_pushed_at": None})
        db.commit()
    response_cache.clear()
    assert _get("/clusters")[0]["last_checked_at"] == "Waiting for the first report"
    assert _get(f"/clusters/{cid}")["last_checked_at"] == "Waiting for the first report"


def test_the_listed_failing_pod_is_the_first_one_a_fix_can_help(org):
    org()
    [listed] = _get("/clusters")
    top = listed["top_issue"]
    assert (top["pod_name"], top["namespace"], top["status"]) == (FIXABLE["pod_name"], "shop", "OOMKilled")
    assert top["fix_plan"]["action"] == "scale_memory" and top["restart_impact"]
    assert "log_tail" not in top and "recent_events" not in top


def test_without_a_fixable_pod_the_first_one_is_listed_with_what_to_do(org):
    org(_telemetry(issues=[NOT_FIXABLE]))
    top = _get("/clusters")[0]["top_issue"]
    assert top["pod_name"] == NOT_FIXABLE["pod_name"]
    assert top["fix_plan"]["automatic"] is False and top["fix_plan"]["fix"]


def test_the_list_names_the_critical_failure_when_the_fixable_one_is_milder(org):
    """A cluster said "Critical" beside a mild problem (issue #243, item 5). The fix stays offered for its own pod."""
    mild = {**FIXABLE, "pod_name": "web-1", "status": "ImagePullBackOff"}
    critical = {**NOT_FIXABLE, "pod_name": "web-0", "status": "CrashLoopBackOff"}
    cid = org(_telemetry(issues=[mild, critical]))
    [listed] = _get("/clusters")
    assert (listed["top_issue"]["pod_name"], listed["top_issue"]["fix_plan"]["automatic"]) == ("web-1", True)
    assert listed["worst_issue"] == {"pod_name": "web-0", "namespace": "shop", "status": "CrashLoopBackOff"}
    with SessionLocal() as db:
        overview = overview_from_telemetry(db.get(ClusterDB, cid), _telemetry(issues=[mild, critical]), None)
    assert live_cluster_data(overview)["worst_issue"] == listed["worst_issue"]


@pytest.mark.parametrize("issues", [[NOT_FIXABLE], [FIXABLE, {**NOT_FIXABLE, "pod_name": "web-1", "status": "CrashLoopBackOff"}], []])
def test_the_list_names_no_other_failure_when_the_listed_one_says_it(org, issues):
    org(_telemetry(issues=issues), problematic_pods_count=len(issues))
    assert _get("/clusters")[0]["worst_issue"] is None


def test_a_healthy_cluster_lists_no_failing_pod(org):
    org(_telemetry(issues=[]), overall_status="Healthy", problematic_pods_count=0)
    assert _get("/clusters")[0]["top_issue"] is None


def test_a_cluster_counts_its_critical_failures(org):
    """One pod that keeps crashing or ran out of memory makes its cluster critical in the website (issue #243, item 2)."""
    crashing = {**NOT_FIXABLE, "pod_name": "web-1", "status": "CrashLoopBackOff"}
    cid = org(_telemetry(issues=[NOT_FIXABLE, FIXABLE, crashing]))
    [listed] = _get("/clusters")
    assert (listed["critical_pods_count"], listed["problematic_pods_count"], listed["overall_status"]) == (2, 2, "Warning")
    assert _get(f"/clusters/{cid}")["critical_pods_count"] == 2
    with SessionLocal() as db:
        overview = overview_from_telemetry(db.get(ClusterDB, cid), _telemetry(issues=[crashing]), None)
    assert live_cluster_data(overview)["critical_pods_count"] == 1
    # The same pods the failing pods' list calls critical.
    assert _get("/fleet/failing-pods")["counts"]["critical"] == 2


def test_a_cluster_with_other_failures_has_no_critical_ones(org):
    org(_telemetry(issues=[NOT_FIXABLE]))
    assert _get("/clusters")[0]["critical_pods_count"] == 0


def test_a_long_error_message_doesnt_grow_the_list(org):
    org(_telemetry(issues=[{**NOT_FIXABLE, "status": "Strange", "message": "x" * 50_000, "last_reason": "y" * 50_000}]))
    res = client.get("/api/v1/clusters")
    assert res.json()[0]["top_issue"] and len(res.content) < 3000


@pytest.mark.parametrize("age,status,shown", [(60, "Warning", "HeartbeatLost"), (600, "Offline", "Offline")])
def test_a_silent_agent_shows_in_the_list_the_cluster_and_the_failing_pods(org, age, status, shown):
    """No fix reaches a cluster whose agent is silent, so that comes before a pod with a fix."""
    cid = org(age_seconds=age)
    [listed] = _get("/clusters")
    assert (listed["overall_status"], listed["top_issue"]["status"]) == (status, shown)
    detail = _get(f"/clusters/{cid}")
    assert (detail["overall_status"], detail["issues"][0]["status"], len(detail["issues"])) == (status, shown, 3)
    assert _get("/fleet/failing-pods")["items"][0]["status"] == shown


# --------------------------------------------------------------------------- live events


def test_a_new_clusters_agent_token_goes_only_to_who_registered_it(org, monkeypatch):
    """The live event reaches everyone in the organization, viewers included; only admins may read a cluster's token."""
    events = []
    monkeypatch.setattr(tr.broadcaster, "publish_nowait", events.append)
    _sign_in_as(org.org_id, "operator")
    res = client.post("/api/v1/clusters", json={"name": "new", "is_mock": False, "connection_mode": "agent-push"})
    assert res.status_code == 200, res.text
    created = res.json()
    try:
        [event] = [e for e in events if e["event"] == "CLUSTER_CREATED"]
        assert created["agent_token"].startswith("zq_live_")
        assert created["agent_token"] not in json.dumps(event) and "agent_token" not in event["cluster_data"]
        response_cache.clear()
        listed = next(c for c in _get("/clusters") if c["cluster_id"] == created["cluster_id"])
        assert set(event["cluster_data"]) == set(listed)
    finally:
        with SessionLocal() as db:
            purge_clusters(db, created["cluster_id"])


def test_a_new_demo_cluster_comes_with_the_failing_pod_its_card_shows(org):
    _sign_in_as(org.org_id, "operator")
    created = client.post("/api/v1/clusters", json={"name": "demo", "is_mock": True}).json()
    try:
        assert bool(created["top_issue"]) == bool(created["issues"])
        if created["issues"]:
            assert created["top_issue"]["fix_plan"]
        assert created["critical_pods_count"] == sum(i["status"] in ("CrashLoopBackOff", "OOMKilled") for i in created["issues"])
        with SessionLocal() as db:
            assert "top_issue" not in json.loads(db.get(ClusterDB, created["cluster_id"]).raw_telemetry_json)
    finally:
        with SessionLocal() as db:
            purge_clusters(db, created["cluster_id"])


# --------------------------------------------------------------------------- the fleet pages


def test_failing_pods_come_one_page_at_a_time_in_the_lists_order(org):
    first, second = org(name="alpha"), org(name="beta")
    page = _get("/fleet/failing-pods?limit=3")
    assert page["total"] == 4
    assert [(p["cluster_id"], p["pod_name"]) for p in page["items"]] == [
        (first, NOT_FIXABLE["pod_name"]), (first, FIXABLE["pod_name"]), (second, NOT_FIXABLE["pod_name"]),
    ]
    assert page["items"][1] == {
        "cluster_id": first, "cluster_name": "alpha", "namespace": "shop", "pod_name": FIXABLE["pod_name"],
        "status": "OOMKilled", "last_reason": "OOMKilled", "restart_count": 4, "node_name": None, "state": "critical",
    }
    assert [p["pod_name"] for p in _get("/fleet/failing-pods?limit=3&offset=3")["items"]] == [FIXABLE["pod_name"]]


@pytest.mark.parametrize("q,pods", [
    ("BETA", 2), ("oomkilled", 2), ("api-7c9", 2), ("shop", 4), ("critical", 2), ("warning", 2), ("nothing-like-it", 0),
])
def test_failing_pods_can_be_searched(org, q, pods):
    org(name="alpha"), org(name="beta")
    assert _get(f"/fleet/failing-pods?q={q}")["total"] == pods


def test_the_clusters_that_run_a_workload_are_found_by_its_deployment_or_pod(org):
    """The copilot finds the cluster a proposed command is for; a name in several clusters must show as several."""
    first = org(name="alpha")
    org(_telemetry(issues=[NOT_FIXABLE]), name="beta")
    for name in ("api", FIXABLE["pod_name"]):
        assert [p["cluster_id"] for p in _get(f"/fleet/failing-pods?workload={name}&namespace=shop")["items"]] == [first]
    assert _get("/fleet/failing-pods?workload=web&namespace=shop")["total"] == 2
    assert _get("/fleet/failing-pods?workload=api&namespace=other")["total"] == 0
    assert _get("/fleet/failing-pods?workload=ap&namespace=shop")["total"] == 0  # exact, not a search


def test_nodes_and_namespaces_come_one_page_at_a_time(org):
    cid = org(_telemetry(nodes=3), name="alpha")
    nodes = _get("/fleet/nodes?limit=2")
    assert nodes["total"] == 3 and [n["name"] for n in nodes["items"]] == ["node-0", "node-1"]
    assert (nodes["items"][0]["cluster_id"], nodes["items"][0]["cluster_name"], nodes["items"][0]["kubelet_version"]) == (cid, "alpha", "v1.31.2")
    [ns] = _get("/fleet/namespaces")["items"]
    assert (ns["namespace"], ns["cluster_name"], ns["cpu_usage_cores"], ns["memory_usage_mb"]) == ("shop", "alpha", 1.5, None)


def test_namespaces_by_cpu_put_unmeasured_ones_last(org):
    usage = {"idle": 0.0, "unmeasured": None, "busy": 3.0}
    org(_telemetry(namespaces=[{"namespace": n, "cpu_usage_cores": v} for n, v in usage.items()]))
    org(_telemetry(namespaces=[{"namespace": "busiest", "cpu_usage_cores": 9.5}]))
    assert [n["namespace"] for n in _get("/fleet/namespaces?sort=cpu")["items"]] == ["busiest", "busy", "idle", "unmeasured"]
    assert [n["namespace"] for n in _get("/fleet/namespaces?sort=cpu&limit=1")["items"]] == ["busiest"]


@pytest.mark.parametrize("path", ["failing-pods", "nodes", "namespaces"])
def test_the_fleet_pages_never_show_another_organization(org, path):
    other = _new_org()
    org(name="theirs", into=other)
    empty = _get(f"/fleet/{path}")
    assert (empty["total"], empty["items"], sum(empty.get("counts", {}).values())) == (0, [], 0)
    _sign_in_as(other)
    assert {i["cluster_name"] for i in _get(f"/fleet/{path}")["items"]} == {"theirs"}
    _sign_in_as(org.org_id)
    assert _get(f"/fleet/{path}")["total"] == 0  # nor from what was cached for the other one


@pytest.mark.parametrize("path", ["failing-pods", "nodes", "namespaces"])
@pytest.mark.parametrize("query", ["limit=0", "limit=201", "offset=-1"])
def test_the_page_size_is_bounded(org, path, query):
    assert client.get(f"/api/v1/fleet/{path}?{query}").status_code == 422


def test_a_removed_cluster_leaves_the_fleet_pages_at_once(org):
    cid = org()
    assert _get("/fleet/failing-pods")["total"] == 2  # and now cached
    with SessionLocal() as db:
        purge_clusters(db, cid)
    assert _get("/fleet/failing-pods") == {"total": 0, "items": [], "counts": {"critical": 0, "offline": 0, "warning": 0}}


@pytest.mark.parametrize("path", ["failing-pods", "nodes", "namespaces"])
def test_the_fleet_pages_need_a_session(path):
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        assert client.get(f"/api/v1/fleet/{path}").status_code == 401
    finally:
        app.dependency_overrides.update(prev)
