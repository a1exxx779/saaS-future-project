"""Growth item 1, part B: an Ingress or a Gateway API route that points to a missing Service or port (agent 1.27.0). A Service
that is there but has no ready pod stays one incident, which names the addresses that lead to it."""

from __future__ import annotations

import json
import subprocess
import uuid

import pytest
from fastapi.testclient import TestClient

import app.agent.push_agent as agent
from app.db.database import SessionLocal
from app.db.models import IncidentDB, IncidentEventDB, RemediationActionDB
from app.main import app
from app.services import analysis_worker
from app.services.fix_planner import ROUTE_WITHOUT_SERVICE, failure_family, plan_fix
from app.services.incidents import NOT_PODS, ROUTES, another_thing
from tests.db_cleanup import purge_clusters
from tests.test_apps_that_never_start import NS, _ago
from tests.test_services_without_pods import (
    CRASHING,
    DENIED,
    pod,
    scan,  # noqa: F401  (the fixture)
    service,
    workload,
)

client = TestClient(app)
NO_SUCH_KIND = 'kubectl get httproutes failed: error: the server doesn\'t have a resource type "httproutes"'
FORBIDDEN = 'kubectl get ingresses failed: Error from server (Forbidden): ingresses.networking.k8s.io is forbidden: User "x" cannot list resource'


def _route(name, spec, created, ns, **meta):
    return {"metadata": {"name": name, "namespace": ns, "uid": f"route-{ns}-{name}", "creationTimestamp": _ago(created), **meta}, "spec": spec}


def ingress(*paths, name="shop", host="shop.example.com", created=3600, ns=NS, default=None, **meta):
    """Each path: (path, Service, port)."""
    def backend(svc, port):
        return {"service": {"name": svc, "port": {"name" if isinstance(port, str) else "number": port}}}

    spec = {"rules": [{**({"host": host} if host else {}), "http": {"paths": [{"path": p, "backend": backend(s, n)} for p, s, n in paths]}}]} if paths else {}
    return _route(name, {**spec, **({"defaultBackend": backend(*default)} if default else {})}, created, ns, **meta)


def http_route(*backends, name="shop", hostnames=("shop.example.com",), path="/", created=3600, ns=NS, parent="Gateway", **rule):
    spec = {
        "parentRefs": [{"kind": parent, "name": "main"}], "hostnames": list(hostnames),
        "rules": [{"matches": [{"path": {"type": "PathPrefix", "value": path}}], "backendRefs": [{"name": n, "port": p, **more} for n, p, more in backends], **rule}],
    }
    return _route(name, spec, created, ns)


@pytest.fixture
def routes(scan):  # noqa: F811
    """routes(Ingress=[…]): the route issues of a report, with one Service that works unless told otherwise."""
    def _routes(*pods, services=None, apps=(), after=0, **kinds):
        scan(*(pods or (pod(),)), services=[service()] if services is None else services, apps=apps, after=after, routes=kinds)
        return [i for i in scan.report["issues"] if i["status"] in ROUTES]

    _routes.scan = scan
    return _routes


def notes(routes):
    return routes.scan.report["not_checked"]


# ------------------------------------------------------------------------------------------------------- where it leads

def test_routes_that_lead_to_a_service_are_no_problem(routes):
    by_name = service("named")
    by_name["spec"]["ports"][0]["name"] = "http"
    assert routes(services=[service(), by_name], Ingress=[
        ingress(("/", "checkout", 80), ("/n", "named", "http")), ingress(name="plain", default=("checkout", 80)), ingress(name="empty"),
    ], HTTPRoute=[http_route(("checkout", 80, {}))], GRPCRoute=[]) == []
    assert routes.scan.report["issues"] == [] and notes(routes) == []


