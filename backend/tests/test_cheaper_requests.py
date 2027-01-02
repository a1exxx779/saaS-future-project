"""Growth item 2: lowering what an app asks for, from the Costs page (agent 1.29.0).

The agent names the apps that ask for much more than they use; an operator proposes the lower request, which always waits for
approval; the app is checked afterwards and the change undone when its pods don't get ready. The first tests run the real agent
against the small Kubernetes of test_lower_too_high_requests, and the real server.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import app.agent.push_agent as agent
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, IncidentMemoryDB, RemediationActionDB
from app.services.remediation_policy import upsert_cluster_policy
from tests.db_cleanup import ensure_orgs
from tests.test_lower_too_high_requests import NS, client, container, kube, node, world  # noqa: F401 (two are fixtures)
from tests.test_v5_item11_pull_requests import NS as GIT_NS
from tests.test_v5_item11_pull_requests import WEB, cluster, oom  # noqa: F401 (cluster is a fixture)
from tests.test_v5_light_cluster_list import _sign_in_as, _telemetry, org  # noqa: F401 (org is a fixture)

HPA = "horizontalpodautoscalers.autoscaling"


@pytest.fixture(autouse=True)
def room(request):
    """A node with room for a new copy next to the old ones."""
    if "kube" in request.fixturenames:
        request.getfixturevalue("kube").nodes = [node("n1", cpu="16", memory="64Gi")]


def measure(kube, seconds=600):  # noqa: F811
    """Scans every 5 minutes for that long, and the last report's answer."""
    report = kube.scan()
    for _ in range(seconds // 300):
        report = kube.scan(300)
    return report["cheaper_requests"]


@pytest.fixture
def quick(monkeypatch):
    """10 minutes of measuring are enough."""
    monkeypatch.setenv("COST_MEASURED_SECONDS", "600")


def also_listed(kube, monkeypatch, **more):  # noqa: F811
    """The small Kubernetes with more kinds of things, or with other ones."""
    usual = kube.lists
    monkeypatch.setattr(kube, "lists", lambda: {**usual(), **{k.replace("hpas", HPA): v for k, v in more.items()}})


def autoscaler(name="big", kind="Deployment", metrics=(), **spec):
    return {"metadata": {"name": "hpa", "namespace": NS}, "spec": {"scaleTargetRef": {"kind": kind, "name": name}, **({"metrics": list(metrics)} if metrics is not None else {}), **spec}}


def by(resource, kind="Utilization", of="resource"):
    return {"type": of, of: {"name": resource, "target": {"type": kind}}}


# ------------------------------------------------------------------------------------------------ what the agent names


def test_an_app_is_named_once_it_was_measured_for_a_day(kube):  # noqa: F811
    kube.deploy("big", container(cpu="2", memory="4Gi"), replicas=3)
    almost = measure(kube, 23 * 3600)
    assert almost["apps"] == [] and almost["measuring"] == 1 and almost["longest_seconds"] == 23 * 3600 and almost["needs_seconds"] == 86400
    (app,) = measure(kube, 3600)["apps"]
    assert app == {
        "namespace": NS, "kind": "Deployment", "name": "big", "container": "app", "pod_name": kube.apps["big"]["pods"][0]["metadata"]["name"],
        "copies": 3, "measured_seconds": 86400, "asked": {"cpu": 2.0, "memory": 4096}, "used": {"cpu": 0.003, "memory": 40},
        "lower_to": {"cpu": 0.1, "memory": 128}, "saves": {"cpu": 5.7, "memory": 3 * (4096 - 128)},
    }


def test_time_without_a_measurement_does_not_count(kube, quick):  # noqa: F811
    kube.deploy("big", container(cpu="2"))
    kube.scan()
    kube.metrics = None
    kube.scan(300)
    kube.scan(3600)
    kube.metrics = {"app": ("3m", "40Mi")}
    assert kube.scan(1)["cheaper_requests"]["longest_seconds"] == 0, "an hour passed, and nothing was measured in it"
    assert measure(kube, 300)["apps"] == []
    assert len(measure(kube, 300)["apps"]) == 1


def test_a_day_stays_measured_when_the_next_window_begins(kube):  # noqa: F811
    kube.deploy("big", container(cpu="2"), replicas=1)
    measure(kube, 24 * 3600)
    for hours in range(1, 50):
        answer = measure(kube, 3600)
        assert len(answer["apps"]) == 1 and 24 <= answer["apps"][0]["measured_seconds"] / 3600 <= 48.1, hours


@pytest.mark.parametrize("asks, uses, lower_to", [
    (dict(cpu="1", memory="1Gi"), ("300m", "400Mi"), dict(cpu=0.45, memory=608)),  # half as much again, rounded up
    (dict(cpu="1", memory="1Gi"), ("490m", "400Mi"), dict(cpu=0.74, memory=608)),
    (dict(cpu="1", memory="1Gi"), ("500m", "400Mi"), dict(memory=608)),  # uses half of it: that is no waste
    (dict(cpu="1", memory="1Gi"), ("500m", "512Mi"), None),
    (dict(cpu="2", memory="128Mi"), ("0m", "0Mi"), dict(cpu=0.1)),  # never below 100m and 128 MiB
    (dict(cpu="140m", memory="180Mi"), ("1m", "1Mi"), None),  # 80m and 104 MiB over both copies: not worth replacing them
    (dict(cpu="150m", memory="192Mi"), ("1m", "1Mi"), dict(cpu=0.1, memory=128)),
    ({}, ("1m", "1Mi"), None),  # asks for nothing
])
def test_how_much_is_enough(kube, quick, asks, uses, lower_to):  # noqa: F811
    kube.metrics["app"] = uses
    kube.deploy("big", container(**asks))
    apps = measure(kube)["apps"]
    assert [a["lower_to"] for a in apps] == ([lower_to] if lower_to else [])
    assert all(a["asked"].keys() == a["used"].keys() == a["saves"].keys() == a["lower_to"].keys() for a in apps)


def test_the_most_it_ever_used_counts(kube, quick):  # noqa: F811
    kube.metrics["app"] = ("900m", "40Mi")
    kube.deploy("big", container(cpu="1"))
    kube.scan()
    kube.metrics["app"] = ("1m", "40Mi")
    assert measure(kube)["apps"] == []


def _while_one_starts(kube):  # noqa: F811
    kube.apps["big"]["pods"][0]["status"]["conditions"][0]["status"] = "False"


def _while_it_is_updated(kube):  # noqa: F811
    meta = kube.apps["big"]["pods"][0]["metadata"]
    meta["labels"]["pod-template-hash"], meta["ownerReferences"][0]["name"] = "other", "big-other"


def _while_one_ends(kube):  # noqa: F811
    kube.apps["big"]["pods"][0]["metadata"]["deletionTimestamp"] = "2027-01-02T10:00:00Z"


def _in_a_system_namespace(kube):  # noqa: F811
    for key in list(agent._USED):
        agent._USED[("kube-system", *key[1:])] = agent._USED.pop(key)
    for pod in kube.apps["big"]["pods"]:
        pod["metadata"]["namespace"] = "kube-system"
    agent._APP_SETTINGS["apps"][("kube-system", "deployment", "big")] = ("", set())


@pytest.mark.parametrize("change", [_while_one_starts, _while_it_is_updated, _while_one_ends, _in_a_system_namespace])
def test_an_app_that_changes_or_belongs_to_the_cluster_is_not_named(kube, quick, change):  # noqa: F811
    kube.deploy("big", container(cpu="2"))
    assert len(measure(kube)["apps"]) == 1
    change(kube)
    answer = kube.scan(1)["cheaper_requests"]
    assert answer["apps"] == [] and answer["measuring"] == 0


def test_other_kinds_are_not_named(kube, quick):  # noqa: F811
    kube.deploy("big", container(cpu="2"), kind="DaemonSet")
    answer = measure(kube)
    assert answer["apps"] == [] and answer["why"] == ""


def test_what_a_start_needs_is_not_counted_as_saved(kube, quick):  # noqa: F811
    first = {"name": "migrate", "image": "x", "resources": {"requests": {"cpu": "2"}}}
    kube.deploy("big", container(cpu="2", memory="2Gi"), initContainers=[first])
    (app,) = measure(kube)["apps"]
    assert app["lower_to"] == {"memory": 128}, "a node must keep 2 CPUs free for the start anyway"


def test_containers_of_one_pod_are_named_one_by_one(kube, quick):  # noqa: F811
    kube.metrics["side"] = ("400m", "10Mi")
    kube.deploy("big", container(cpu="1"), container("side", cpu="1"), replicas=1)
    found = {a["container"]: (a["lower_to"], a["saves"]) for a in measure(kube)["apps"]}
    assert found == {"app": ({"cpu": 0.1}, {"cpu": 0.9}), "side": ({"cpu": 0.6}, {"cpu": 0.4})}


@pytest.mark.parametrize("hpa, lower_to", [
    (autoscaler(metrics=[by("cpu")]), {"memory": 128}),
    (autoscaler(metrics=[by("memory")]), {"cpu": 0.1}),
    (autoscaler(metrics=[by("cpu", of="containerResource")]), {"memory": 128}),
    (autoscaler(metrics=[by("cpu"), by("memory")]), None),
    (autoscaler(metrics=None, targetCPUUtilizationPercentage=80), None),  # autoscaling/v1 says only a part
    (autoscaler(metrics=[by("cpu", "AverageValue")]), {"cpu": 0.1, "memory": 128}),  # an amount, not a share of the request
    (autoscaler(metrics=[{"type": "External", "external": {"metric": {"name": "queue"}}}]), {"cpu": 0.1, "memory": 128}),
    (autoscaler(name="other", metrics=[by("cpu")]), {"cpu": 0.1, "memory": 128}),
    (autoscaler(kind="StatefulSet", metrics=[by("cpu")]), {"cpu": 0.1, "memory": 128}),
])
def test_a_request_an_autoscaler_works_with_stays(kube, quick, monkeypatch, hpa, lower_to):  # noqa: F811
    also_listed(kube, monkeypatch, hpas=[hpa])
    kube.deploy("big", container(cpu="2", memory="2Gi"))
    answer = measure(kube)
    assert [a["lower_to"] for a in answer["apps"]] == ([lower_to] if lower_to else [])
    assert answer["left_out"] == ([] if lower_to else [{"namespace": NS, "name": "big", "why": "autoscaler"}])


@pytest.mark.parametrize("why, kind, meta, spec", [
    ("operator", "StatefulSet", {"ownerReferences": [{"kind": "Postgresql", "name": "db", "controller": True}]}, {}),
    ("on_delete", "StatefulSet", {}, {"updateStrategy": {"type": "OnDelete"}}),
    ("paused", "Deployment", {}, {"paused": True}),
])
def test_an_app_something_else_decides_about_is_left_out(kube, quick, monkeypatch, why, kind, meta, spec):  # noqa: F811
    usual = kube._workload
    monkeypatch.setattr(kube, "_workload", lambda name: {**(w := usual(name)), "metadata": {**w["metadata"], **meta}, "spec": {**w["spec"], **spec}})
    kube.deploy("big", container(cpu="2"), kind=kind)
    answer = measure(kube)
    assert answer["apps"] == [] and answer["left_out"] == [{"namespace": NS, "name": "big", "why": why}]


def test_the_vertical_autoscaler_sets_requests_itself(kube, quick):  # noqa: F811
    kube.deploy("big", container(cpu="2"))
    for pod in kube.apps["big"]["pods"]:
        pod["metadata"]["annotations"] = {"vpaUpdates": "Pod resources updated"}
    assert measure(kube)["left_out"] == [{"namespace": NS, "name": "big", "why": "vpa"}]


@pytest.mark.parametrize("error, why", [
    ('Error from server (Forbidden): horizontalpodautoscalers.autoscaling is forbidden: User "x" cannot list', "not_allowed"),
    ("Unable to connect to the server: EOF", "unreadable"),
])
def test_without_the_autoscalers_no_app_is_named(kube, quick, monkeypatch, error, why):  # noqa: F811
    answer_as_usual, asked = type(kube).__call__, []

    def call(self, cmd, *args, **kwargs):
        if cmd[1:3] == ["get", HPA]:
            asked.append(cmd)
            raise agent.subprocess.CalledProcessError(1, cmd, stderr=error)
        return answer_as_usual(self, cmd, *args, **kwargs)

    monkeypatch.setattr(type(kube), "__call__", call)
    kube.deploy("big", container(cpu="2"))
    answer = measure(kube)
    assert answer["apps"] == [] and answer["why"] == why
    kube.scan(60)
    assert len(asked) == 1, "asked again only after a few minutes"
    kube.scan(300)
    assert len(asked) == 2


def test_an_autoscaler_made_later_is_seen_within_minutes(kube, quick, monkeypatch):  # noqa: F811
    kube.deploy("big", container(cpu="2"))
    assert len(measure(kube)["apps"]) == 1
    also_listed(kube, monkeypatch, hpas=[autoscaler(metrics=[by("cpu")])])
    assert kube.scan(300)["cheaper_requests"]["apps"] == []


def test_without_metrics_it_says_so(kube):  # noqa: F811
    kube.metrics = None
    kube.deploy("big", container(cpu="2"))
    assert measure(kube)["why"] == "no_metrics"


# ----------------------------------------------------------------------------------------- from the page to the cluster


def costs():
    from app.core.cache import response_cache

    response_cache.clear()
    res = client.get("/api/v1/cost-radar")
    assert res.status_code == 200, res.text
    return res.json()


def ask(row, **other):
    return client.post("/api/v1/cost-radar/lower-request", json={**{k: row[k] for k in ("cluster_id", "namespace", "kind", "name", "container")}, **other})


@pytest.fixture
def shop(world, quick):  # noqa: F811
    """A cluster with an app that asks for far too much, measured for long enough."""
    def deploy(kind="Deployment", limits=None):
        world.kube.deploy("big", container(cpu="2", memory="4Gi", limits=limits), kind=kind)
        for _ in range(3):
            world.push(300)

    def row(**_):
        return next((a for a in costs()["apps"] if a["cluster_id"] == world.id), None)

    def notes():
        return next((n["texts"] for n in costs()["apps_notes"] if n["cluster_id"] == world.id), [])

    world.deploy, world.row, world.notes = deploy, row, notes
    return world


@pytest.mark.parametrize("kind", ["Deployment", "StatefulSet"])
def test_a_request_is_lowered_from_the_costs_page(shop, kind):
    shop.rules("auto")  # other fixes would run by themselves
    shop.deploy(kind)
    row = shop.row()
    assert (row["namespace"], row["kind"], row["name"], row["container"], row["copies"]) == (NS, kind, "big", "app", 2)
    assert row["asked"] == {"cpu": 2.0, "memory": 4096} and row["lower_to"] == {"cpu": 0.1, "memory": 128} and row["fix"] is None and row["cannot"] is None
    assert row["monthly_saving_usd"] == pytest.approx(3.8 * 29 + 7936 / 1024 * 3.9, abs=0.01), "over both copies, at Azure's list prices"

    asked = ask(row)
    assert asked.status_code == 200 and asked.json()["status"] == "PENDING_APPROVAL", asked.text
    assert ask(row).json() == asked.json(), "asked twice, it is the same one"
    (shown,) = shop.fixes()
    assert shown["for_costs"] and shown["incident_id"] is None
    assert shown["reason"] == (
        "To lower costs: in the 10 minutes it was measured, container 'app' used at most 3m CPU and 40 MiB of memory of the 2 CPUs and 4 GiB of memory "
        "that each copy asks for. Estimated saving: $140.42 a month, once the cluster needs fewer or smaller nodes."
    )
    assert shown["preview"]["change"] == (
        "Lowers what container 'app' of big in shop asks for, from 2 CPUs and 4 GiB of memory to 100m CPU and 128 MiB of memory, then replaces its pods one at "
        "a time. Its limits stay as they are."
    )
    plan = shown["rollback_plan"]
    assert plan["reversible"] == "yes" and "rollout undo" in plan["on_failure"]
    told = " ".join([plan["on_failure"], plan["watch"], plan["undo"], *plan["caveats"]])
    assert "incident" not in told and "no node can run it" not in told and "It was measured for 10 minutes." in told
    assert shop.row()["fix"] == {
        "action_id": shown["action_id"], "action_type": "lower_requests", "status": "PENDING_APPROVAL", "for_costs": True, "open": True, "rolled_back": False,
        "details": None, "completed_at": None, "newer_than_report": False,
    }

    answer = shop.push()
    assert answer["pending_actions"] == [] and shop.kube.changes == [], "nothing runs before somebody approved it"
    assert shop.dry_run(answer)["status"] == "PASSED"
    report = shop.run(shop.approve(shown["action_id"]))
    assert report["status"] == "COMPLETED" and report["verified"], report
    assert report["executed_command"] == f"kubectl set resources {kind.lower()}/big -n shop -c app --requests=cpu=100m,memory=128Mi" == shown["proposed_command"]
    pods = shop.kube.apps["big"]["pods"]
    assert len(pods) == 2 and all(p["spec"]["containers"][0]["resources"]["requests"] == {"cpu": "100m", "memory": "128Mi"} for p in pods)
    done = shop.row()["fix"]
    assert (done["status"], done["open"], done["newer_than_report"]) == ("COMPLETED", False, True), "the last report still has the old request"
    shop.push()
    assert shop.row() is None and shop.fixes()[0]["status"] == "COMPLETED"


def test_it_is_undone_when_the_app_does_not_get_ready(shop):
    shop.deploy()
    action_id = ask(shop.row()).json()["action_id"]
    task = shop.approve(action_id)
    shop.kube.new_pods_start = False
    report = shop.run(task)
    assert (report["status"], report["rolled_back"]) == ("FAILED", True)
    template = shop.kube.apps["big"]["templates"][-1]
    assert template["spec"]["containers"][0]["resources"]["requests"] == {"cpu": "2", "memory": "4Gi"}
    shop.kube.new_pods_start = True
    shop.kube.deploy("big", container(cpu="2", memory="4Gi"))
    for _ in range(2):
        shop.push(300)
    fix = shop.row()["fix"]
    assert (fix["status"], fix["rolled_back"], fix["open"]) == ("FAILED", True, False) and "didn't become ready" in fix["details"]


def test_the_browser_only_says_which_app(shop):
    shop.deploy()
    assert ask(shop.row(), lower_to={"cpu": 0.001}, target_size="app:cpu=1m").status_code == 200
    assert shop.fixes()[0]["proposed_command"].endswith("--requests=cpu=100m,memory=128Mi")


@pytest.mark.parametrize("other", [{"name": "small"}, {"namespace": "prod"}, {"container": "side"}, {"kind": "StatefulSet"}, {"kind": "DaemonSet"}])
def test_only_what_the_last_report_names(shop, other):
    shop.deploy()
    refused = ask(shop.row(), **other)
    assert refused.status_code == 409 and "doesn't say any more" in refused.json()["detail"] and shop.fixes() == []


def test_a_cluster_of_somebody_else_does_not_exist(shop):
    shop.deploy()
    row = shop.row()
    from app.main import app

    before = dict(app.dependency_overrides)
    with SessionLocal() as db:
        ensure_orgs(db, "org-somebody-else")
        db.commit()
    try:
        _sign_in_as("org-somebody-else", "admin")
        assert ask(row).status_code == 404 and all(a["cluster_id"] != shop.id for a in costs()["apps"])
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(before)
    assert shop.fixes() == []


def test_a_viewer_sees_it_and_cannot_propose_it(shop):
    from app.main import app

    shop.deploy()
    with SessionLocal() as db:
        org_id = db.get(ClusterDB, shop.id).org_id
    before = dict(app.dependency_overrides)
    try:
        _sign_in_as(org_id)
        row = shop.row()
        assert row and ask(row).status_code == 403
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(before)
    assert shop.fixes() == []


def _rules(shop, **values):
    with SessionLocal() as db:
        org_id = db.get(ClusterDB, shop.id).org_id
        upsert_cluster_policy(db, shop.id, org_id, **{"mode": "approve", "allowed_actions": ["*"], "allowed_namespaces": ["*"], "max_actions_per_hour": 100, **values})


@pytest.mark.parametrize("rules, says", [
    ({"mode": "off"}, "rules allow no fixes"),
    ({"allowed_actions": ["restart"]}, "don't allow this kind of fix"),
    ({"allowed_namespaces": ["prod"]}, "don't allow fixes in the namespace 'shop'"),
])
def test_the_clusters_rules_hold(shop, rules, says):
    shop.deploy()
    _rules(shop, **rules)
    refused = ask(shop.row())
    assert refused.status_code == 409 and says in refused.json()["detail"] and shop.fixes() == []


def test_a_read_only_agent_is_said_before_anybody_tries(shop, monkeypatch):
    monkeypatch.setenv("RBAC_PROFILE", "readonly")
    shop.deploy()
    assert "installed read-only" in shop.row()["cannot"]
    assert ask(shop.row()).status_code == 409 and shop.fixes() == []


def test_one_fix_of_an_app_at_a_time(shop):
    shop.deploy()
    pod = shop.kube.apps["big"]["pods"][0]["metadata"]["name"]
    _rules(shop)
    with SessionLocal() as db:
        db.get(ClusterDB, shop.id).is_mock = False
        db.commit()
    assert client.post(f"/api/v1/clusters/{shop.id}/self-heal", params={"pod_name": pod, "namespace": NS, "action": "restart"}).json()["status"] == "PENDING_APPROVAL"
    refused = ask(shop.row())
    assert refused.status_code == 409 and refused.json()["detail"] == "Another fix of this app isn't finished yet: Restart. See the Approvals page."
    assert shop.row()["fix"]["action_type"] == "restart" and [f["action_type"] for f in shop.fixes()] == ["restart"]


# ----------------------------------------------------------------------------------- when the app itself has a problem


def _crash(shop):
    shop.kube.new_pods_start = False
    for pod in shop.kube.apps["big"]["pods"]:
        pod["status"]["conditions"][0]["status"] = "False"
        pod["status"]["containerStatuses"] = [{
            "name": "app", "ready": False, "restartCount": 5, "state": {"waiting": {"reason": "CrashLoopBackOff"}},
            "lastState": {"terminated": {"reason": "OOMKilled", "exitCode": 137}},
        }]


def test_an_app_with_a_problem_does_not_get_less(shop):
    shop.deploy(limits={"memory": "4Gi"})
    row = shop.row()
    action_id = ask(row).json()["action_id"]
    _crash(shop)
    shop.push()
    (waited,) = [f for f in shop.fixes() if f["action_id"] == action_id]
    assert waited["status"] == "EXPIRED" and waited["verification_details"].startswith("Not run: the app has a problem now")
    # It no longer stands in the way of the fix for that problem.
    shop.push()
    assert [f["action_type"] for f in shop.fixes(status="PENDING_APPROVAL")] == ["scale_memory"]
    assert shop.row() is None and ask(row).status_code == 409


def test_an_open_incident_keeps_it_from_being_proposed(shop):
    shop.deploy()
    with SessionLocal() as db:
        db.add(IncidentDB(id="inc-growth2", cluster_id=shop.id, org_id=db.get(ClusterDB, shop.id).org_id, cluster_name="c", issue_type="CrashLoopBackOff",
                          pod_name=shop.kube.apps["big"]["pods"][1]["metadata"]["name"], namespace=NS, owner_kind="Deployment", owner_name="big",
                          status="ACTIVE", created_at=datetime.now(timezone.utc)))
        db.commit()
    refused = ask(shop.row())
    assert refused.status_code == 409 and "open incident" in refused.json()["detail"] and shop.fixes() == []


def test_a_rejected_one_says_nothing_about_an_app_that_cannot_start(shop, monkeypatch):
    monkeypatch.setenv("USAGE_MEASURED_SECONDS", "300")
    shop.deploy()
    client.post(f"/api/v1/remediations/{ask(shop.row()).json()['action_id']}/reject")
    assert shop.row()["fix"]["status"] == "REJECTED"
    with SessionLocal() as db:  # also when it isn't known which version was rejected
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == shop.id).update({"target_revision": None})
        db.commit()
    shop.kube.deploy("big", container(cpu="64", memory="64Mi"))
    shop.push()
    shop.push()
    assert [(f["action_type"], f["for_costs"]) for f in shop.fixes(status="PENDING_APPROVAL")] == [("lower_requests", False)]


