"""Growth item 1, part A: a Service that leads to no ready pod (agent 1.26.0). The issue says why; what is meant to be that way
is no problem, and a crashed app is one problem, not one more for its Service."""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient

import app.agent.push_agent as agent
from app.db.database import SessionLocal
from app.db.models import IncidentDB, RemediationActionDB
from app.main import app
from app.services import analysis_worker
from app.services.fix_planner import CRASH_LOOP, SERVICE_WITHOUT_PODS, failure_family, plan_fix
from tests.db_cleanup import purge_clusters
from tests.test_apps_that_never_start import NS, _ago

client = TestClient(app)
DENIED = 'kubectl get services -A failed: Error from server (Forbidden): services is forbidden: User "x" cannot list resource'


def service(name="checkout", selector=None, ports=((80, 8080),), created=3600, ns=NS, owner=None, **spec):
    meta = {"name": name, "namespace": ns, "uid": f"svc-{ns}-{name}", "creationTimestamp": _ago(created)}
    if owner:
        meta["ownerReferences"] = [{"kind": owner, "name": name, "uid": "o"}]
    return {"metadata": meta, "spec": {
        "clusterIP": "10.96.0.9", "selector": {"app": "checkout"} if selector is None else selector,
        "ports": [{"port": p, "targetPort": t, "protocol": "TCP"} for p, t in ports], **spec,
    }}


def pod(name="checkout-1", labels=None, *, ready=True, changed=3600, owner=("ReplicaSet", "checkout-5d9"), ports=(("http", 8080),), ns=NS, phase="Running",
        gates=(), confirmed=(), containers_ready=None, state=None, **meta):
    labels = {"app": "checkout", "pod-template-hash": "5d9"} if labels is None else labels
    containers_ready = ready if containers_ready is None else containers_ready

    def condition(kind, ok):
        return {"type": kind, "status": "True" if ok else "False", "lastTransitionTime": _ago(changed)}

    return {
        "metadata": {"name": name, "namespace": ns, "uid": f"pod-{name}", "labels": labels,
                     "ownerReferences": [{"controller": True, "kind": owner[0], "name": owner[1]}] if owner else [], **meta},
        "spec": {"nodeName": "n1", "readinessGates": [{"conditionType": g} for g in gates], "containers": [
            {"name": "app", "image": "shop/checkout:1", "ports": [{"name": n, "containerPort": p, "protocol": "TCP"} if n else {"containerPort": p} for n, p in ports]},
        ]},
        "status": {
            "phase": phase,
            "conditions": [condition("Ready", ready), condition("ContainersReady", containers_ready), *(condition(g, True) for g in confirmed)],
            "containerStatuses": [{"name": "app", "ready": containers_ready, "restartCount": 0, "state": state or {"running": {"startedAt": _ago(changed + 5)}}}],
        },
    }


def workload(name="checkout", labels=None, copies=2, kind="Deployment", refused="", owner=None):
    status = {"desiredNumberScheduled": copies} if kind == "DaemonSet" else {}
    if refused:
        status["conditions"] = [{"type": "ReplicaFailure", "status": "True", "message": refused}]
    meta = {"name": name, "ownerReferences": [{"controller": True, "kind": owner, "name": "x"}] if owner else []}
    spec = {"template": {"metadata": {"labels": {"app": "checkout"} if labels is None else labels}}}
    return {"kind": kind, "metadata": meta, "spec": spec if kind == "DaemonSet" else {**spec, "replicas": copies}, "status": status}


CRASHING = {"waiting": {"reason": "CrashLoopBackOff", "message": "back-off 40s restarting failed container"}}