def test_a_service_that_doesnt_exist(routes):
    [issue] = routes(Ingress=[ingress(("/", "chekout", 80))])
    assert (issue["pod_name"], issue["namespace"], issue["status"], issue["owner_kind"], issue["owner_name"]) == ("shop", NS, "IngressWithoutService", "Ingress", "shop")
    assert issue["message"] == "shop.example.com/ leads to Service chekout, which doesn't exist. There is a Service checkout."
    assert (issue["last_reason"], issue["route"]) == ("its Service doesn't exist", {"reason": "service"})
    plan = plan_fix(issue)
    assert (plan["kind"], plan["action"], plan["automatic"], plan["command"]) == (ROUTE_WITHOUT_SERVICE, None, False, f"kubectl describe ingress shop -n {NS}")
    assert plan["problem"].startswith("Ingress shop sends requests to a Service that doesn't exist, so they get an error instead of an answer. shop.example.com/ leads")
    assert "create the Service" in plan["fix"]


def test_a_port_that_its_service_doesnt_have(routes):
    [issue] = routes(Ingress=[ingress(("/", "checkout", 81), ("/x", "checkout", "web"))])
    assert issue["message"] == (
        "shop.example.com/ leads to port 81 of Service checkout, which has no such port. It has 80. "
        "shop.example.com/x leads to port web of Service checkout, which has no such port. It has 80."
    )
    plan = plan_fix(issue)
    assert (issue["last_reason"], issue["route"]) == ("its Service has no such port", {"reason": "port"})
    assert "a port that its Service doesn't have" in plan["problem"] and "targetPort" in plan["fix"]
    [issue] = routes(services=[service(ports=())], HTTPRoute=[http_route(("checkout", 80, {}))])
    assert issue["message"].endswith("It has no ports.")


def test_what_else_the_message_says(routes):
    [issue] = routes(Ingress=[ingress(*((f"/{i}", "gone", 80) for i in range(5)), ("/fine", "checkout", 80))])
    assert issue["message"] == "shop.example.com/0, shop.example.com/1, shop.example.com/2 and 2 more lead to Service gone, which doesn't exist. The other addresses aren't affected."
    [issue] = routes(Ingress=[ingress(*((f"/{i}", f"gone-{i}", 80) for i in range(5)))])
    assert issue["message"].endswith("Service gone-2, which doesn't exist. 2 more like this.")
    [issue] = routes(Ingress=[ingress(("", "gone", 80), host="", default=("lost", 80))])
    assert issue["message"] == "/ (any host name) leads to Service gone, which doesn't exist. / (any other host name) leads to Service lost, which doesn't exist."
    [issue] = routes(services=[service(ns="payments")], Ingress=[ingress(("/", "checkout", 80))])
    assert issue["message"].endswith("A Service of that name is in namespace payments, but an Ingress only reaches those of its own namespace.")


def test_gateway_api_routes(routes):
    [issue] = routes(HTTPRoute=[http_route(("chekout", 80, {}), path="/pay", hostnames=("a.example.com", "*.b.example.com"))])
    assert (issue["status"], issue["owner_kind"]) == ("HTTPRouteWithoutService", "HTTPRoute")
    assert issue["message"].startswith("a.example.com/pay, *.b.example.com/pay lead to Service chekout, which doesn't exist.")
    assert plan_fix(issue)["command"] == f"kubectl describe httproute shop -n {NS}"
    # In another namespace, which it has to name.
    there = service(ns="payments")
    assert routes(services=[there], HTTPRoute=[http_route(("checkout", 80, {"namespace": "payments"}))]) == []
    [issue] = routes(services=[there], HTTPRoute=[http_route(("checkout", 80, {}), name="unnamed")])
    assert issue["message"].endswith("is in namespace payments, but the route has to name that namespace.")
    [issue] = routes(services=[there], HTTPRoute=[http_route(("gone", 80, {"namespace": "payments"}))])
    assert "Service gone in namespace payments, which doesn't exist" in issue["message"]
    grpc = _route("calls", {"rules": [{"matches": [{"method": {"service": "shop.Cart", "method": "Add"}}, {"method": {}}], "backendRefs": [{"name": "gone", "port": 80}]}]}, 3600, NS)
    [issue] = routes(GRPCRoute=[grpc])
    assert issue["status"] == "GRPCRouteWithoutService" and issue["message"].startswith("/shop.Cart/Add (any host name), / (any host name) lead to Service gone")