def test_no_incident_owns_it_and_nothing_is_learned_from_it(shop):
    shop.deploy()
    earlier = datetime.now(timezone.utc) - timedelta(minutes=6)  # a fix this soon after it usually belongs to it
    with SessionLocal() as db:
        org_id = db.get(ClusterDB, shop.id).org_id
        db.add(IncidentDB(id="inc-growth2-old", cluster_id=shop.id, org_id=org_id, cluster_name="c", issue_type="CrashLoopBackOff", namespace=NS, status="RESOLVED",
                          pod_name=shop.kube.apps["big"]["pods"][0]["metadata"]["name"], owner_kind="Deployment", owner_name="big",
                          created_at=earlier, resolved_at=earlier + timedelta(minutes=4)))
        db.commit()
        learned = db.query(IncidentMemoryDB).count()
    shop.run(shop.approve(ask(shop.row()).json()["action_id"]))
    (done,) = shop.fixes()
    assert done["status"] == "COMPLETED" and "CrashLoopBackOff" not in done["verification_details"]
    listed = next(i for i in client.get("/api/v1/incidents", params={"fixes": "true"}).json() if i["id"] == "inc-growth2-old")
    assert listed["latest_fix"] is None
    assert client.get("/api/v1/incidents/inc-growth2-old").json()["fixes"] == []
    with SessionLocal() as db:
        assert db.query(IncidentMemoryDB).count() == learned


