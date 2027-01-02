"""Lowering a request that no node can satisfy (agent 1.21.0, v5 item 26).

An app that asks for more CPU or memory than any node has waits forever. ZELQORA proposes a lower request from what the
app's working copies really used, and no number without a measurement. The first tests run the real agent against a small
Kubernetes that schedules pods, and the real server: what is measured, reported, proposed, approved, signed, run and shown.
"""

from __future__ import annotations

import copy
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.agent.push_agent as agent
from app.db.database import SessionLocal
from app.db.models import ClusterDB
from app.main import app
from app.services import remediation_policy
from app.services.ai_copilot import diagnose_pod_issue
from app.services.fix_planner import UNSCHEDULABLE, plan_fix
from app.services.remediation_policy import DEFAULT_ALLOWED_ACTIONS, upsert_cluster_policy
from tests.agent_fakes import proc
from tests.db_cleanup import purge_clusters

client = TestClient(app)
NS = "shop"


def _at(seconds_ago=0.0):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def node(name, cpu="4", memory="16Gi", taints=(), labels=None, ready="True", **spec):
    return {"metadata": {"name": name, "labels": labels or {}}, "spec": {"taints": list(taints), **spec},
            "status": {"allocatable": {"cpu": cpu, "memory": memory}, "conditions": [{"type": "Ready", "status": ready}]}}


def container(name="app", limits=None, **requests):
    return {"name": name, "image": f"shop/{name}:1", "resources": {"requests": requests, **({"limits": limits} if limits else {})}}