def test_part_of_the_requests(routes):
    """A route can share its requests between two versions of an app."""
    [issue] = routes(HTTPRoute=[http_route(("checkout", 80, {"weight": 9}), ("checkout-v2", 80, {"weight": 1}))])
    assert issue["message"].startswith("Part of the requests to shop.example.com/ go to Service checkout-v2, which doesn't exist.") and "other addresses" not in issue["message"]


def test_a_route_inside_a_service_mesh_has_no_address(routes):
    [issue] = routes(HTTPRoute=[http_route(("gone", 80, {}), parent="Service", hostnames=())])
    assert issue["message"] == "It sends requests to Service gone, which doesn't exist."


# --------------------------------------------------------------------------------------------------- what is no problem

@pytest.mark.parametrize("fine", [
    {"Ingress": [ingress(("/", "ssl-redirect", "use-annotation"))]},  # an AWS load balancer's action
    {"Ingress": [ingress(("/", "none", 80), annotations={"nginx.ingress.kubernetes.io/permanent-redirect": "https://new.example.com"})]},
    {"Ingress": [ingress(("/", "none", 80), annotations={"nginx.ingress.kubernetes.io/server-snippet": "return 301 https://m.example.com;"})]},
    {"Ingress": [ingress(("/", "none", 80), deletionTimestamp=_ago(5))]},
    {"Ingress": [_route("files", {"defaultBackend": {"resource": {"kind": "StorageBucket", "name": "x"}}}, 3600, NS)]},
    {"HTTPRoute": [http_route(("none", 80, {"weight": 0}))]},
    {"HTTPRoute": [http_route(("none", 80, {"group": "net.gke.io", "kind": "ServiceImport"}))]},
    {"HTTPRoute": [http_route(("none", 80, {"kind": "HTTPRoute"}))]},
    {"HTTPRoute": [http_route(("none", 80, {"group": "example.com"}))]},
    {"HTTPRoute": [http_route(filters=[{"type": "RequestRedirect"}])]},
])
def test_routes_that_need_no_service(routes, fine):
    assert routes(**fine) == [] and notes(routes) == []


def test_another_annotation_changes_nothing(routes):
    assert len(routes(Ingress=[ingress(("/", "none", 80), annotations={"nginx.ingress.kubernetes.io/ssl-redirect": "true", "x/configuration-snippet": "more_set_headers 'A: b';"})])) == 1


def test_services_that_choose_no_pods_exist_too(routes):
    """One for an address outside the cluster, one whose addresses somebody keeps by hand, and one being deleted."""
    gone = service("leaving")
    gone["metadata"]["deletionTimestamp"] = _ago(5)
    found = routes(services=[service("outside", selector={}, type="ExternalName", ports=()), service("by-hand", selector={}), gone], Ingress=[
        ingress(("/", "outside", 443), ("/h", "by-hand", 80), ("/l", "leaving", 80)),
    ])
    assert found == [] and notes(routes) == []


def test_the_apps_own_port_works_with_some_controllers(routes):
    """ingress-nginx also takes the port the app listens on, so this is no incident."""
    assert routes(Ingress=[ingress(("/", "checkout", 8080))]) == []
    assert notes(routes) == [
        f"Whether an Ingress reaches its Service ({NS}/shop): it names the port the app listens on (targetPort) instead of the Service's own. "
        "ingress-nginx accepts that, other controllers may not."
    ]
    assert routes(Ingress=[ingress(("/", "checkout", 8080), name=f"i{n}") for n in range(4)]) == []
    assert notes(routes)[0].startswith(f"Whether 4 Ingresses reach their Services ({NS}/i0, {NS}/i1, {NS}/i2, …): they name")
    assert len(routes(HTTPRoute=[http_route(("checkout", 8080, {}))])) == 1  # the Gateway API says that it is the Service's port


# ------------------------------------------------------------------------------------------------------- how long it took

def test_it_counts_after_five_minutes(routes):
    wrong = ingress(("/", "gone", 80), created=200)
    assert routes(Ingress=[wrong]) == []
    assert len(routes(Ingress=[wrong], after=101)) == 1
    assert routes(Ingress=[ingress(("/", "checkout", 80), created=200)]) == []