@pytest.fixture
def scan(monkeypatch):
    """scan(pods, services=…, apps=…): the Service issues of a report; scan.report is the whole of it, scan.asked the lists read.
    `after` lets that many seconds go by first; `routes` are the Ingresses, routes, Gateways and Certificates, by kind."""
    monkeypatch.delenv("SERVICE_AFTER_SECONDS", raising=False)
    monkeypatch.setattr(agent, "_failing_pods", {})
    monkeypatch.setattr(agent, "_SERVICES", {"list": None, "since": {}, "uids": set(), "apps": {}})
    monkeypatch.setattr(agent, "_ROUTES", {"lists": {}, "missing": {}, "since": {}, "uids": set()})
    monkeypatch.setattr(agent, "_CERTIFICATES", {"lists": {}, "missing": {}, "shown": {}})
    monkeypatch.setattr(agent, "fetch_pod_metrics", lambda: {})
    for reads_kubectl in ("collect_deployment_revisions", "collect_pvc_claims", "collect_configmap_hashes", "collect_workload_revisions"):
        monkeypatch.setattr(agent, reads_kubectl, lambda *a, **k: [])
    monkeypatch.setattr(agent, "list_claims", lambda: [])
    monkeypatch.setattr(agent, "collect_trivy_operator_reports", lambda: None)
    monkeypatch.setattr(agent, "fetch_pod_events", lambda *a, **k: [])
    monkeypatch.setattr(agent, "fetch_pod_logs", lambda *a, **k: "")

    def _scan(*pods, services=(), apps=(), nodes=("True",), after=0, routes=None):
        for since in (agent._SERVICES["since"], agent._ROUTES["since"]):
            since.update({key: at - after for key, at in since.items()})
        for known in agent._CERTIFICATES["shown"].values():
            known.update(at=known["at"] - after, seen=known["seen"] - after)
        _scan.asked = []

        def _list(args):
            _scan.asked.append(args)
            items = {
                "nodes": [{"metadata": {"name": f"n{i + 1}"}, "status": {"conditions": [{"type": "Ready", "status": s}]}} for i, s in enumerate(nodes)],
                "pods": list(pods), "services": services, "deployments,statefulsets,daemonsets,replicasets": apps,
                **{{**agent._ROUTE_KINDS, **agent._CERTIFICATE_KINDS}[kind]: found for kind, found in (routes or {}).items()},
            }.get(args[1], [])
            if isinstance(items, str):
                raise agent.ClusterUnreadable(items)
            return {"items": list(items)}

        monkeypatch.setattr(agent, "run_kubectl_json", _list)
        _scan.report = agent.collect_cluster_telemetry("prod")
        return [i for i in _scan.report["issues"] if i["status"] == "ServiceWithoutPods"]

    return _scan


# ------------------------------------------------------------------------------------------------- why it leads nowhere

def test_a_service_that_leads_to_ready_pods_is_no_problem(scan):
    assert scan(pod(), services=[service(), service("by-name", ports=((80, "http"),))], apps=[workload()]) == []
    assert scan.report["problematic_pods_count"] == 0 and scan.report["not_checked"] == []
    assert not any("deployments" in args[1] for args in scan.asked)  # the apps are only read when a Service has no pods


@pytest.mark.parametrize("selector, app, says", [
    ({"app": "chekout"}, workload(), "app=chekout. The pods of Deployment checkout have app=checkout."),
    ({"app": "checkout", "tier": "web"}, workload("api", {"app": "checkout", "tier": "api"}), "tier=web. The pods of Deployment api have tier=api."),
    ({"app": "checkout", "tier": "web"}, workload(), "tier=web. The pods of Deployment checkout have no label tier."),
    ({"app": "chekout"}, workload("other"), "app=chekout."),  # nothing says that this app was meant
    ({"app": "chekout"}, workload(copies=0), "app=chekout."),
])
def test_labels_that_no_pod_has(scan, selector, app, says):
    [issue] = scan(pod(), services=[service(selector=selector)], apps=[app])
    assert (issue["pod_name"], issue["namespace"], issue["owner_kind"], issue["service"]) == ("checkout", NS, "Service", {"reason": "labels"})
    assert issue["message"].startswith("No pod has the labels it looks for: ") and issue["message"].endswith(says)
    plan = plan_fix(issue)
    assert (plan["kind"], plan["action"], plan["command"]) == (SERVICE_WITHOUT_PODS, None, f"kubectl describe service checkout -n {NS}")
    assert plan["problem"].startswith("Service checkout leads to no ready pod") and "its selector" in plan["fix"]


