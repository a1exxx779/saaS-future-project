"""Issue #163, item 6: agent 1.14.0 and what the server does with it.

- The agent reports where the cluster runs; it replaces the provider chosen by hand, and older agents change nothing.
- Error messages, events and the output of fixes are masked before they leave the cluster.
- A waiting fix expires when its StatefulSet or DaemonSet gets another version, as for Deployments.
- Fixes and incidents are matched by the pod's real owner, and by its name only where nobody reported one.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

import app.agent.push_agent as agent
from app.api import telemetry_routes as tr
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB
from app.main import app
from app.services.cloud_provider import provider_label
from app.services.cost_radar import _resolve_provider_pricing
from app.services.remediation_policy import evaluate_and_queue_remediation, is_action_throttled, upsert_cluster_policy
from app.services.restart_impact import assess_restart_impact, find_deployment
from app.services.stale_fixes import target_revision_for
from app.services.workload_owner import make_owner, reported_owner, same_workload, workload_of
from tests.agent_fakes import proc
from tests.db_cleanup import purge_clusters

client = TestClient(app)
NS = "shop"
SECRET = "hunter2-planted"
STS = {"owner_kind": "StatefulSet", "owner_name": "db"}
DEP = {"owner_kind": "Deployment", "owner_name": "db"}
DEP_POD = "db-7d9f8b6c5d-abcde"


@pytest.fixture
def cluster():
    reg = client.post("/api/v1/clusters", json={"name": f"item6-{uuid.uuid4().hex[:6]}", "is_mock": True})
    assert reg.status_code == 200
    data = reg.json()
    with SessionLocal() as db:
        org_id = db.query(ClusterDB).filter(ClusterDB.id == data["cluster_id"]).first().org_id
        upsert_cluster_policy(db, data["cluster_id"], org_id, mode="approve", allowed_actions=["*"], allowed_namespaces=["*"],
                              max_actions_per_hour=100)
        db.commit()
    yield SimpleNamespace(id=data["cluster_id"], token=data["agent_token"], org=org_id)
    with SessionLocal() as db:
        purge_clusters(db, data["cluster_id"])
        db.commit()


def _issue(pod="db-0", owner=STS, **extra):
    return {"pod_name": pod, "namespace": NS, "status": "CrashLoopBackOff", "message": "boom", "restart_count": 4, **(owner or {}), **extra}


def _push(cluster, issues=(), **extra):
    payload = {
        "cluster_id": cluster.id, "cluster_name": "item6", "total_pods": 3, "problematic_pods_count": len(issues),
        "issues": list(issues), **extra,
    }
    res = client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": cluster.token})
    assert res.status_code == 200, res.text
    return res.json()


def _heal(cluster, pod="db-0", action="restart"):
    res = client.post(f"/api/v1/clusters/{cluster.id}/self-heal", params={"pod_name": pod, "namespace": NS, "action": action})
    assert res.status_code == 200, res.text
    return res.json()


def _fix(action_id):
    with SessionLocal() as db:
        act = db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).first()
        db.expunge(act)
        return act


def _provider(cluster):
    with SessionLocal() as db:
        return db.query(ClusterDB).filter(ClusterDB.id == cluster.id).first().provider


def _version(revision, kind="StatefulSet", name="db"):
    return {"kind": kind, "name": name, "namespace": NS, "revision": revision}


# ------------------------------------------------------------------------------------------ where the cluster runs


def _node(provider_id="", labels=None, kubelet="v1.33.1"):
    return {
        "metadata": {"name": "n", "labels": labels or {}},
        "spec": {"providerID": provider_id} if provider_id else {},
        "status": {"nodeInfo": {"kubeletVersion": kubelet}},
    }


@pytest.mark.parametrize(
    "node, expected",
    [
        (_node("aws:///eu-west-1a/i-0abc", kubelet="v1.33.1-eks-036c24b"), "eks"),
        (_node("aws:///eu-west-1a/i-0abc", {"eks.amazonaws.com/nodegroup": "main"}), "eks"),
        (_node("aws:///eu-west-1a/i-0abc"), "aws"),
        (_node("aws:///eu-west-1a/i-0abc", {"node.openshift.io/os_id": "rhcos"}), "aws-openshift"),
        (_node("azure:///subscriptions/x/vm/0", {"kubernetes.azure.com/cluster": "MC_rg"}), "aks"),
        (_node("azure:///subscriptions/x/vm/0"), "azure"),
        (_node("gce://proj/europe-west1-b/gke-1", {"cloud.google.com/gke-nodepool": "p"}), "gke"),
        (_node("gce://proj/europe-west1-b/gke-1", kubelet="v1.33.1-gke.1200"), "gke"),
        (_node("gce://proj/europe-west1-b/vm-1"), "gcp"),
        (_node("kind://docker/kind/kind-control-plane"), "kind"),
        (_node("k3s://n"), None),  # says nothing about the hardware
        (_node("i-0abc"), None),
        (_node(), None),
        ({"metadata": {"labels": None}, "spec": None, "status": None}, None),
    ],
)
def test_the_agent_tells_where_a_node_runs(node, expected):
    assert agent.detect_cloud_provider([node]) == expected
    assert expected is None or provider_label(expected)  # the server knows every name the agent sends


def test_most_nodes_decide_and_no_nodes_say_nothing():
    eks, bare = _node("aws:///a/i-1", kubelet="v1.33.1-eks-1"), _node()
    assert agent.detect_cloud_provider([_node("azure:///x"), eks, eks, bare, bare, bare]) == "eks"
    assert agent.detect_cloud_provider([]) is None


def test_every_cloud_the_agent_can_name_has_a_label_and_the_right_rates():
    clouds = set(agent._CLOUD_OF_PROVIDER_ID.values())
    managed = {"eks", "aks", "gke", "aws-openshift", "azure-openshift", "gcp-openshift"}
    assert all(provider_label(c) for c in clouds | managed)
    rates = {name: _resolve_provider_pricing(provider_label(name))["label"] for name in clouds | managed}
    assert {rates[n] for n in ("eks", "aws", "aws-openshift")} == {"AWS EKS"}
    assert {rates[n] for n in ("aks", "azure", "azure-openshift")} == {"Azure AKS"}
    assert {rates[n] for n in ("gke", "gcp", "gcp-openshift")} == {"Google GKE"}
    assert {rates[n] for n in ("hetzner", "digitalocean", "linode", "openstack", "vsphere", "kind")} == {"Standard Cloud Compute"}


def test_the_reported_provider_replaces_the_chosen_one(cluster):
    assert _provider(cluster) == "Azure AKS"  # the default nobody chose
    _push(cluster, cloud_provider="eks")
    assert _provider(cluster) == "AWS EKS"
    listed = next(c for c in client.get("/api/v1/clusters").json() if c["cluster_id"] == cluster.id)
    assert listed["provider"] == "AWS EKS"


@pytest.mark.parametrize("extra", [{}, {"cloud_provider": None}, {"cloud_provider": "a-newer-cloud"}, {"cloud_provider": ""}])
def test_an_agent_that_does_not_say_keeps_the_chosen_provider(cluster, extra):
    _push(cluster, **extra)
    assert _provider(cluster) == "Azure AKS"


# ------------------------------------------------------------------------------------- masking inside the cluster


def _pod(name="web-1", state=None, status=None, owner=None):
    refs = [{"kind": owner[0], "name": owner[1], "controller": True}] if owner else []
    cs = {"name": "app", "restartCount": 3, "ready": not state, "state": state or {"running": {}}}
    return {
        "metadata": {"name": name, "namespace": NS, "ownerReferences": refs, "creationTimestamp": "2026-01-01T00:00:00Z"},
        "spec": {"containers": [{"name": "app", "image": "app:1"}]},
        "status": status or {"phase": "Running", "containerStatuses": [cs]},
    }


def _collect(monkeypatch, pods, nodes=(), run=None):
    lists = {"nodes": {"items": list(nodes)}, "pods": {"items": pods}}
    monkeypatch.setenv("ZELQORA_TRIVY_SCAN", "false")
    monkeypatch.setattr(agent, "run_kubectl_json", lambda args: lists.get(args[1], {"items": []}))
    monkeypatch.setattr(agent, "fetch_pod_metrics", dict)
    monkeypatch.setattr(agent, "collect_trivy_operator_reports", lambda: None)
    monkeypatch.setattr(agent.subprocess, "run", run or (lambda *a, **k: proc(1)))
    return agent.collect_cluster_telemetry("item6")


def _events(cmd, *_args, **_kwargs):
    if "events" in cmd:
        return proc(0, f"LAST SEEN   TYPE   REASON\n1m   Warning   Failed   pull postgres://app:{SECRET}@db/shop\n2m   Normal   Pulled   ok\n")
    return proc(1)


def test_messages_and_events_are_masked_before_they_are_sent(monkeypatch):
    waiting = {"waiting": {"reason": "CrashLoopBackOff", "message": f"dial postgres://app:{SECRET}@db:5432 failed"}}
    unschedulable = {
        "phase": "Pending",
        "conditions": [{
            "type": "PodScheduled", "status": "False", "reason": "Unschedulable", "message": f"token={SECRET} rejected",
            "lastTransitionTime": "2026-01-01T00:00:00Z",
        }],
    }
    telemetry = _collect(monkeypatch, [_pod(state=waiting), _pod("web-2", status=unschedulable)], run=_events)
    crash, pending = telemetry["issues"]
    assert SECRET not in json.dumps(telemetry)
    assert crash["message"].startswith("dial postgres://") and crash["message"].endswith("failed")  # the rest stays
    assert pending["message"].endswith("rejected")
    assert len(crash["recent_events"]) == 2 and "Normal   Pulled   ok" in crash["recent_events"][1]
    assert telemetry["agent_version"] == agent.AGENT_VERSION


def test_a_report_on_a_fix_is_masked_before_it_is_sent(monkeypatch):
    sent = []

    class _Answer:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    monkeypatch.setattr(agent.urllib.request, "urlopen", lambda req, timeout: sent.append(json.loads(req.data)) or _Answer())
    report = {
        "action_id": "act-1", "stdout": f"password={SECRET}", "stderr": f"token: {SECRET}", "details": None,
        "verification_details": f"still fails: postgres://app:{SECRET}@db",
    }
    assert agent._post_agent_report("https://z.example/api/v1/telemetry/push", "remediation-ack", report, "t", "action")
    assert SECRET not in json.dumps(sent[0]) and sent[0]["details"] is None and sent[0]["action_id"] == "act-1"
    assert SECRET in report["stdout"]  # the caller's own copy is not changed


# ------------------------------------------------------------------ versions of StatefulSets and DaemonSets


def test_the_agent_reports_versions_that_scaling_does_not_change(monkeypatch):
    items = [
        {"kind": "StatefulSet", "metadata": {"name": "db", "namespace": NS, "generation": 9}, "status": {"updateRevision": "db-6d5f"},
         "spec": {"replicas": 3, "template": {"spec": {"containers": [{"image": "pg:16"}, {"image": "exporter:1"}]}}}},
        {"kind": "DaemonSet", "metadata": {"name": "logs", "namespace": NS, "generation": 7,
                                           "annotations": {"deprecated.daemonset.template.generation": "4"}}},
        {"kind": "DaemonSet", "metadata": {"name": "net", "namespace": NS, "generation": 2}},
        {"kind": "StatefulSet", "metadata": {"name": "new", "namespace": NS, "generation": 1}},  # no status yet: unknown
        {"kind": "Deployment", "metadata": {"name": "web", "namespace": NS, "generation": 1}},
    ]
    monkeypatch.setattr(agent.subprocess, "run", lambda *a, **k: proc(0, json.dumps({"items": items})))
    assert agent.collect_workload_revisions() == [
        {**_version("db-6d5f"), "image": "pg:16", "replicas": 3},
        {**_version("4", "DaemonSet", "logs"), "image": ""},
        {**_version("2", "DaemonSet", "net"), "image": ""},
    ]


@pytest.mark.parametrize("answer", [proc(1, "", "forbidden"), proc(0, ""), proc(0, "not json"), agent.subprocess.TimeoutExpired("kubectl", 3.5)])
def test_versions_that_cannot_be_read_are_left_out(monkeypatch, answer):
    def run(*_args, **_kwargs):
        if isinstance(answer, BaseException):
            raise answer
        return answer

    monkeypatch.setattr(agent.subprocess, "run", run)
    assert agent.collect_workload_revisions() == []


def test_a_pod_gets_the_revision_of_its_real_owner_only(monkeypatch):
    monkeypatch.setattr(agent, "collect_deployment_revisions", lambda: [{"name": "db", "namespace": NS, "revision": "3"}])
    of_deployment = _pod(DEP_POD, owner=("ReplicaSet", "db-7d9f8b6c5d"))
    of_deployment["metadata"]["labels"] = {"pod-template-hash": "7d9f8b6c5d"}
    crash = {"waiting": {"reason": "CrashLoopBackOff"}}
    telemetry = _collect(monkeypatch, [_pod("db-0", owner=("StatefulSet", "db")), of_deployment, _pod("db-1", crash, owner=("StatefulSet", "db"))])
    pods = {w["pod_name"]: w for w in telemetry["workloads"] + telemetry["issues"]}
    assert (pods["db-0"]["owner_kind"], pods["db-0"]["deployment_revision"]) == ("StatefulSet", None)
    assert (pods["db-1"]["owner_kind"], pods["db-1"]["deployment_revision"]) == ("StatefulSet", None)
    assert (pods[DEP_POD]["owner_name"], pods[DEP_POD]["deployment_revision"]) == ("db", "3")


@pytest.mark.parametrize("kind, before, after", [("StatefulSet", "db-6d5f", "db-77aa"), ("DaemonSet", "4", "5")])
def test_a_waiting_fix_expires_when_its_workload_gets_another_version(cluster, kind, before, after):
    owner = {"owner_kind": kind, "owner_name": "db"}
    deployments = [{"name": "db", "namespace": NS, "revision": "1"}]  # an unrelated Deployment with the same name
    _push(cluster, [_issue(owner=owner)], deployments=deployments, workload_revisions=[_version(before, kind)])
    healed = _heal(cluster)
    assert healed["status"] == "PENDING_APPROVAL"
    fix = _fix(healed["action_id"])
    assert (fix.target_revision, fix.owner_kind, fix.owner_name) == (before, kind, "db")

    deployments[0]["revision"] = "2"
    _push(cluster, [_issue(owner=owner)], deployments=deployments, workload_revisions=[_version(before, kind)])
    assert _fix(healed["action_id"]).status == "PENDING_APPROVAL"  # the Deployment's rollout is not this workload's

    _push(cluster, [_issue(owner=owner)], deployments=deployments, workload_revisions=[_version(after, kind)])
    fix = _fix(healed["action_id"])
    assert fix.status == "EXPIRED"
    assert f"{kind.lower()} db moved to another version" in fix.verification_details


def test_approving_checks_the_version_too(cluster):
    _push(cluster, [_issue()], workload_revisions=[_version("db-6d5f")])
    action_id = _heal(cluster)["action_id"]
    with SessionLocal() as db:
        row = db.query(ClusterDB).filter(ClusterDB.id == cluster.id).first()
        telemetry = json.loads(row.raw_telemetry_json)
        telemetry["workload_revisions"] = [_version("db-77aa")]
        row.raw_telemetry_json = json.dumps(telemetry)
        db.commit()
    assert client.post(f"/api/v1/remediations/{action_id}/approve").status_code == 409
    assert _fix(action_id).status == "EXPIRED"


def test_a_fix_stays_when_versions_are_not_reported(cluster):
    """An older agent, or one that couldn't read them this time."""
    _push(cluster, [_issue()], workload_revisions=[_version("db-6d5f")])
    action_id = _heal(cluster)["action_id"]
    for extra in ({}, {"workload_revisions": []}, {"workload_revisions": [_version("x", name="other")]}):
        _push(cluster, [_issue()], **extra)
        assert _fix(action_id).status == "PENDING_APPROVAL"