def test_an_old_route_gets_the_same_time_once_it_was_fine(routes):
    """Its Service was deleted just now, for example while an app is installed again."""
    way_in = [ingress(("/", "checkout", 80))]
    assert routes(Ingress=way_in) == [] and routes(services=[], Ingress=way_in) == []
    assert len(routes(services=[], Ingress=way_in, after=301)) == 1
    assert routes(Ingress=way_in) == [] and routes(services=[], Ingress=way_in) == []  # it was there again in between


def test_one_mistake_for_another_doesnt_close_the_incident(routes):
    assert len(routes(Ingress=[ingress(("/", "chekout", 80))])) == 1
    [issue] = routes(Ingress=[ingress(("/", "checkuot", 80))])
    assert "Service checkuot" in issue["message"]


def test_a_restarted_agent_doesnt_close_the_incident(routes, monkeypatch):
    assert len(routes(Ingress=[ingress(("/", "gone", 80))])) == 1
    monkeypatch.setattr(agent, "_ROUTES", {"lists": {}, "missing": {}, "since": {}, "uids": set()})
    assert len(routes(Ingress=[ingress(("/", "gone", 80))])) == 1


# ------------------------------------------------------------------------------------- one incident, which names the addresses

def test_a_service_without_pods_names_its_addresses(routes):
    way_in = [ingress(("/", "checkout", 80), ("/x", "other", 80)), ingress(("/", "checkout", 80), name="again")]
    assert routes(services=[service(selector={"app": "chekout"}), service("other")], apps=[workload()], Ingress=way_in) == []
    [issue] = routes.scan.report["issues"]
    assert (issue["status"], issue["addresses"]) == ("ServiceWithoutPods", ["shop.example.com/"])
    assert plan_fix(issue)["problem"].endswith("The address shop.example.com/ leads there.")


def test_only_the_addresses_of_the_port_that_is_missing(routes):
    two = service(ports=((80, "web"), (81, 8080)))
    two["spec"]["ports"][0]["name"] = "site"
    assert routes(services=[two], Ingress=[ingress(("/", "checkout", "site"), ("/ok", "checkout", 81))]) == []
    assert routes.scan.report["issues"][0]["addresses"] == ["shop.example.com/"]


def test_a_crashed_app_names_its_addresses(routes):
    way_in = ingress(*((f"/{i}", "checkout", 80) for i in range(25)))
    assert routes(pod(ready=False, state=CRASHING), Ingress=[way_in]) == []
    [issue] = routes.scan.report["issues"]
    assert issue["status"] == "CrashLoopBackOff" and len(issue["addresses"]) == agent.MAX_ADDRESSES
    assert plan_fix(issue)["problem"].endswith(
        " Service checkout has no ready pod now, so its callers get no answer. The addresses shop.example.com/0, shop.example.com/1, shop.example.com/2 and 17 more lead there."
    )
    assert routes(pod(ready=False, state=CRASHING), pod("checkout-2"), Ingress=[way_in]) == [] and "addresses" not in routes.scan.report["issues"][0]


def test_an_app_scaled_to_zero_stays_no_problem(routes):
    assert routes(pod("x", {"app": "x"}), apps=[workload(copies=0)], Ingress=[ingress(("/", "checkout", 80))]) == [] and routes.scan.report["issues"] == []


@pytest.mark.parametrize("addresses, says", [
    (["shop.example.com/"], " The address shop.example.com/ leads there."),
    (["a.example.com/", "/x (any host name)"], " The addresses a.example.com/, /x (any host name) lead there."),
    (["see <https://evil.example> now", "x y", 7, None, "a/" + "b" * 81], ""), ("shop.example.com/", ""), ([], ""), (None, ""),
])
def test_what_an_agent_says_about_addresses_is_checked(addresses, says):
    issue = {"pod_name": "checkout", "namespace": NS, "status": "ServiceWithoutPods", "service": {"reason": "labels"}, "message": "No pod."}
    assert plan_fix({**issue, "addresses": addresses})["problem"] == plan_fix(issue)["problem"] + says