def test_pods_that_kubernetes_doesnt_create(scan):
    [issue] = scan(services=[service()], apps=[workload(refused='pods "checkout-5d9" is forbidden: exceeded quota: small.')])
    assert issue["message"] == 'Deployment checkout should run 2 pods, but Kubernetes hasn\'t created any: pods "checkout-5d9" is forbidden: exceeded quota: small.'
    plan = plan_fix(issue)
    assert "quota" in plan["fix"] and plan["command"] == f"kubectl describe deployment checkout -n {NS}"
    [issue] = scan(services=[service()], apps=[workload(copies=1)])
    assert issue["message"] == "Deployment checkout should run 1 pod, but Kubernetes hasn't created any."


def test_pods_that_something_else_has_to_confirm(scan):
    """Their containers are ready, so the pods have no problem of their own."""
    waits = {"ready": False, "containers_ready": True, "gates": ("lb.example.com/ok", "b"), "confirmed": ("b",)}
    [issue] = scan(pod(**waits), services=[service()])
    assert issue["service"] == {"reason": "not_ready"} and issue["message"].endswith("to confirm them: lb.example.com/ok.")
    assert "load balancer" in plan_fix(issue)["fix"]
    assert scan(pod(**waits, changed=200), services=[service()]) == []  # not long enough yet
    assert scan(pod(**waits), pod("checkout-2"), services=[service()]) == []  # another copy answers
    assert scan(pod(**waits), services=[service(publishNotReadyAddresses=True)]) == []
    assert scan(pod(**waits), services=[service()], nodes=("False",)) == []  # the node's problem


@pytest.mark.parametrize("ports, says", [
    (((80, "web"),), 'It sends port 80 to the TCP port named "web", and its pods have no such port. They have http (8080 TCP).'),
    (((80, "web"), (443, 8080)), 'port named "web", and its pods have no such port. They have http (8080 TCP). Its other ports aren\'t affected.'),
])
def test_a_port_that_the_pods_dont_have(scan, ports, says):
    [issue] = scan(pod(), services=[service(ports=ports)])
    assert issue["service"] == {"reason": "port", "ports": [80]} and issue["message"].endswith(says)
    plan = plan_fix(issue)
    assert plan["problem"].startswith("Service checkout sends its callers to a port that its pods don't have") and "targetPort" in plan["fix"]
    # While its pods are replaced it is the same problem, not a solved one.
    assert len(scan(pod(ready=False, changed=5), services=[service(ports=ports)])) == 1


def test_the_port_of_a_sidecar_and_other_protocols(scan):
    meshed = pod()
    meshed["spec"]["initContainers"] = [
        {"name": "proxy", "restartPolicy": "Always", "ports": [{"name": "mesh", "containerPort": 15001}]}, {"name": "setup", "ports": [{"name": "setup", "containerPort": 1}]},
    ]
    assert scan(meshed, services=[service(ports=((80, "mesh"),))]) == []
    assert len(scan(meshed, services=[service("other", ports=((80, "setup"),))])) == 1  # that container has ended
    udp = service("dns", ports=((53, "http"),))
    udp["spec"]["ports"][0]["protocol"] = "UDP"
    assert '"http"' in scan(pod(), services=[udp])[0]["message"]
    assert scan(pod(), services=[service(ports=((80, "web"),), clusterIP="None")]) == []  # its callers get the addresses