def test_a_problem_soon_after_is_said_with_the_fix(shop, monkeypatch):
    monkeypatch.setenv("REGRESSION_GRACE_SECONDS", "5")
    shop.deploy()
    shop.run(shop.approve(ask(shop.row()).json()["action_id"]))
    with SessionLocal() as db:
        act = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == shop.id).one()
        act.completed_at = datetime.now(timezone.utc) - timedelta(minutes=3)
        db.commit()
    _crash(shop)
    shop.push()
    (fix,) = [f for f in shop.fixes() if f["for_costs"]]
    assert fix["status"] == "REGRESSED" and "The app asks for less, and has a problem since: pod big-" in fix["verification_details"]


def test_it_expires_with_words_of_its_own(shop):
    shop.deploy()
    ask(shop.row())
    with SessionLocal() as db:
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == shop.id).update({"queued_at": datetime.now(timezone.utc) - timedelta(hours=25)})
        db.commit()
    shop.push()
    assert shop.fixes()[0]["verification_details"] == (
        "Not run: it waited more than 24 hours for approval. If the app still asks for too much, propose it again on the Costs page."
    )
    ask(shop.row())
    shop.kube.deploy("big", container(cpu="2", memory="5Gi"))
    shop.push()
    assert shop.fixes(status="EXPIRED")[0]["verification_details"].endswith("If the app still asks for too much, propose it again on the Costs page.")