def test_target_revision_uses_the_reported_kind():
    reported = [{"name": "db", "namespace": NS, "revision": "3"}, _version("db-6d5f")]
    assert target_revision_for("restart", NS, "db-0", "3", reported, "StatefulSet", "db") == "db-6d5f"
    assert target_revision_for("restart", NS, DEP_POD, None, reported, "Deployment", "db") == "3"
    assert target_revision_for("restart", NS, "db-0", None, reported, "", "") is None
    assert target_revision_for("delete", NS, "db-0", None, reported, "StatefulSet", "db") is None


# ---------------------------------------------------------------------------------- matching by the real owner


def test_same_workload_by_owner():
    sts, dep = ("StatefulSet", "db"), ("Deployment", "db")
    assert same_workload("db-0", "db-1", sts, sts)
    assert not same_workload("db-0", DEP_POD, sts, dep)  # the names alone say it is the same
    assert same_workload("db-0", DEP_POD)
    assert not same_workload("a-1", "a-2", ("Deployment", "a"), ("Deployment", "b"))
    assert not same_workload("job-1", "job-2", ("", ""), ("", ""))  # two pods without a controller
    assert same_workload("job-1", "job-1", ("", ""), ("", ""))
    # A name nothing can be worked out from: only the owner tells.
    assert same_workload("odd.name.1", "odd.name.2", ("Deployment", "odd"), ("Deployment", "odd"))