def test_secrets_and_odd_characters_in_an_address(routes):
    [issue] = routes(Ingress=[ingress(("/hook?token=abcdef123456 \n<b>", "gone", 80))])
    assert "abcdef123456" not in issue["message"] and "\n" not in issue["message"]
    routes(pod(ready=False, state=CRASHING), Ingress=[ingress(("/hook?token=abcdef123456", "checkout", 80))])
    assert "abcdef123456" not in json.dumps(routes.scan.report)


# --------------------------------------------------------------------------------------------------------------- one name

def test_an_ingress_with_the_name_of_something_else_that_fails(routes):
    """An incident is known by its namespace and name, so the other problem says it."""
    twins = {"Ingress": [ingress(("/", "gone", 80))], "HTTPRoute": [http_route(("lost", 80, {}))]}
    [issue] = routes(**twins)
    assert issue["status"] == "IngressWithoutService"
    assert issue["also"] == "HTTPRoute shop has a problem too: shop.example.com/ leads to Service lost, which doesn't exist."
    assert plan_fix(issue)["problem"].endswith(issue["also"])
    assert routes(services=[service("shop", selector={"app": "nobody"})], apps=[workload()], **twins) == []
    [issue] = routes.scan.report["issues"]
    assert issue["status"] == "ServiceWithoutPods" and "Ingress shop has a problem too" in issue["also"] and "HTTPRoute shop has a problem too" in issue["also"]


# --------------------------------------------------------------------------------------------------------- what can't be read

def test_a_cluster_without_the_gateway_api(routes):
    missing = {"HTTPRoute": NO_SUCH_KIND, "GRPCRoute": NO_SUCH_KIND}

    def asked():
        return sum("routes.gateway" in args[1] for args in routes.scan.asked)

    assert routes(**missing) == [] and notes(routes) == [] and asked() == 2
    assert routes(**missing) == [] and asked() == 0  # not with every scan
    agent._ROUTES["missing"] = {kind: at - 601 for kind, at in agent._ROUTES["missing"].items()}
    assert len(routes(HTTPRoute=[http_route(("gone", 80, {}))], GRPCRoute=NO_SUCH_KIND)) == 1  # installed meanwhile


def test_an_older_chart_says_what_isnt_checked(routes):
    assert routes(Ingress=FORBIDDEN, HTTPRoute=[http_route(("gone", 80, {}))]) != []
    assert notes(routes) == ["Ingresses that point to a missing Service: the agent isn't allowed to read them. Upgrade its Helm release to this version's chart, or let its service account list them."]
    routes(Ingress=FORBIDDEN, HTTPRoute=FORBIDDEN, GRPCRoute=FORBIDDEN)
    assert notes(routes)[0].startswith("Ingresses, HTTPRoutes and GRPCRoutes that point to a missing Service: ")
    # Without the Services nothing can be said about what points to them.
    assert routes(services=DENIED, Ingress=[ingress(("/", "gone", 80))]) == []
    assert len(notes(routes)) == 1 and "Ingresses or routes that point to a missing Service" in notes(routes)[0]
    assert not any("ingresses" in args[1] for args in routes.scan.asked)


def test_a_list_that_fails_once_doesnt_close_the_incident(routes):
    wrong = [ingress(("/", "gone", 80))]
    assert len(routes(Ingress=wrong)) == 1
    assert len(routes(Ingress="no answer within 60 s")) == 1 and notes(routes) == []
    assert len(routes(services="no answer within 60 s", Ingress=wrong)) == 1


def test_lists_that_never_worked_are_named(routes):
    assert routes(services="no answer", Ingress=[ingress(("/", "gone", 80))]) == []
    assert notes(routes)[0].endswith("kubectl couldn't read the Services. The agent's log says why.")
    assert routes(Ingress="no answer") == [] and notes(routes) == ["Ingresses that point to a missing Service: kubectl couldn't read them. The agent's log says why."]