# ------------------------------------------------------------------------------------------- what isn't known, and why


def _named(**other):
    return {"namespace": "shop", "kind": "Deployment", "name": "api", "container": "app", "pod_name": "api-7c9d8f6b5-bbbbb", "copies": 2, "measured_seconds": 90000,
            "asked": {"cpu": 2}, "used": {"cpu": 0.1}, "lower_to": {"cpu": 0.15}, "saves": {"cpu": 3.7}, **other}


def _report(apps=(), **other):
    return {"needs_seconds": 86400, "longest_seconds": 90000, "measuring": 0, "why": "", "left_out": [], "apps": list(apps), **other}


def _add(org, telemetry, name=None, **columns):  # noqa: F811
    """A cluster with this report, and somebody who may propose fixes."""
    cid = org(telemetry, name=name)
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.id == cid).update(columns or {"name": name or cid})
        db.commit()
    _sign_in_as(org.org_id, "operator")
    return cid


@pytest.mark.parametrize("telemetry, columns, says", [
    ({}, {}, "Its agent is 1.11.0. From 1.29.0 on, the agent names the apps."),
    ({"cheaper_requests": "x"}, {}, "Its agent is 1.11.0."),
    ({"cheaper_requests": _report([_named()])}, {"last_telemetry_pushed_at": datetime.now(timezone.utc) - timedelta(minutes=2)}, "It doesn't report now"),
    ({"cheaper_requests": _report([_named()])}, {"connection_mode": "direct", "kubeconfig_content": "x"}, "connected with a kubeconfig"),
    ({"cheaper_requests": _report(why="no_metrics")}, {}, "Install metrics-server there."),
    ({"cheaper_requests": _report(why="not_allowed")}, {}, "isn't allowed to read autoscalers"),
    ({"cheaper_requests": _report(why="unreadable")}, {}, "The agent's log says why."),
])
def test_a_cluster_whose_apps_cannot_be_named_says_why(org, telemetry, columns, says):  # noqa: F811
    cid = _add(org, {**_telemetry(), **telemetry}, "prod", **columns)
    report = costs()
    assert report["apps"] == [] and report["apps_checked"] == 0
    (note,) = report["apps_notes"]
    assert note["cluster_name"] == "prod" and len(note["texts"]) == 1 and says in note["texts"][0]
    refused = ask({**_named(), "cluster_id": cid})
    assert refused.status_code == 409 and says in refused.json()["detail"]