def test_same_workload_falls_back_to_names_when_an_owner_is_unknown():
    sts = ("StatefulSet", "db")
    assert same_workload("db-0", "db-1", sts, None) and same_workload("db-0", "db-1", None, sts)
    # An Argo Rollout's ReplicaSet has another name with every version.
    old, new = ("ReplicaSet", "web-7d9f8b6c5d"), ("ReplicaSet", "web-6c8e7a5b4d")
    assert same_workload("web-7d9f8b6c5d-abcde", "web-6c8e7a5b4d-fghij", old, new)


@pytest.mark.parametrize("kind, name, expected", [
    (None, "x", None), (5, "x", None), ({}, "x", None), ("Deployment", None, ("Deployment", "")), ("", "", ("", "")),
    ("Deployment", "x" * 400, ("Deployment", "x" * 253)),
])
def test_an_owner_is_only_taken_as_text(kind, name, expected):
    assert make_owner(kind, name) == expected


def test_workload_of():
    assert workload_of(DEP_POD) == ("Deployment", "db")
    assert workload_of("db-0", ("StatefulSet", "db")) == ("StatefulSet", "db")
    assert workload_of("x", ("Job", "x")) is None and workload_of("x", ("", "")) is None and workload_of("") is None


@pytest.mark.parametrize("raw", [None, "", "not json", "[]", '{"issues": 5, "workloads": ["x"]}', '{"issues": [{"pod_name": "db-0", "namespace": "other"}]}'])
def test_an_owner_nobody_reported_is_unknown(raw):
    assert reported_owner(ClusterDB(raw_telemetry_json=raw), NS, "db-0") is None
    assert reported_owner(None, NS, "db-0") is None