def test_a_port_number_proves_nothing_and_is_said(scan):
    """An app can listen on a port that its definition doesn't list, so this is no incident."""
    assert scan(pod(), services=[service(ports=((80, 9999),))]) == []
    [note] = scan.report["not_checked"]
    assert note.startswith(f"Whether a Service reaches its app ({NS}/checkout): it sends traffic to a port number")
    assert scan(pod(), services=[service(f"s{i}", ports=((80, 9999),)) for i in range(5)]) == []
    assert "5 Services reach their apps (" + ", ".join(f"{NS}/s{i}" for i in range(3)) + ", …)" in scan.report["not_checked"][0]
    for fine in (service(ports=((80, 8080), (90, 9999))), service(ports=())):
        assert scan(pod(), services=[fine]) == [] and scan.report["not_checked"] == []
    assert scan(pod(ports=()), services=[service(ports=((80, 9999),))]) == [] and scan.report["not_checked"] == []  # many apps list none


# --------------------------------------------------------------------------------------------------- what is no problem

@pytest.mark.parametrize("apps", [
    [workload(copies=0)], [workload(copies=0, kind="StatefulSet")], [workload(copies=0, kind="DaemonSet")],
    [workload(copies=0, kind="ReplicaSet", owner="Rollout")],
])
def test_an_app_scaled_to_zero_is_meant_to_be(scan, apps):
    assert scan(services=[service()], apps=apps) == []


def test_an_old_version_of_a_deployment_doesnt_make_it_scaled_to_zero(scan):
    old = workload("checkout-old", {"app": "chekout"}, copies=0, kind="ReplicaSet", owner="Deployment")
    assert len(scan(pod(), services=[service(selector={"app": "chekout"})], apps=[workload(), old])) == 1


@pytest.mark.parametrize("fine", [
    service(selector={}), service(type="ExternalName"), service(owner="Cluster", selector={"role": "replica"}),
    service(ns="kube-system", selector={"component": "etcd"}, clusterIP="None"),
])
def test_services_that_need_no_pods(scan, fine):
    assert scan(services=[fine], apps=[workload()]) == []


def test_a_service_being_deleted(scan):
    gone = service(selector={"app": "chekout"})
    gone["metadata"]["deletionTimestamp"] = _ago(10)
    assert scan(services=[gone]) == []


@pytest.mark.parametrize("selector, running, apps", [
    # The program in the pod says which copy is the replica: with one copy there is none.
    ({"app": "db", "role": "replica"}, pod("db-0", {"app": "db", "role": "master"}, owner=("StatefulSet", "db")), [workload("db", {"app": "db"}, 1, "StatefulSet")]),
    # An operator creates the pods itself.
    ({"app": "db", "role": "replica"}, pod("db-1", {"app": "db", "role": "primary"}, owner=("Cluster", "db")), []),
    # One Service for each copy, and the StatefulSet has fewer copies now.
    ({"statefulset.kubernetes.io/pod-name": "db-3"},
     pod("db-0", {"app": "db", "statefulset.kubernetes.io/pod-name": "db-0"}, owner=("StatefulSet", "db")), [workload("db", {"app": "db"}, 1, "StatefulSet")]),
])
def test_a_label_set_while_the_app_runs(scan, selector, running, apps):
    assert scan(running, services=[service("db-ro", selector)], apps=apps) == []


def test_work_that_ends_leaves_no_pods(scan):
    done = pod("once", owner=None, ready=False, phase="Succeeded", state={"terminated": {"exitCode": 0}})
    assert scan(done, services=[service()]) == []
    job_pod = pod("sync-1", ready=False, owner=("Job", "sync"), phase="Pending")
    assert scan(job_pod, services=[service()]) == []


def test_pods_being_replaced_or_still_starting(scan):
    assert scan(pod(deletionTimestamp=_ago(5), ready=False), services=[service()], apps=[workload()]) == []
    assert scan(pod(ready=False, changed=100), services=[service()], apps=[workload()]) == []


# --------------------------------------------------------------------------------------------------------- how long it took