def test_the_error_itself_is_what_counts(monkeypatch):
    """An add-on of the cluster that doesn't answer fills kubectl's output before the error."""
    noise = 'E0102 10:00:00.123456    1234 memcache.go:287] "Unhandled Error" err="couldn\'t get resource list for metrics.k8s.io/v1beta1"\n' * 6

    def _run(said):
        def run(*args, **kwargs):
            raise subprocess.CalledProcessError(1, "kubectl", stderr=said)
        monkeypatch.setattr(agent.subprocess, "run", run)
        with pytest.raises(agent.ClusterUnreadable) as error:
            agent.run_kubectl_json(["get", "httproutes", "-A"])
        return str(error.value)

    assert _run(noise + 'error: the server doesn\'t have a resource type "httproutes"').endswith('failed: error: the server doesn\'t have a resource type "httproutes"')
    assert "memcache.go" in _run(noise) and _run("").endswith("exit status 1")


# ------------------------------------------------------------------------------------------------------------- the server

def test_from_the_report_to_the_incident_and_back(routes):
    data = client.post("/api/v1/clusters", json={"name": f"way-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid, headers = data["cluster_id"], {"X-Zelqora-Agent-Token": data["agent_token"]}

    def push():
        res = client.post("/api/v1/telemetry/push", json={**json.loads(json.dumps(routes.scan.report)), "cluster_id": cid}, headers=headers)
        assert res.status_code == 200, res.text
        with SessionLocal() as db:
            return sorted((i.issue_type, i.status) for i in db.query(IncidentDB).filter(IncidentDB.cluster_id == cid))

    def shown():
        return client.get(f"/api/v1/clusters/{cid}").json()["issues"][0]

    try:
        routes(Ingress=[ingress(("/", "chekout", 80), name="checkout")])
        assert push() == [("IngressWithoutService", "ACTIVE")]
        assert shown()["fix_plan"]["kind"] == ROUTE_WITHOUT_SERVICE and shown()["action_type"] is None and shown()["route"] == {"reason": "service"}
        with SessionLocal() as db:  # nothing is proposed for it
            assert db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).count() == 0

        # Then its Service, of the same name, leads nowhere: another thing, so another incident. It says both.
        for after in (0, 301):
            routes(services=[service(selector={"app": "x"})], apps=[workload()], after=after, Ingress=[ingress(("/", "checkout", 80), ("/b", "gone", 80), name="checkout")])
        assert push() == [("IngressWithoutService", "RESOLVED"), ("ServiceWithoutPods", "ACTIVE")]
        assert "The address shop.example.com/ leads there. Ingress checkout has a problem too: shop.example.com/b leads to Service gone" in shown()["root_cause"]
        with SessionLocal() as db:
            closed = db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cid, IncidentEventDB.event_type == "RESOLVED").one()
            assert closed.details == "Closed: the last report lists the Service of this name instead, which has its own incident."
        assert push() == [("IngressWithoutService", "RESOLVED"), ("ServiceWithoutPods", "ACTIVE")]  # once

        routes(Ingress=[ingress(("/", "checkout", 80), name="checkout")])
        assert push() == [("IngressWithoutService", "RESOLVED"), ("ServiceWithoutPods", "RESOLVED")]
    finally:
        with SessionLocal() as db:
            purge_clusters(db, cid)


def test_two_things_of_one_name():
    assert another_thing("ServiceWithoutPods", "IngressWithoutService") and another_thing("JobFailed", "HTTPRouteWithoutService")
    for same in (("ServiceWithoutPods", "ServiceWithoutPods"), ("CrashLoopBackOff", "ServiceWithoutPods"), ("KubeJobFailed", "JobFailed"), (None, "JobFailed"), ("OOMKilled", "Error")):
        assert not another_thing(*same)


def test_no_ai_model_is_asked_and_no_fix_family_is_shared():
    assert set(ROUTES) <= analysis_worker.NOT_ASKED and set(ROUTES) <= set(NOT_PODS)
    assert {failure_family(status) for status in ROUTES} == {"route"}


def test_a_name_that_isnt_one_stays_out_of_the_command():
    plan = plan_fix({"pod_name": "x; rm -rf /", "namespace": NS, "status": "IngressWithoutService", "route": "no facts"})
    assert plan["command"] == "kubectl get ingress -A" and "a Service that doesn't exist" in plan["problem"]