def test_two_workloads_with_one_name_each_get_their_own_fix_and_incident(cluster):
    _push(cluster, [_issue(), _issue(DEP_POD, DEP)])
    first, second = _heal(cluster), _heal(cluster, DEP_POD)
    assert first["action_id"] and second["action_id"] and first["action_id"] != second["action_id"]
    # Another pod of the StatefulSet has the same open fix.
    _push(cluster, [_issue(), _issue("db-1"), _issue(DEP_POD, DEP)])
    assert _heal(cluster, "db-1")["action_id"] == first["action_id"]

    # The StatefulSet recovers: its fix expires and the Deployment's still waits.
    _push(cluster, [_issue(DEP_POD, DEP)])
    assert _fix(first["action_id"]).status == "EXPIRED"
    assert _fix(second["action_id"]).status == "PENDING_APPROVAL"


def test_a_verified_fix_closes_only_its_own_workloads_incidents(cluster):
    _push(cluster, [_issue(), _issue("db-1"), _issue(DEP_POD, DEP)])
    action_id = _heal(cluster)["action_id"]
    with SessionLocal() as db:
        db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).update({"status": "DISPATCHED"})
        db.commit()
    res = client.post(
        "/api/v1/telemetry/remediation-ack",
        json={"action_id": action_id, "cluster_id": cluster.id, "pod_name": "db-0", "namespace": NS, "action_type": "restart",
              "status": "COMPLETED", "verified": True, "executed_command": "kubectl rollout restart statefulset/db -n shop"},
        headers={"X-Zelqora-Agent-Token": cluster.token},
    )
    assert res.status_code == 200, res.text
    with SessionLocal() as db:
        status = {i.pod_name: i.status for i in db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster.id)}
    assert status == {"db-0": "RESOLVED", "db-1": "RESOLVED", DEP_POD: "ACTIVE"}