@pytest.mark.parametrize("reported, checked, says", [
    (_report(), 1, []),
    (_report(longest_seconds=5 * 3600 + 60), 0, ["Its agent has measured for 5 hours so far. An app is named once it was measured for 24 hours."]),
    (_report(longest_seconds=0), 0, ["Its agent has just begun to measure. An app is named once it was measured for 24 hours."]),
    (_report(measuring=1), 1, ["1 more app looks like it, but was measured for less than 24 hours."]),
    (_report(measuring=3), 1, ["3 more apps look like it, but were measured for less than 24 hours."]),
    (_report(left_out=[{"namespace": "a", "name": "x", "why": "autoscaler"}, {"namespace": "a", "name": "y", "why": "autoscaler"}, {"namespace": "b", "name": "z", "why": "operator"}, 7]), 1,
     ["Left out, because its autoscaler counts copies in percent of the request: a/x, a/y.",
      "Left out, because another program in the cluster manages it and would put the request back: b/z."]),
    (_report(needs_seconds="x", longest_seconds=None, measuring=-1, left_out=3, apps="x"), 0, ["Its agent has just begun to measure. An app is named once it was measured for 24 hours."]),
])
def test_what_a_report_leaves_open_is_said(org, reported, checked, says):  # noqa: F811
    org({**_telemetry(), "agent_version": "1.29.0", "cheaper_requests": reported})
    report = costs()
    assert report["apps_checked"] == checked and [n["texts"] for n in report["apps_notes"]] == ([says] if says else [])