class Kube:
    """Nodes, and apps whose pods get a node when one has room. New copies replace old ones one at a time."""

    def __init__(self):
        self.nodes = [node("n1")]
        self.apps: dict[str, dict] = {}
        self.metrics: dict[str, tuple[str, str]] | None = {"app": ("3m", "40Mi")}  # container -> what it uses; None: not installed
        self.events: list[str] = []
        self.changes: list[str] = []
        self.new_pods_start = True
        self.uids = 0

    def deploy(self, name, *containers, kind="Deployment", replicas=2, **spec):
        made = self.apps.setdefault(name, {"kind": kind, "replicas": replicas, "templates": [], "pods": []})
        made["templates"].append({"metadata": {"labels": {"app": name}}, "spec": {"containers": list(containers), **spec}})
        self.reconcile()

    def _bound(self):
        return [p for a in self.apps.values() for p in a["pods"] if p["spec"].get("nodeName")]

    def _make(self, name, ordinal):
        made, self.uids = self.apps[name], self.uids + 1
        revision = len(made["templates"])
        template = copy.deepcopy(made["templates"][-1])
        for c in template["spec"]["containers"]:  # as the API server does for a pod
            c["resources"]["requests"] = {**(c["resources"].get("limits") or {}), **c["resources"].get("requests", {})}
        owner, pod_name, labels = {"kind": made["kind"], "name": name}, f"{name}-{ordinal}", {"app": name}
        if made["kind"] == "Deployment":
            owner = {"kind": "ReplicaSet", "name": f"{name}-r{revision}"}
            pod_name, labels = f"{name}-r{revision}-{self.uids:05d}", {"app": name, "pod-template-hash": f"r{revision}"}
        pod = {"metadata": {"name": pod_name, "namespace": NS, "uid": f"u{self.uids}", "labels": labels, "ownerReferences": [{**owner, "controller": True}]},
               "spec": template["spec"], "revision": revision, "ordinal": ordinal}
        made["pods"].append(pod)
        self._schedule(pod)

    def _schedule(self, pod):
        if not agent._has_room(self.nodes, self._bound(), pod["spec"], agent.pod_asks_for(pod["spec"])):
            pod["status"] = {"phase": "Pending", "conditions": [{
                "type": "PodScheduled", "status": "False", "reason": "Unschedulable", "lastTransitionTime": _at(600),
                "message": "0/1 nodes are available: 1 Insufficient cpu. preemption: 0/1 nodes are available."}]}
            return
        pod["spec"]["nodeName"] = self.nodes[-1]["metadata"]["name"]
        ok = self.new_pods_start
        state = {"running": {"startedAt": _at(3600)}} if ok else {"waiting": {"reason": "CrashLoopBackOff"}}
        pod["status"] = {"phase": "Running", "startTime": _at(3600), "conditions": [{"type": "Ready", "status": "True" if ok else "False", "lastTransitionTime": _at(3600)}],
                         "containerStatuses": [{"name": c["name"], "ready": ok, "restartCount": 0 if ok else 3, "state": state} for c in pod["spec"]["containers"]]}

    def reconcile(self):
        for name, made in self.apps.items():
            for _step in range(20):
                revision, pods = len(made["templates"]), made["pods"]
                ready = [p for p in pods if agent._pod_ready(p)]
                if made["kind"] == "Deployment":
                    stuck = [p for p in pods if p not in ready]
                    if [p for p in stuck if p["revision"] == revision]:
                        break
                    made["pods"] = pods = ready
                    new, old = [p for p in ready if p["revision"] == revision], [p for p in ready if p["revision"] != revision]
                    if len(new) >= made["replicas"]:
                        made["pods"] = new
                        break
                    self._make(name, 0)
                    if agent._pod_ready(made["pods"][-1]) and old:
                        made["pods"].remove(old[0])
                    continue
                # A StatefulSet goes from the last pod to the first, and never replaces one that isn't ready by itself.
                missing = [n for n in range(made["replicas"]) if n not in {p["ordinal"] for p in pods}]
                if missing:
                    self._make(name, missing[0])
                elif len(ready) < len(pods):
                    break
                else:
                    behind = [p for p in pods if p["revision"] != revision]
                    if not behind:
                        break
                    made["pods"].remove(max(behind, key=lambda p: p["ordinal"]))

    def _workload(self, name):
        made = self.apps[name]
        revision = len(made["templates"])
        new = [p for p in made["pods"] if p["revision"] == revision]
        status = {"replicas": len(made["pods"]), "updatedReplicas": len(new), "readyReplicas": sum(map(agent._pod_ready, made["pods"])), "updateRevision": f"{name}-{revision}"}
        return {"kind": made["kind"], "metadata": {"name": name, "namespace": NS, "generation": revision, "annotations": {agent.REVISION_ANNOTATION: str(revision)}},
                "spec": {"replicas": made["replicas"], "selector": {"matchLabels": {"app": name}}, "template": copy.deepcopy(made["templates"][-1])}, "status": status}

    def _replicaset(self, name, revision):
        return {"metadata": {"name": f"{name}-r{revision}", "namespace": NS, "annotations": {agent.REVISION_ANNOTATION: str(revision)}, "labels": {"pod-template-hash": f"r{revision}"},
                             "ownerReferences": [{"kind": "Deployment", "name": name, "controller": True}]},
                "spec": {"template": self.apps[name]["templates"][revision - 1]}}

    def lists(self):
        apps = {k: [self._workload(n) for n, a in self.apps.items() if a["kind"] == k] for k in ("Deployment", "StatefulSet", "DaemonSet")}
        return {"pods": [p for a in self.apps.values() for p in a["pods"]], "nodes": self.nodes, "deployments": apps["Deployment"],
                "statefulsets": apps["StatefulSet"], "daemonsets": apps["DaemonSet"],
                "replicasets": [self._replicaset(n, r) for n, a in self.apps.items() if a["kind"] == "Deployment" for r in range(1, len(a["templates"]) + 1)]}

    def __call__(self, cmd, *_args, **_kwargs):
        argv = list(cmd[1:])
        dry_run = "--dry-run=server" in argv
        if argv[0] == "top":
            if self.metrics is None:
                return proc(1, "", "error: Metrics API not available")
            return proc(0, "\n".join(f"{NS} {p['metadata']['name']} {c['name']} {' '.join(self.metrics[c['name']])}"
                                     for p in self._bound() if p["status"]["phase"] == "Running" for c in p["spec"]["containers"] if c["name"] in self.metrics))
        if argv[0] != "get" and argv[:2] != ["rollout", "status"] and not dry_run:
            self.changes.append(" ".join(argv))
        if dry_run:
            return proc(0, "ok (server dry run)")
        if argv[:2] == ["set", "resources"]:
            made = self.apps[argv[2].split("/")[1]]
            template = copy.deepcopy(made["templates"][-1])
            target = next(c for c in template["spec"]["containers"] if c["name"] == argv[argv.index("-c") + 1])
            target["resources"].setdefault("requests", {}).update(dict(r.split("=") for r in argv[-1].removeprefix("--requests=").split(",")))
            made["templates"].append(template)
        elif argv[:2] == ["rollout", "undo"]:
            made = self.apps[argv[2].split("/")[1]]
            made["templates"].append(made["templates"][-2])
        elif argv[:2] == ["rollout", "status"]:
            made = self.apps[argv[2].split("/")[1]]
            done = all(agent._pod_ready(p) and p["revision"] == len(made["templates"]) for p in made["pods"])
            return proc(0, "rolled out") if done else proc(1, "", "error: timed out waiting for the condition")
        elif argv[:2] == ["delete", "pod"]:
            for made in self.apps.values():
                made["pods"] = [p for p in made["pods"] if p["metadata"]["name"] != argv[2]]
        if argv[0] != "get":
            self.reconcile()
            return proc(0, "changed")
        if argv[1] == "events":
            return proc(0, "\n".join(self.events))
        lists = self.lists()
        one = argv[2] if len(argv) > 2 and not argv[2].startswith("-") else None
        if one:
            found = next((o for o in lists.get(f"{argv[1].removesuffix('s')}s", []) if o["metadata"]["name"] == one), None)
            return proc(0, json.dumps(found)) if found else proc(1, "", "NotFound")
        selected = argv[argv.index("-l") + 1].split("=")[1] if "-l" in argv else None
        items = [o for kind in argv[1].split(",") for o in lists.get(kind, [])]
        if selected:
            items = [o for o in items if (o["metadata"].get("labels") or {}).get("app") == selected or o["metadata"]["name"].startswith(f"{selected}-r")]
        return proc(0, json.dumps({"items": items}))