def test_an_error_on_another_workload_is_not_a_regression(cluster):
    done = datetime.now(timezone.utc) - timedelta(seconds=tr.regression_grace_seconds() + 30)
    with SessionLocal() as db:
        db.add(RemediationActionDB(id=f"act-{cluster.id}", cluster_id=cluster.id, org_id=cluster.org, action_type="restart", pod_name="db-0",
                                   namespace=NS, status="COMPLETED", completed_at=done, queued_at=done, owner_kind="StatefulSet", owner_name="db"))
        db.commit()
    _push(cluster, [_issue(DEP_POD, DEP)])
    assert _fix(f"act-{cluster.id}").status == "COMPLETED"
    _push(cluster, [_issue("db-1")])
    assert _fix(f"act-{cluster.id}").status == "REGRESSED"


def test_the_loop_guard_counts_one_workloads_fixes(cluster):
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        for i in range(2):
            db.add(RemediationActionDB(id=f"act-{i}-{cluster.id}", cluster_id=cluster.id, org_id=cluster.org, action_type="restart",
                                       pod_name="db-0", namespace=NS, status="FAILED", queued_at=now, owner_kind="StatefulSet", owner_name="db"))
        db.flush()
        assert is_action_throttled(db, cluster.id, "db-1", NS, action="restart", owner=("StatefulSet", "db"))[0]
        assert not is_action_throttled(db, cluster.id, DEP_POD, NS, action="restart", owner=("Deployment", "db"))[0]
        assert is_action_throttled(db, cluster.id, DEP_POD, NS, action="restart")[0]  # nobody said: by name
        db.rollback()