@pytest.mark.parametrize("entry", [
    None, [], {}, _named(name="api; rm -rf /"), _named(namespace="-n"), _named(container="a:b"), _named(container="App"), _named(kind="DaemonSet"), _named(kind=["Deployment"]),
    _named(pod_name=None), _named(copies=0), _named(copies=True), _named(measured_seconds="1 day"), _named(asked={}), _named(lower_to={}), _named(lower_to={"cpu": 3}),
    _named(lower_to={"cpu": 0.1}), _named(lower_to={"cpu": "0.15"}), _named(lower_to={"cpu": float("nan")}), _named(saves={"cpu": 0}), _named(saves={"memory": 4}),
    _named(used={"cpu": 0.0}, lower_to={"cpu": 0.0001}),
], ids=repr)
def test_an_entry_that_makes_no_sense_is_ignored(org, entry):  # noqa: F811
    org({**_telemetry(), "cheaper_requests": _report([entry, _named(name="web", pod_name="web-6d9f7c8b5-aaaaa")])})
    assert [a["name"] for a in costs()["apps"]] == ["web"]


def test_the_most_expensive_app_comes_first_at_its_own_providers_price(org):  # noqa: F811
    org({**_telemetry(), "cheaper_requests": _report([_named(), _named(name="web", saves={"cpu": 1})])}, name="aws")
    _add(org, {**_telemetry(), "cheaper_requests": _report([_named(name="db", kind="StatefulSet", pod_name="db-0", saves={"cpu": 3.7})])}, "az", provider="Azure AKS")
    report = costs()
    assert [(a["name"], a["monthly_saving_usd"]) for a in report["apps"]] == [("api", 116.55), ("db", 107.3), ("web", 31.5)]
    assert report["total_monthly_waste_usd"] == 0 and report["apps_checked"] == 2, "a part of the same idle cost, so it isn't added to it"