@pytest.fixture
def kube(monkeypatch):
    fake, clock = Kube(), {"now": 1000.0}

    def sleep(seconds):
        clock["now"] += seconds

    monkeypatch.setattr(agent.subprocess, "run", fake)
    monkeypatch.setattr(agent, "time", SimpleNamespace(sleep=sleep, monotonic=lambda: clock["now"], time=lambda: datetime.now(timezone.utc).timestamp()))
    for name in ("_failing_pods", "_versions_read"):
        monkeypatch.setattr(agent, name, {})
    monkeypatch.setenv("VERIFY_SETTLE_SECONDS", "0")
    monkeypatch.delenv("USAGE_MEASURED_SECONDS", raising=False)
    fake.wait = sleep

    def scan(after=0.0):
        sleep(after)
        return agent.collect_cluster_telemetry("fix")

    def facts():
        """What the agent says about the pod that waits, after it has measured the app for 10 minutes."""
        for _ in range(3):
            report = scan(300)
        return next((i.get("requests") for i in report["issues"] if i["status"] == "Pending"), None)

    fake.scan, fake.facts = scan, facts
    return fake


@pytest.fixture
def world(kube, monkeypatch):
    """The small Kubernetes, its agent, and a server that proposes fixes by itself (AI auto-heal is on)."""
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda *a, **k: {"enabled": True, "auto_heal": True})
    data = client.post("/api/v1/clusters", json={"name": f"req-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid, headers = data["cluster_id"], {"X-Zelqora-Agent-Token": data["agent_token"]}
    with SessionLocal() as db:
        org = db.get(ClusterDB, cid).org_id

    def rules(mode, actions=("*",)):
        with SessionLocal() as db:
            upsert_cluster_policy(db, cid, org, mode=mode, allowed_actions=list(actions), allowed_namespaces=["*"], max_actions_per_hour=100)

    def push(after=15.0):
        res = client.post("/api/v1/telemetry/push", json={**kube.scan(after), "cluster_id": cid}, headers=headers)
        assert res.status_code == 200, res.text
        return res.json()

    def waiting():
        """The issue of the pod that waits for a node, as the app shows it."""
        return next((i for i in client.get(f"/api/v1/clusters/{cid}").json()["issues"] if i["status"] == "Pending"), None)

    def ask(pod):
        return client.post(f"/api/v1/clusters/{cid}/self-heal", params={"pod_name": pod, "namespace": NS, "action": "lower_requests"})

    def fixes(**where):
        shown = [a for a in client.get("/api/v1/remediations/approvals").json()["approvals"] if a["cluster_id"] == cid]
        return [a for a in shown if all(a[k] == v for k, v in where.items())]

    def approve(action_id):
        assert client.post(f"/api/v1/remediations/{action_id}/approve").status_code == 200
        (task,) = push()["pending_actions"]
        return task

    def run(task):
        report = agent.execute_and_verify_remediation(task, "fix", token=data["agent_token"], cluster_id=cid)
        assert client.post("/api/v1/telemetry/remediation-ack", json=report, headers=headers).status_code == 200
        return report

    def dry_run(answer):
        (task,) = answer["dry_run_actions"]
        report = agent.dry_run_remediation(task, "fix", token=data["agent_token"], cluster_id=cid)
        assert client.post("/api/v1/telemetry/dry-run-result", json=report, headers=headers).json()["status"] == "RECORDED"
        return report

    yield SimpleNamespace(kube=kube, id=cid, push=push, waiting=waiting, ask=ask, fixes=fixes, approve=approve, run=run, dry_run=dry_run, rules=rules)
    with SessionLocal() as db:
        purge_clusters(db, cid)


def measured(world):
    """An app that works and was measured for 10 minutes, whose new version then asks for more than any node has."""
    world.kube.deploy("big", container(cpu="100m", memory="64Mi"))
    for _ in range(3):
        world.push(300)
    world.kube.deploy("big", container(cpu="64", memory="64Mi"))


# ------------------------------------------------------------------------------------- from the measurement to the result

@pytest.mark.parametrize("kind", ["Deployment", "StatefulSet"])
def test_a_request_no_node_has_is_lowered_once_somebody_approved_it(world, kind):
    world.rules("auto")  # other fixes would run by themselves
    world.kube.deploy("big", container(cpu="100m", memory="64Mi"), kind=kind)
    for _ in range(3):
        world.push(300)
    world.kube.deploy("big", container(cpu="64", memory="64Mi"), kind=kind)
    answer = world.push()
    issue = world.waiting()
    plan = issue["fix_plan"]
    assert (plan["kind"], plan["action"], plan["needs_approval"], plan["target_size"]) == (UNSCHEDULABLE, "lower_requests", True, "app:cpu=100m")
    assert plan["problem"] == f"Pod {issue['pod_name']} asks for 64 CPUs, but the largest node it may run on has 4 CPUs. It can never start like this."
    assert "to 100m CPU, as its working copies do: in the last 10 minutes it used at most 3m CPU" in plan["fix"]
    assert plan["command"] == f"kubectl set resources {kind.lower()}/big -n shop -c app --requests=cpu=100m"
    assert answer["pending_actions"] == world.push()["pending_actions"] == [], "nothing runs before somebody approved it"

    (shown,) = world.fixes(status="PENDING_APPROVAL")
    before = len(world.kube.apps["big"]["templates"])
    dry = world.dry_run(answer)
    assert dry["status"] == "PASSED" and dry["workload"] == f"{kind.lower()}/big", dry
    assert dry["commands"][0] == f"{plan['command']} --dry-run=server" and world.kube.changes == [] and len(world.kube.apps["big"]["templates"]) == before
    assert shown["preview"]["change"].startswith("Lowers what container 'app' of big in shop asks for, to cpu=100m, then replaces its pods")
    assert shown["rollback_plan"]["reversible"] == "yes" and "rollout undo" in shown["rollback_plan"]["on_failure"]

    report = world.run(world.approve(shown["action_id"]))
    assert report["status"] == "COMPLETED" and report["verified"], report
    assert "cpu from 64000m to 100m" in report["verification_details"]
    pods = world.kube.apps["big"]["pods"]
    assert len(pods) == 2 and all(agent._pod_ready(p) and p["spec"]["containers"][0]["resources"]["requests"] == {"cpu": "100m", "memory": "64Mi"} for p in pods)
    # A StatefulSet leaves a pod that never got ready alone, so the fix replaces it. A Deployment does that itself.
    assert [c for c in world.kube.changes if c.startswith("delete")] == ([f"delete pod {issue['pod_name']} -n shop --wait=false"] if kind == "StatefulSet" else [])
    world.push()
    assert world.waiting() is None and world.fixes()[0]["status"] == "COMPLETED"


def test_a_person_can_start_it_but_only_for_this_problem(world):
    with SessionLocal() as db:  # on a demo cluster, a fix that a person starts is only simulated
        row = db.get(ClusterDB, world.id)
        row.is_mock, row.connection_mode = False, "agent-push"
        db.commit()
    measured(world)
    world.push()
    pod = world.waiting()["pod_name"]
    refused = world.ask(world.kube.apps["big"]["pods"][0]["metadata"]["name"])  # a copy that works
    assert refused.status_code == 409 and world.ask("big").status_code == 409
    world.rules("auto")
    # What ZELQORA proposed for the same app is still open, so nothing new starts next to it.
    assert world.ask(pod).json()["action_id"] == world.fixes(status="PENDING_APPROVAL")[0]["action_id"]
    client.post(f"/api/v1/remediations/{world.fixes()[0]['action_id']}/reject")
    assert world.ask(pod).json()["status"] == "QUEUED", "a person who starts it has decided it"
    (task,) = world.push()["pending_actions"]
    assert task["target_size"] == "app:cpu=100m" and world.run(task)["status"] == "COMPLETED"


def test_it_is_undone_when_the_app_does_not_start_and_not_proposed_again(world):
    measured(world)
    world.push()
    world.kube.new_pods_start = False
    report = world.run(world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"]))
    assert (report["status"], report["rolled_back"]) == ("FAILED", True) and "didn't become ready" in report["verification_details"]
    template = world.kube.apps["big"]["templates"][-1]
    assert template["spec"]["containers"][0]["resources"]["requests"]["cpu"] == "64"
    assert world.waiting()["pod_name"] != report["pod_name"] or world.push()
    world.push()
    assert world.waiting()["fix_plan"]["action"] == "lower_requests" and world.waiting()["pod_name"] != report["pod_name"], "its pods have new names now"
    assert [f["status"] for f in world.fixes()] == ["FAILED"]


def test_a_stuck_pod_of_a_statefulset_is_replaced_again_when_the_fix_is_undone(world):
    world.kube.deploy("big", container(cpu="100m"), kind="StatefulSet")
    for _ in range(3):
        world.push(300)
    world.kube.deploy("big", container(cpu="64"), kind="StatefulSet")
    world.push()
    world.kube.new_pods_start = False
    report = world.run(world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"]))
    assert (report["status"], report["rolled_back"]) == ("FAILED", True)
    assert [c.split()[:3] for c in world.kube.changes] == [["set", "resources", "statefulset/big"], ["delete", "pod", "big-1"], ["rollout", "undo", "statefulset/big"], ["delete", "pod", "big-1"]]
    assert [p["revision"] for p in world.kube.apps["big"]["pods"] if p["ordinal"] == 0] == [1], "the copy that works was left alone"


def test_a_rejected_one_is_not_proposed_again(world):
    measured(world)
    world.push()
    client.post(f"/api/v1/remediations/{world.fixes()[0]['action_id']}/reject")
    world.push()
    world.push()
    assert [f["status"] for f in world.fixes()] == ["REJECTED"]


def test_a_newer_version_expires_the_waiting_fix(world):
    measured(world)
    world.push()
    world.kube.deploy("big", container(cpu="200m", memory="64Mi"))  # somebody corrected it
    world.push()
    assert [f["status"] for f in world.fixes()] == ["EXPIRED"] and world.waiting() is None


def test_rules_that_do_not_name_it_do_not_allow_it(world):
    world.rules("auto", ["restart"])
    measured(world)
    world.push()
    assert world.waiting()["fix_plan"]["action"] == "lower_requests" and world.fixes() == []


def test_rules_saved_without_a_list_of_fixes_get_the_usual_ones(world):
    saved = client.put(f"/api/v1/clusters/{world.id}/policy", json={"mode": "approve"}).json()
    assert saved["allowed_actions"] == DEFAULT_ALLOWED_ACTIONS
    assert "lower_requests" in DEFAULT_ALLOWED_ACTIONS and "coredns_reload" not in DEFAULT_ALLOWED_ACTIONS, "the DNS restart is off until an admin allows it"


def test_an_app_that_was_never_measured_gets_no_number(world):
    world.kube.deploy("big", container(cpu="64"))
    world.push()
    plan = world.waiting()["fix_plan"]
    assert plan["action"] is None and "hasn't measured" not in plan["problem"]
    assert "nothing in this cluster measures" in plan["fix"] and plan["command"] == "kubectl set resources deployment/big -n shop -c app --requests=cpu=<number>m"
    assert world.fixes() == [] and world.ask(world.waiting()["pod_name"]).status_code == 409


# --------------------------------------------------------------------------------------- what the agent checks before it acts

@pytest.mark.parametrize("change, says", [
    (lambda k: k.metrics.update(app=("300m", "40Mi")) or k.scan(15), "used 300m of cpu meanwhile, more than 100m"),
    (lambda k: k.apps["big"]["templates"][-1]["spec"]["containers"][0]["resources"]["requests"].update(cpu="50m"), "asks for 50m of cpu now"),
    (lambda k: k.apps["big"]["templates"][-1]["spec"]["containers"][0].update(name="web"), "Container 'app' isn't in deployment/big any more"),
    (lambda k: k.nodes[0]["status"]["allocatable"].update(cpu="50m"), "still ask for more than any node has"),
])
def test_the_agent_refuses_when_something_changed(world, change, says):
    measured(world)
    world.push()
    task = world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"])
    change(world.kube)
    report = world.run(task)
    assert report["status"] == "FAILED" and says in report["verification_details"] and "Nothing was changed" in report["verification_details"]
    assert world.kube.changes == []


@pytest.mark.parametrize("wanted", ["", "app:", "app:cpu=0m", "app:cpu=100m;rm", "*:cpu=100m", "app:cpu=100m,memory=1Gi", "--all:cpu=1m", "app:memory=12Mi,cpu=1m"])
def test_only_numbers_of_the_known_form_are_run(kube, wanted):
    kube.deploy("big", container(cpu="64"))
    args, note = agent.lower_requests_args("deployment", "big", NS, kube._workload("big"), None, wanted)
    assert args is None and "names no request" in note


def test_a_changed_number_is_refused(world):
    measured(world)
    world.push()
    task = world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"])
    report = agent.execute_and_verify_remediation({**task, "target_size": "app:cpu=1m"}, "fix", token="zq_live_" + "0" * 32, cluster_id=world.id)
    assert report["status"] == "FAILED" and "signature" in report["stderr"] and world.kube.changes == []


# --------------------------------------------------------------------------------------------------- which number, and when none

def test_what_the_working_copies_ask_for_is_the_least(kube):
    kube.deploy("big", container(cpu="250m", memory="300Mi"))
    kube.facts()
    kube.deploy("big", container(cpu="64", memory="100Gi"))
    facts = kube.facts()
    assert facts == {"why": "ok", "asked": {"cpu": 64.0, "memory": 102400}, "largest_node": {"cpu": 4.0, "memory": 16384}, "container": "app",
                     "used": {"cpu": 0.003, "memory": 40}, "copies_ask": {"cpu": 0.25, "memory": 300}, "measured_seconds": 1500, "lower_to": {"cpu": 0.25, "memory": 300}}
    plan = plan_fix({"pod_name": "big-1", "namespace": NS, "status": "Pending", "owner_kind": "Deployment", "owner_name": "big", "requests": facts})
    assert plan["target_size"] == "app:cpu=250m,memory=300Mi" and plan["command"].endswith("--requests=cpu=250m,memory=300Mi")
    assert "asks for 64 CPUs and 100 GiB of memory, but the largest nodes it may run on have 4 CPUs and 16 GiB of memory" in plan["problem"]


@pytest.mark.parametrize("uses, before, lower_to", [
    (("400m", "40Mi"), {"cpu": "100m"}, 0.6),  # more than the copies ask for: half as much again as they used
    (("3m", "40Mi"), {}, 0.1),  # the copies ask for nothing
    (("333m", "40Mi"), {}, 0.5),
    (("7m", "40Mi"), {"cpu": "15m"}, 0.015),  # enough so far: not rounded up to something else
    (("11m", "40Mi"), {"cpu": "15m"}, 0.02),
])
def test_it_is_enough_for_what_the_app_used(kube, uses, before, lower_to):
    kube.metrics["app"] = uses
    kube.deploy("big", container(**before))
    kube.facts()
    kube.metrics["app"] = ("1m", "1Mi")  # a quiet hour says nothing about the busy one before
    kube.deploy("big", container(cpu="64"))
    assert kube.facts()["lower_to"] == {"cpu": lower_to}


def test_the_whole_pod_counts_not_one_container(kube):
    kube.metrics["proxy"] = ("5m", "20Mi")
    kube.deploy("big", container(cpu="100m"), container("proxy", cpu="100m"))
    kube.facts()
    kube.deploy("big", container(cpu="3"), container("proxy", cpu="1500m"))
    facts = kube.facts()
    assert (facts["why"], facts["asked"], facts["container"], facts["lower_to"]) == ("ok", {"cpu": 4.5}, "app", {"cpu": 0.1})


def test_a_limit_without_a_request_counts_as_the_request(world):
    world.kube.deploy("big", container(cpu="100m"))
    for _ in range(3):
        world.push(300)
    world.kube.deploy("big", container(limits={"cpu": "64"}))
    world.push()
    report = world.run(world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"]))
    assert report["status"] == "COMPLETED", report
    assert world.kube.apps["big"]["templates"][-1]["spec"]["containers"][0]["resources"] == {"requests": {"cpu": "100m"}, "limits": {"cpu": "64"}}


@pytest.mark.parametrize("why, words, prepare", [
    ("no_metrics", "nothing in this cluster measures", lambda k: setattr(k, "metrics", None)),
    ("unmeasured", "hasn't measured a working copy", lambda k: k.deploy("other", container(cpu="10m"))),
])
def test_without_a_measurement_there_is_no_number(kube, why, words, prepare):
    prepare(kube)
    kube.deploy("big", container(cpu="64"))
    facts = kube.facts()
    assert facts["why"] == why and "lower_to" not in facts
    plan = plan_fix({"pod_name": "big-1", "namespace": NS, "status": "Pending", "owner_kind": "Deployment", "owner_name": "big", "requests": facts})
    assert plan["action"] is None and plan["target_size"] is None and words in plan["fix"]


def test_while_it_measures_it_says_so_and_names_no_container_it_was_not_told(world):
    world.kube.deploy("big", container(cpu="100m"))
    world.push()
    world.kube.deploy("big", container(cpu="64"))
    world.push()
    issue = world.waiting()
    assert issue["fix_plan"]["measuring"] is True and issue["fix_plan"]["action"] is None
    assert "says in a few minutes how low the request can be" in issue["fix_plan"]["fix"]
    assert issue["container_name"] is None, "the agent names no container for a pod that waits for a node"

    (incident,) = [i for i in client.get("/api/v1/incidents", params={"cluster_id": world.id}).json() if i["pod_name"] == issue["pod_name"]]
    for question, says in (("Why is it failing?", "**No fix yet.** ZELQORA is measuring"), ("How do I check it myself?", f"kubectl logs {issue['pod_name']} -n shop --previous")):
        asked = {"messages": [{"role": "user", "content": question}], "incident_id": incident["id"]}
        assert says in client.post("/api/v1/copilot/chat", json=asked).json()["content"]

    world.push(300)
    assert world.waiting()["fix_plan"]["measuring"] is False and world.waiting()["fix_plan"]["action"] == "lower_requests"


def test_a_closed_incident_still_says_how_much_was_asked_for(world):
    world.kube.events = ["2m15s  Warning  FailedScheduling  pod/big  0/1 nodes are available: 1 Insufficient cpu."]
    measured(world)
    world.push()
    pod = world.waiting()["pod_name"]
    world.run(world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"]))
    world.push()
    (incident,) = [i for i in client.get("/api/v1/incidents", params={"cluster_id": world.id}).json() if i["pod_name"] == pod]
    kept = client.get(f"/api/v1/incidents/{incident['id']}").json()
    assert kept["status"] == "RESOLVED"
    assert f"Pod {pod} asks for 64 CPUs, but the largest node it may run on has 4 CPUs." in kept["message"] and "FailedScheduling" not in kept["message"]


@pytest.mark.parametrize("facts", [
    {"status": "Pending", "owner_kind": "Deployment", "owner_name": "big", "requests": {"why": "measuring", "asked": {"cpu": 64}, "largest_node": {"cpu": 4}, "container": "app"}},
    {"status": "JobFailed", "owner_kind": "Job", "owner_name": "big-1", "job": {"name": "big-1", "still_trying": True, "rerun": "ok"}},
    {"status": "VolumeAlmostFull", "volume": {"percent": 93, "size": "10Gi", "expandable": True, "can_grow": True}},
])
def test_the_stored_diagnosis_knows_all_that_was_reported(facts):
    issue = {"pod_name": "big-1", "namespace": NS, "message": "It has a problem.", "restart_count": 0, **facts}
    named = {k: issue[k] for k in ("pod_name", "namespace", "status", "message", "restart_count")}
    assert diagnose_pod_issue(**named, reported=issue)["fix_plan"] == plan_fix(issue) != diagnose_pod_issue(**named)["fix_plan"]


def test_a_few_seconds_of_figures_are_not_enough(kube):
    kube.deploy("big", container(cpu="100m"))
    kube.scan()
    kube.deploy("big", container(cpu="64"))
    assert [kube.scan(after)["issues"][0]["requests"]["why"] for after in (15, 270, 15)] == ["measuring", "measuring", "ok"]


def test_a_copy_that_does_not_work_is_not_measured(kube):
    kube.new_pods_start = False
    kube.deploy("big", container(cpu="100m"))
    kube.facts()
    assert agent._USED == {}


@pytest.mark.parametrize("uses, why, words", [
    ("3900m", "needed", "Add a larger node: in the last 25 minutes it used at most 3.9 CPUs"),
    ("2500m", "ok", ""),
])
def test_an_app_that_needs_it_is_not_starved(kube, uses, why, words):
    kube.nodes = [node("n1", "16"), node("n0", "4")]
    kube.metrics["app"] = (uses, "40Mi")
    kube.deploy("big", container(cpu="6"), replicas=1)
    kube.facts()
    kube.nodes = [node("n2", "4")]  # the large nodes were replaced by small ones
    kube.apps["big"]["pods"] = []
    kube.reconcile()
    facts = kube.facts()
    assert facts["why"] == why and facts["asked"] == {"cpu": 6.0}
    plan = plan_fix({"pod_name": "big-1", "namespace": NS, "status": "Pending", "owner_kind": "Deployment", "owner_name": "big", "requests": {**facts, "measured_seconds": 1500}})
    assert (plan["action"] is None) is (why != "ok") and words in plan["fix"]


def test_a_full_cluster_gets_the_number_but_no_fix(kube):
    kube.deploy("big", container(cpu="100m"), replicas=1)
    kube.facts()
    kube.deploy("rest", container(cpu="3900m"), replicas=1)
    kube.deploy("big", container(cpu="64"))
    facts = kube.facts()
    assert (facts["why"], facts["lower_to"]) == ("no_room", {"cpu": 0.1})
    plan = plan_fix({"pod_name": "big-1", "namespace": NS, "status": "Pending", "owner_kind": "Deployment", "owner_name": "big", "requests": facts})
    assert plan["action"] is None and "no node has that much free now" in plan["fix"] and plan["command"].endswith("--requests=cpu=100m")


def test_an_older_event_of_the_autoscaler_counts_but_only_three_are_sent(kube):
    kube.deploy("big", container(cpu="64"))
    kube.events = ["9m  Normal  TriggeredScaleUp  pod/big  pod triggered scale-up"] + [f"{n}m  Warning  FailedScheduling  pod/big  try {n}" for n in range(5, 0, -1)]
    [first, *_] = kube.scan()["issues"]
    assert first["requests"]["why"] == "scaling_up" and first["recent_events"] == kube.events[-3:]


@pytest.mark.parametrize("why, prepare", [
    ("scaling_up", lambda k: k.events.append("1m  Normal  TriggeredScaleUp  pod/big  pod triggered scale-up: [{pool-1 3->4 (max: 9)}]")),
    ("ok", lambda k: k.events.append("1m  Normal  NotTriggerScaleUp  pod/big  pod didn't trigger scale-up: 1 max node group size reached")),
    ("autoscaler", lambda k: [p["metadata"].update(annotations={"vpaUpdates": "Pod resources updated by big"}) for p in k.apps["big"]["pods"]]),
    ("several", lambda k: [p["spec"].update(initContainers=[container("migrate", cpu="32")]) for p in k.apps["big"]["pods"]]),
    ("several", lambda k: [p["spec"].update(resources={"requests": {"cpu": "64"}}) for p in k.apps["big"]["pods"]]),
    ("kind", lambda k: [p["metadata"].update(ownerReferences=[{"kind": "DaemonSet", "name": "big", "controller": True}]) for p in k.apps["big"]["pods"]]),
])
def test_when_a_lower_request_is_not_the_answer(kube, why, prepare):
    kube.deploy("big", container(cpu="100m"))
    kube.facts()
    kube.deploy("big", container(cpu="64"))
    prepare(kube)
    facts = kube.facts()
    assert facts["why"] == why
    plan = plan_fix({"pod_name": "big-1", "namespace": NS, "status": "Pending", "owner_kind": "Deployment", "owner_name": "big", "requests": facts})
    assert (plan["action"] == "lower_requests") is (why == "ok") and "can never start" in plan["problem"]


CONTROL_PLANE = {"key": "node-role.kubernetes.io/control-plane", "effect": "NoSchedule"}


@pytest.mark.parametrize("nodes, spec, largest", [
    ([node("n1", "4"), node("cp", "32", taints=[CONTROL_PLANE])], {}, 4.0),
    ([node("n1", "4"), node("cp", "32", taints=[CONTROL_PLANE])], {"tolerations": [{"operator": "Exists"}]}, 32.0),
    ([node("n1", "4"), node("cp", "32", taints=[CONTROL_PLANE])], {"tolerations": [{"key": CONTROL_PLANE["key"], "operator": "Exists", "effect": "NoExecute"}]}, 4.0),
    ([node("n1", "4"), node("gpu", "32", taints=[{"key": "team", "value": "ml", "effect": "NoSchedule"}])], {"tolerations": [{"key": "team", "value": "ml"}]}, 32.0),
    ([node("n1", "4"), node("gpu", "32", taints=[{"key": "team", "value": "ml", "effect": "NoSchedule"}])], {"tolerations": [{"key": "team", "value": "web"}]}, 4.0),
    ([node("n1", "4"), node("n2", "32", taints=[{"key": "x", "effect": "PreferNoSchedule"}])], {}, 32.0),
    ([node("n1", "4", labels={"disk": "ssd"}), node("n2", "32")], {"nodeSelector": {"disk": "ssd"}}, 4.0),
    ([node("n1", "4"), node("n2", "32", ready="False", taints=[{"key": "node.kubernetes.io/not-ready", "effect": "NoSchedule"}])], {}, 32.0),  # it may come back
    ([node("n1", "4"), node("n2", "32", taints=[{"key": "node.cloudprovider.kubernetes.io/uninitialized", "effect": "NoSchedule"}])], {}, 32.0),
    ([node("n1", "4"), node("n2", "32", unschedulable=True)], {}, 32.0),
])
def test_only_nodes_the_pod_may_run_on_count(nodes, spec, largest):
    pod = {"metadata": {"name": "big-1", "namespace": NS}, "spec": {"containers": [container(cpu="64")], **spec}}
    facts = agent.too_high_request(pod, nodes, [], None, True, 0.0)
    assert facts["largest_node"] == {"cpu": largest}
    assert agent.too_high_request({**pod, "spec": {**pod["spec"], "containers": [container(cpu=str(largest))]}}, nodes, [], None, True, 0.0) is None, "exactly as much as a node has is possible"


@pytest.mark.parametrize("nodes", [[], [{"metadata": {"name": "n1"}}]])
def test_nodes_that_say_nothing_prove_nothing(nodes):
    assert agent.too_high_request({"spec": {"containers": [container(cpu="64")]}}, nodes, [], None, True, 0.0) is None


def test_what_a_pod_needs_is_counted_as_the_scheduler_does():
    always = {**container("log", cpu="200m", memory="64Mi"), "restartPolicy": "Always"}
    spec = {"initContainers": [container("first", cpu="1"), always, container("second", cpu="1", memory="1Gi")],
            "containers": [container(cpu="300m", memory="128Mi"), container("proxy", limits={"cpu": "100m"})], "overhead": {"cpu": "50m"}}
    assert agent.pod_asks_for(spec) == pytest.approx((1250, 1088))  # the second init container next to the sidecar
    spec["containers"][0] = container(cpu="2", memory="2Gi")
    assert agent.pod_asks_for(spec) == pytest.approx((2350, 2112))
    assert agent.pod_asks_for(spec, "app", {0: 100}) == pytest.approx((1250, 2112))
    assert agent.pod_asks_for({}) == (0.0, 0.0)


def test_a_busy_day_does_not_count_forever(kube):
    kube.metrics["app"] = ("900m", "40Mi")
    kube.deploy("big", container(cpu="1"))
    kube.scan()
    kube.metrics["app"] = ("10m", "40Mi")
    half = agent.USAGE_WINDOW_SECONDS
    [seen] = agent._USED.values()
    kube.scan(half - 60)
    kube.scan(60)
    assert agent.most_used(seen)[0] == 900, "the last 24 hours count, and the 24 before them"
    kube.scan(half)
    assert agent.most_used(seen)[0] == 10 and seen["last"] - seen["since"] == half
    kube.apps.clear()
    kube.scan(half + 1)
    assert agent._USED == {}, "an app that is gone is forgotten"


@pytest.mark.parametrize("facts", [
    {}, {"why": "ok"}, {"why": "ok", "asked": {"cpu": 64}}, {"why": "ok", "asked": {"cpu": "a lot"}, "largest_node": {"cpu": 4}}, {"asked": [], "largest_node": 3},
])
def test_facts_of_another_form_are_ignored(facts):
    plan = plan_fix({"pod_name": "big-1", "namespace": NS, "status": "Pending", "message": "0/1 nodes are available", "owner_kind": "Deployment", "owner_name": "big", "requests": facts})
    assert (plan["kind"], plan["action"]) == (UNSCHEDULABLE, None) and "is waiting for a node" in plan["problem"]


@pytest.mark.parametrize("more", [{"container": "app; rm -rf /"}, {"container": None}, {"lower_to": {"memory": 5}}, {"lower_to": {"cpu": 0}}, {"used": None}, {"lower_to": {"cpu": True}}])
def test_a_number_is_only_offered_when_all_of_it_is_there(more):
    facts = {"why": "ok", "asked": {"cpu": 64}, "largest_node": {"cpu": 4}, "container": "app", "used": {"cpu": 0.003}, "measured_seconds": 600, "lower_to": {"cpu": 0.1}, **more}
    plan = plan_fix({"pod_name": "big-1", "namespace": NS, "status": "Pending", "owner_kind": "Deployment", "owner_name": "big", "requests": facts})
    assert plan["action"] is None and "rm -rf" not in plan["command"]