def test_a_fix_without_a_reported_owner_takes_the_last_report(cluster):
    _push(cluster, [], workloads=[{"namespace": NS, "pod_name": "db-0", **STS}])
    with SessionLocal() as db:
        res = evaluate_and_queue_remediation(db, cluster.id, cluster.org, "db-0", NS, "restart", respect_ai_toggle=False)
        db.commit()
    fix = _fix(res["action_id"])
    assert (fix.owner_kind, fix.owner_name) == ("StatefulSet", "db")


def test_a_push_names_the_owner_of_an_incident_an_alert_opened(cluster):
    with SessionLocal() as db:
        db.add(IncidentDB(cluster_id=cluster.id, org_id=cluster.org, cluster_name="item6", issue_type="CrashLoopBackOff", namespace=NS, pod_name="db-0"))
        db.commit()
    _push(cluster, [_issue()])
    _push(cluster, [_issue(owner=None)])  # an unknown owner replaces nothing
    with SessionLocal() as db:
        incident = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster.id).one()
        assert (incident.owner_kind, incident.owner_name) == ("StatefulSet", "db")


def test_an_older_agent_is_matched_by_name_as_before(cluster):
    _push(cluster, [_issue(DEP_POD, None, deployment_revision="3")], deployments=[{"name": "db", "namespace": NS, "revision": "3"}])
    action_id = _heal(cluster, DEP_POD)["action_id"]
    fix = _fix(action_id)
    assert (fix.owner_kind, fix.owner_name, fix.target_revision) == (None, None, "3")
    _push(cluster, [_issue(DEP_POD, None)], deployments=[{"name": "db", "namespace": NS, "revision": "4"}])
    assert "deployment db moved from revision 3 to 4" in _fix(action_id).verification_details