def test_it_counts_after_five_minutes(scan, monkeypatch):
    wrong = service(selector={"app": "chekout"}, created=240)
    assert scan(pod(), services=[wrong], apps=[workload()]) == []
    assert not any("deployments" in args[1] for args in scan.asked)
    assert len(scan(pod(), services=[wrong], apps=[workload()], after=61)) == 1
    monkeypatch.setenv("SERVICE_AFTER_SECONDS", "3600")
    assert scan(pod(), services=[wrong], apps=[workload()]) == []


def test_an_old_service_gets_the_same_time_once_it_was_fine(scan):
    args = {"services": [service()], "apps": [workload("other", {"app": "other"})]}
    assert scan(pod(), **args) == []
    assert scan(**args) == []  # its app is gone since now, not since the Service was created
    assert len(scan(**args, after=301)) == 1
    assert scan(pod(), **args) == [] and scan(**args) == []  # it works again in between: counted from the start


def test_a_restarted_agent_doesnt_close_the_incident(scan, monkeypatch):
    wrong = {"services": [service(selector={"app": "chekout"})], "apps": [workload()]}
    assert len(scan(pod(), **wrong)) == 1
    monkeypatch.setattr(agent, "_SERVICES", {"list": None, "since": {}, "uids": set(), "apps": {}})
    assert len(scan(pod(), **wrong)) == 1


def test_an_app_scaled_up_again_gets_time_to_start(scan):
    assert scan(services=[service()], apps=[workload(copies=0)]) == []
    assert scan(services=[service()], apps=[workload()]) == []
    assert len(scan(services=[service()], apps=[workload()], after=301)) == 1


# -------------------------------------------------------------------------------------------- one incident for a crashed app

def test_a_crashed_app_is_one_problem_that_names_its_services(scan):
    crashed = pod(ready=False, state=CRASHING)
    assert scan(crashed, services=[service(), service("checkout-admin"), service("other", {"app": "other"}, created=5)]) == []
    [issue] = scan.report["issues"]
    assert (issue["status"], issue["services"]) == ("CrashLoopBackOff", ["checkout", "checkout-admin"])
    plan = plan_fix(issue)
    assert plan["kind"] == CRASH_LOOP
    assert plan["problem"].endswith(" Services checkout, checkout-admin have no ready pod now, so their callers get no answer.")
    # Another copy still answers: the Service works.
    assert scan(crashed, pod("checkout-2"), services=[service()]) == [] and "services" not in scan.report["issues"][0]


@pytest.mark.parametrize("names, says", [
    (["checkout"], " Service checkout has no ready pod now, so its callers get no answer."),
    (["a", "b", "c", "d", "e"], " Services a, b, c and 2 more have no ready pod now, so their callers get no answer."),
    (["x; rm -rf /", 7, None], ""), ("checkout", ""), ([], ""), (None, ""),
])
def test_what_an_agent_says_about_services_is_checked(names, says):
    issue = {"pod_name": "checkout-1", "namespace": NS, "status": "CrashLoopBackOff", "owner_kind": "Deployment", "owner_name": "checkout"}
    assert plan_fix({**issue, "services": names})["problem"] == plan_fix(issue)["problem"] + says
    with_log = plan_fix({**issue, "services": names, "log_tail": "Error: no database"})["problem"]
    assert with_log.endswith("`Error: no database`" + (f".{says}" if says else ""))


def test_a_pod_or_job_of_the_same_name_comes_first(scan):
    lonely = pod("checkout", {"app": "x"}, owner=None, ready=False, state=CRASHING)
    assert scan(lonely, services=[service()], apps=[]) == []
    assert [i["status"] for i in scan.report["issues"]] == ["CrashLoopBackOff"]


# ------------------------------------------------------------------------------------------------------ what can't be read