def test_demo_data_says_nothing_about_agents(org):  # noqa: F811
    _add(org, _telemetry(), is_mock=True, last_telemetry_pushed_at=None)
    report = costs()
    assert (report["apps"], report["apps_notes"], report["apps_checked"]) == ([], [], 0)


# -------------------------------------------------------------------------------------------------------- through Git


TOO_MUCH = {"k8s/web.yaml": WEB.replace("limits:\n              memory: 256Mi", "requests:\n              cpu: 2\n              memory: 128Mi")}
IN_GIT = {"namespace": GIT_NS, "kind": "Deployment", "name": "web", "container": "app", "pod_name": "web-7d9f8b6c5d-aaaaa", "copies": 2, "measured_seconds": 90000,
          "asked": {"cpu": 2}, "used": {"cpu": 0.1}, "lower_to": {"cpu": 0.15}, "saves": {"cpu": 3.7}}


@pytest.fixture
def git(cluster):  # noqa: F811
    """A cost fix on a cluster whose repository takes pull requests."""
    cluster.push()
    with SessionLocal() as db:
        row = db.get(ClusterDB, cluster.id)
        row.connection_mode = "agent-push"
        row.raw_telemetry_json = json.dumps({**json.loads(row.raw_telemetry_json), "cheaper_requests": _report([IN_GIT])})
        db.commit()
    cluster.files.clear()
    cluster.files.update(TOO_MUCH)
    asked = ask({**IN_GIT, "cluster_id": cluster.id})
    assert asked.status_code == 200, asked.text
    return cluster