def test_the_effect_on_users_is_not_read_from_another_workload():
    deployments = [{"name": "db", "namespace": NS, "replicas": 3, "ready_replicas": 3}]
    assert assess_restart_impact(deployments, NS, "db-0", "restart")["replicas"] == 3
    impact = assess_restart_impact(deployments, NS, "db-0", "restart", owner=("StatefulSet", "db"))
    assert (impact["replicas"], impact["deployment"], impact["level"]) == (None, "db", "unknown")
    assert find_deployment(deployments, NS, "odd-pod", ("Deployment", "db"))["replicas"] == 3


# --------------------------------------------------------------------------------------- dry runs, backups, migration


def test_a_dry_runs_answer_is_masked_on_arrival(cluster):
    _push(cluster, agent_version="1.13.0")  # dry runs are asked of an agent whose version is known
    # With automatic healing on (another test may leave it on), this push already proposes the fix.
    sent = _push(cluster, [_issue()], agent_version="1.13.0")["dry_run_actions"]
    action_id = _heal(cluster)["action_id"]
    sent += _push(cluster, [_issue()], agent_version="1.13.0")["dry_run_actions"]
    asked = next(a for a in sent if a["action_id"] == action_id)
    res = client.post(
        "/api/v1/telemetry/dry-run-result",
        json={"action_id": action_id, "cluster_id": cluster.id, "requested_at": asked["requested_at"], "status": "FAILED",
              "details": f"token={SECRET}", "stderr": f"admission webhook: password={SECRET} refused", "commands": []},
        headers={"X-Zelqora-Agent-Token": cluster.token},
    )
    assert res.json()["status"] == "RECORDED"
    kept = _fix(action_id).dry_run_result
    assert SECRET not in kept and "admission webhook" in kept


def test_a_backup_keeps_the_owners(cluster):
    _push(cluster, [_issue()])
    action_id = _heal(cluster)["action_id"]
    bundle = client.get("/api/v1/org/export").json()
    for rows in (bundle["incidents"], bundle["remediation_actions"]):
        row = next(r for r in rows if r["cluster_id"] == cluster.id)
        assert (row["owner_kind"], row["owner_name"]) == ("StatefulSet", "db")

    mine = {key: [r for r in bundle[key] if r.get("cluster_id") == cluster.id] for key in ("incidents", "remediation_actions")}
    with SessionLocal() as db:
        for table in (IncidentEventDB, RemediationActionDB, IncidentDB):
            db.query(table).filter(table.cluster_id == cluster.id).delete()
        db.commit()
        assert not db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster.id).count()
    res = client.post("/api/v1/org/import", json={**bundle, "clusters": [], "policies": [], "learned_memories": [], **mine})
    assert res.status_code == 200, res.text
    fix = _fix(action_id)
    assert (fix.owner_kind, fix.owner_name) == ("StatefulSet", "db")
    with SessionLocal() as db:
        incident = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster.id).one()
        assert (incident.owner_kind, incident.owner_name) == ("StatefulSet", "db")


def test_migration_030_adds_and_removes_the_columns(tmp_path, monkeypatch):
    from pathlib import Path

    from alembic.config import Config

    from alembic import command

    url = f"sqlite:///{(tmp_path / 'm030.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    engine = create_engine(url)

    def owner_columns():
        return {t: {c["name"] for c in inspect(engine).get_columns(t)} & {"owner_kind", "owner_name"} for t in ("incidents", "remediation_actions")}

    both = {"owner_kind", "owner_name"}
    command.upgrade(cfg, "029_mask_stored_secrets")
    assert owner_columns() == {"incidents": set(), "remediation_actions": set()}
    with engine.begin() as conn:  # a development database that got one column at startup
        conn.execute(text("ALTER TABLE incidents ADD COLUMN owner_kind VARCHAR"))
    command.upgrade(cfg, "030_workload_owner")
    assert owner_columns() == {"incidents": both, "remediation_actions": both}
    command.downgrade(cfg, "029_mask_stored_secrets")
    assert owner_columns() == {"incidents": set(), "remediation_actions": set()}
    engine.dispose()