def test_an_older_chart_says_what_isnt_checked(scan):
    assert scan(pod(), services=DENIED) == []
    [note] = scan.report["not_checked"]
    assert note.startswith("Services that lead to no ready pod, and Ingresses or routes that point to a missing Service: the agent isn't allowed to read Services. Upgrade its Helm release")


def test_a_list_that_fails_once_doesnt_close_the_incident(scan):
    wrong = service(selector={"app": "chekout"})
    assert len(scan(pod(), services=[wrong], apps=[workload()])) == 1
    assert len(scan(pod(), services="kubectl get services -A failed: no answer within 60 s", apps=[workload()])) == 1
    assert len(scan(pod(), services=[wrong], apps="kubectl get deployments failed: no answer within 60 s")) == 1


def test_apps_that_were_never_read_open_nothing(scan):
    assert scan(pod(), services=[service(selector={"app": "chekout"})], apps="no answer") == []


def test_many_namespaces_are_read_in_turns(scan, monkeypatch):
    monkeypatch.setattr(agent, "MAX_SERVICE_NAMESPACES", 2)
    wrong = [service(ns=f"team-{i}") for i in range(3)]
    assert [i["namespace"] for i in scan(services=wrong)] == ["team-0", "team-1"]
    assert sum("deployments" in args[1] for args in scan.asked) == 2
    assert [i["namespace"] for i in scan(services=wrong)] == ["team-0", "team-1", "team-2"]


# --------------------------------------------------------------------------------------------------------------- the server

def test_from_the_report_to_the_incident_and_back(scan):
    data = client.post("/api/v1/clusters", json={"name": f"svc-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid, headers = data["cluster_id"], {"X-Zelqora-Agent-Token": data["agent_token"]}

    def push():
        res = client.post("/api/v1/telemetry/push", json={**json.loads(json.dumps(scan.report)), "cluster_id": cid}, headers=headers)
        assert res.status_code == 200, res.text
        with SessionLocal() as db:
            return [(i.pod_name, i.issue_type, i.status, i.owner_kind) for i in db.query(IncidentDB).filter(IncidentDB.cluster_id == cid).order_by(IncidentDB.created_at)]

    try:
        scan(pod(), services=[service(selector={"app": "chekout"})], apps=[workload()])
        assert push() == [("checkout", "ServiceWithoutPods", "ACTIVE", "Service")]
        shown = client.get(f"/api/v1/clusters/{cid}").json()["issues"][0]
        assert shown["fix_plan"]["kind"] == SERVICE_WITHOUT_PODS and shown["action_type"] is None and shown["restart_impact"] is None
        assert "app=chekout" in shown["root_cause"] and shown["service"] == {"reason": "labels"}
        with SessionLocal() as db:  # nothing is proposed for it
            assert db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).count() == 0

        # Another cause, still the same incident; then it works again.
        scan(pod(), services=[service(ports=((80, "web"),))])
        assert len(push()) == 1 and "port that its pods don't have" in client.get(f"/api/v1/clusters/{cid}").json()["issues"][0]["root_cause"]
        scan(pod(), services=[service()])
        assert push() == [("checkout", "ServiceWithoutPods", "RESOLVED", "Service")]

        # Its app crashes: one incident, which says what that means for the Service.
        scan(pod(ready=False, state=CRASHING), services=[service()])
        assert [row[:2] for row in push() if row[2] == "ACTIVE"] == [("checkout-1", "CrashLoopBackOff")]
        assert "Service checkout has no ready pod now" in client.get(f"/api/v1/clusters/{cid}").json()["issues"][0]["root_cause"]
    finally:
        with SessionLocal() as db:
            purge_clusters(db, cid)


def test_no_ai_model_is_asked_and_no_fix_family_is_shared():
    assert {"ServiceWithoutPods", "VolumeAlmostFull"} <= analysis_worker.NOT_ASKED and "CrashLoopBackOff" not in analysis_worker.NOT_ASKED
    assert failure_family("ServiceWithoutPods") == "service"