def test_it_goes_to_git_with_its_own_reason(git):
    shown, _ = git.send()
    assert shown["title"] == "Lower what web asks for to 150m CPU" and [(line["kind"], line["text"].strip()) for line in shown["files"][0]["lines"] if line["kind"] in ("added", "removed")] == [
        ("removed", "cpu: 2"), ("added", "cpu: 150m")]
    assert "**Why:** Container `app` asks for much more than it uses. What it doesn't use is paid for all the same." in shown["body"]
    assert "can't start" not in shown["body"] and git.fix().status == "PULL_REQUEST"


@pytest.mark.parametrize("fails", [False, True])
def test_it_ends_when_the_change_runs(git, fails):
    # The crash gets a fix of its own, so this one is told apart by its id.
    action_id, crash = git.fix().id, oom(pod="web-5f9f8b6c5d-ccccc", deployment_revision="8")

    def ours(**values):
        with SessionLocal() as db:
            if values:
                db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).update(values)
                db.commit()
            act = db.get(RemediationActionDB, action_id)
            return act.status, act.verification_details

    git.send()
    git.push(version="v2", revision="8")
    git.push(version="v2", revision="8")
    if fails:
        git.push(crash, version="v2", revision="8")
    assert ours()[0] == "PULL_REQUEST", "new pods get a while first"
    ours(dispatched_at=(datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat())
    git.push(*([crash] if fails else []), version="v2", revision="8")
    assert git.all() == ([("lower_requests", "UNVERIFIED"), ("scale_memory", "PENDING_APPROVAL")] if fails else [("lower_requests", "COMPLETED")])
    started = "The app runs another version since the pull request was opened, "
    assert ours() == (("UNVERIFIED", f"{started}but it has a problem now.") if fails else ("COMPLETED", f"{started}and it has no problem."))


def test_one_that_did_harm_does_not_go_to_git(git):
    git.change(status="REGRESSED")
    assert client.get(f"/api/v1/remediations/{git.fix().id}/pull-request").status_code == 409


def test_the_chart_lets_the_agent_read_autoscalers_and_nothing_more():
    from tests.test_pre_p3_pr_b_agent_dr_infra import ROOT

    rbac = (ROOT / "charts" / "zelqora-agent" / "templates" / "rbac.yaml").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert 'apiGroups: ["autoscaling"]\n    resources: ["horizontalpodautoscalers"]\n    verbs: ["get", "list"]' in rbac
    assert rbac.count("horizontalpodautoscalers") == 1
