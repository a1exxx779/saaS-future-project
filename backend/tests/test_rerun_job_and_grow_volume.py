"""Running a failed job again and making an almost full volume bigger (agent 1.20.0, v5 item 27).

Neither can be taken back, so both wait for approval whoever starts them, and the agent checks everything again before it
acts. The first tests run the real agent against a small Kubernetes and the real server: what is reported, proposed,
approved, signed, run and shown.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

import app.agent.push_agent as agent
from app.core.action_signing import action_message
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, RemediationActionDB
from app.main import app
from app.services import remediation_policy
from app.services.fix_planner import classify_agent_result, plan_fix
from app.services.remediation_policy import upsert_cluster_policy
from app.services.workload_owner import same_workload
from tests.agent_fakes import proc
from tests.db_cleanup import purge_clusters

client = TestClient(app)
NS = "shop"
GIB = 1024 ** 3


def _at(seconds_ago=0.0):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def raw_job(name, result="Failed", *, age=600, cron=None, owner=None, reason="BackoffLimitExceeded", spec=None, **meta):
    owners = [{"kind": "CronJob", "name": cron, "controller": True}] if cron else [owner] if owner else []
    conditions = [{"type": result, "status": "True", "reason": reason, "lastTransitionTime": _at(age - 5)}] if result else []
    ids = {"controller-uid": f"u-{name}", "job-name": name, "batch.kubernetes.io/controller-uid": f"u-{name}", "batch.kubernetes.io/job-name": name}
    return {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": name, "namespace": NS, "uid": f"u-{name}", "resourceVersion": "7", "creationTimestamp": _at(age),
                     "ownerReferences": owners, **{"labels": {"app": "shop", **ids}, **meta}},
        "spec": {"backoffLimit": 2, "selector": {"matchLabels": {"batch.kubernetes.io/controller-uid": f"u-{name}"}},
                 "template": {"metadata": {"labels": {"app": "shop", **ids}},
                              "spec": {"restartPolicy": "Never", "containers": [{"name": "run", "image": "shop/migrate:7", "env": [{"name": "TOKEN", "value": "hunter2hunter2"}]}]}},
                 **(spec or {})},
        "status": {"conditions": conditions, "failed": 3 if result == "Failed" else 0, "active": 0 if result else 1,
                   **({"completionTime": _at(age - 5)} if result == "Complete" else {})},
    }


class Kube:
    """Jobs, CronJobs and storage claims. A run that the agent starts ends as `outcome` says; None: it goes on."""

    def __init__(self):
        self.jobs: dict[str, dict] = {}
        self.crons: dict[str, dict] = {}
        self.claims: dict[str, dict] = {}
        self.used, self.fs_size = 9.5 * GIB, 10 * GIB
        self.outcome: str | None = "Complete"
        self.storage = "grows"  # or: waits (for a pod restart), stuck, refuses
        self.changes: list[str] = []
        self.created: list[dict] = []
        self.unreadable = False
        self.deletes_ended_runs = False

    def add(self, item):
        self.jobs[item["metadata"]["name"]] = item

    def add_cron(self, name="backup", schedule="0 3 * * *", **spec):
        self.crons[name] = {"kind": "CronJob", "metadata": {"name": name, "namespace": NS}, "spec": {"schedule": schedule, **spec}, "status": {}}

    def add_claim(self, name="data-db-0", size="10Gi", asked=None):
        self.claims[name] = {
            "kind": "PersistentVolumeClaim", "metadata": {"name": name, "namespace": NS, "uid": f"u-{name}"},
            "spec": {"storageClassName": "gp3", "resources": {"requests": {"storage": asked or size}}},
            "status": {"phase": "Bound", "capacity": {"storage": size}},
        }

    def pods(self):
        out = [{
            "metadata": {"name": "web-0", "namespace": NS, "uid": "p-web"},
            "spec": {"nodeName": "n1", "containers": [{"name": "app", "image": "x"}],
                     "volumes": [{"name": c, "persistentVolumeClaim": {"claimName": c}} for c in self.claims]},
            "status": {"phase": "Running", "startTime": _at(3600),
                       "containerStatuses": [{"name": "app", "ready": True, "restartCount": 0, "state": {"running": {"startedAt": _at(3600)}}}]},
        }]
        for name, item in self.jobs.items():
            if item["status"]["failed"]:
                out.append({
                    "metadata": {"name": f"{name}-x", "namespace": NS, "labels": {"job-name": name}, "creationTimestamp": _at(1),
                                 "ownerReferences": [{"kind": "Job", "name": name, "controller": True}]},
                    "spec": {"nodeName": "n1", "containers": [{"name": "run", "image": "x"}]},
                    "status": {"phase": "Failed", "containerStatuses": [{"name": "run", "restartCount": 0, "state": {"terminated": {"exitCode": 3, "reason": "Error"}}}]},
                })
        return out

    def stats(self, _node):
        free = self.fs_size - self.used
        return {"pods": [{"volume": [
            {"pvcRef": {"name": c, "namespace": NS}, "capacityBytes": self.fs_size, "usedBytes": self.used, "availableBytes": free, "inodesUsed": 1, "inodesFree": 99}
            for c in self.claims]}]}

    def _start(self, item, dry_run):
        name = item["metadata"]["name"]
        if name in self.jobs:
            return proc(1, "", f'Error from server (AlreadyExists): jobs.batch "{name}" already exists')
        if not dry_run:
            self.created.append(item)
            started = raw_job(name, "", age=60 - len(self.created))  # one after the other
            started["metadata"].update({k: v for k, v in item["metadata"].items() if v is not None})
            self.jobs[name] = started
        return proc(0, f"job.batch/{name} created")

    def _end_runs(self):
        for run in self.created:
            item = self.jobs.get(run["metadata"]["name"])
            if item and self.outcome and not item["status"]["conditions"]:
                item["status"] = raw_job("x", self.outcome, age=0)["status"]
                if self.deletes_ended_runs:
                    del self.jobs[item["metadata"]["name"]]

    def __call__(self, cmd, *_args, **kwargs):
        argv = list(cmd[1:])
        dry_run = "--dry-run=server" in argv
        if argv[0] in ("create", "patch") and not dry_run:
            self.changes.append(" ".join(argv))
        if argv[:2] == ["create", "job"]:
            cron = argv[3].removeprefix("--from=cronjob/")
            return self._start({"metadata": {"name": argv[2], "ownerReferences": [{"kind": "CronJob", "name": cron}],  # kubectl doesn't call it the controller
                                             "annotations": {"cronjob.kubernetes.io/instantiate": "manual"}}}, dry_run)
        if argv[:3] == ["create", "-f", "-"]:
            return self._start(json.loads(kwargs["input"]), dry_run)
        if argv[:2] == ["patch", "persistentvolumeclaim"]:
            if self.storage == "refuses":
                return proc(1, "", "Error from server (Forbidden): only dynamically provisioned pvc can be resized")
            if not dry_run:
                claim = self.claims[argv[2]]
                size = json.loads(argv[argv.index("-p") + 1])["spec"]["resources"]["requests"]["storage"]
                claim["spec"]["resources"]["requests"]["storage"] = size
                if self.storage == "grows":
                    claim["status"]["capacity"]["storage"] = size
                    self.fs_size = int(agent.parse_k8s_memory_mb(size)) * 1024 ** 2
                elif self.storage == "waits":
                    claim["status"]["conditions"] = [{"type": "FileSystemResizePending", "status": "True"}]
            return proc(0, "patched")
        if argv[0] != "get":
            return proc(1, "", "not here")
        one = argv[2] if len(argv) > 2 and not argv[2].startswith("-") else None
        if one:
            found = {"job": self.jobs, "cronjob": self.crons, "persistentvolumeclaim": self.claims}.get(argv[1], {}).get(one)
            answer = proc(0, json.dumps(found)) if found else proc(1, "", "NotFound")
            if argv[1] == "job":
                self._end_runs()  # the next look sees how it ended
            return answer
        if self.unreadable and "jobs" in argv[1]:
            return proc(1, "", "timed out")
        selected = next((a.split("=", 1)[1] for a in argv if a.startswith("job-name=")), None)
        lists = {
            "jobs": list(self.jobs.values()), "cronjobs": list(self.crons.values()), "pvc": list(self.claims.values()),
            "persistentvolumeclaims": list(self.claims.values()),
            "pods": [p for p in self.pods() if selected in (None, (p["metadata"].get("labels") or {}).get("job-name"))],
            "nodes": [{"metadata": {"name": "n1"}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}],
            "storageclasses": [{"metadata": {"name": "gp3"}, "allowVolumeExpansion": True}],
        }
        return proc(0, json.dumps({"items": [i for kind in argv[1].split(",") for i in lists.get(kind, [])]}))


@pytest.fixture
def kube(monkeypatch):
    """The small Kubernetes. Waiting takes no time, and the agent's scans measure the volumes meanwhile."""
    fake, clock = Kube(), {"now": 1000.0}

    def sleep(seconds):
        clock["now"] += seconds
        nodes, pods = fake(["kubectl", "get", "nodes"]), fake.pods()
        agent.measure_volumes(json.loads(nodes.stdout)["items"], agent.claims_in_use(pods), clock["now"])

    monkeypatch.setattr(agent.subprocess, "run", fake)
    monkeypatch.setattr(agent, "_node_stats", fake.stats)
    monkeypatch.setattr(agent, "time", SimpleNamespace(sleep=sleep, monotonic=lambda: clock["now"], time=lambda: datetime.now(timezone.utc).timestamp()))
    for name, empty in (("_VOLUMES", {"usage": {}, "full": set(), "classes": {}, "nodes": {}}), ("_JOB_DETAILS", {}), ("_failing_pods", {}),
                        ("_LAST_JOBS", {"jobs": None, "cron": {}, "often": set(), "suspended": set()})):
        monkeypatch.setattr(agent, name, empty)
    monkeypatch.setenv("VERIFY_SETTLE_SECONDS", "0")
    fake.wait = sleep
    return fake


@pytest.fixture
def world(kube, monkeypatch):
    """The small Kubernetes, its agent, and a server that proposes fixes by itself (AI auto-heal is on)."""
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda *a, **k: {"enabled": True, "auto_heal": True})
    data = client.post("/api/v1/clusters", json={"name": f"fix-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid, headers = data["cluster_id"], {"X-Zelqora-Agent-Token": data["agent_token"]}
    with SessionLocal() as db:
        org = db.get(ClusterDB, cid).org_id

    def rules(mode, actions=("*",)):
        with SessionLocal() as db:
            upsert_cluster_policy(db, cid, org, mode=mode, allowed_actions=list(actions), allowed_namespaces=["*"], max_actions_per_hour=100)

    def scan(**changes):
        kube.wait(61)
        payload = {**agent.collect_cluster_telemetry("fix"), "cluster_id": cid, **changes}
        res = client.post("/api/v1/telemetry/push", json=payload, headers=headers)
        assert res.status_code == 200, res.text
        return res.json()

    def issues():
        return {i["pod_name"]: i for i in client.get(f"/api/v1/clusters/{cid}").json()["issues"]}

    def ask(name, action):
        return client.post(f"/api/v1/clusters/{cid}/self-heal", params={"pod_name": name, "namespace": NS, "action": action})

    def fixes(**where):
        shown = [a for a in client.get("/api/v1/remediations/approvals").json()["approvals"] if a["cluster_id"] == cid]
        return [a for a in shown if all(a[k] == v for k, v in where.items())]

    def approve(action_id):
        assert client.post(f"/api/v1/remediations/{action_id}/approve").status_code == 200
        (task,) = scan()["pending_actions"]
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

    def open_incidents():
        with SessionLocal() as db:
            return {i.pod_name for i in db.query(IncidentDB).filter(IncidentDB.cluster_id == cid, IncidentDB.status == "ACTIVE")}

    yield SimpleNamespace(kube=kube, id=cid, scan=scan, issues=issues, ask=ask, fixes=fixes, approve=approve, run=run, dry_run=dry_run,
                          rules=rules, open_incidents=open_incidents, token=data["agent_token"])
    with SessionLocal() as db:
        purge_clusters(db, cid)


# ------------------------------------------------------------------------------------- from the report to the result

def test_a_failed_job_runs_again_once_somebody_approved_it(world):
    world.rules("auto")  # other fixes would run by themselves
    world.scan()  # a cluster's first report gets no dry runs
    world.kube.add(raw_job("migrate"))
    answer = world.scan()
    plan = world.issues()["migrate"]["fix_plan"]
    assert (plan["action"], plan["needs_approval"], plan["automatic"]) == ("rerun_job", True, True)

    asked = world.ask("migrate", "rerun_job").json()
    assert asked["status"] == "PENDING_APPROVAL"
    assert answer["pending_actions"] == world.scan()["pending_actions"] == [], "nothing runs before somebody approved it"
    dry = world.dry_run(answer)
    assert dry["status"] == "PASSED" and dry["workload"] == "job/migrate" and world.kube.created == []
    assert "hunter2" not in json.dumps(dry), "the job's settings can hold secrets"

    (shown,) = world.fixes(status="PENDING_APPROVAL")
    assert "Starts a copy of job migrate" in shown["preview"]["change"] and shown["preview"]["pods_replaced"] == 0
    assert shown["preview"]["impact"] is None and shown["rollback_plan"]["reversible"] == "no"
    assert shown["incident_id"]

    report = world.run(world.approve(shown["action_id"]))
    assert report["status"] == "COMPLETED" and report["verified"] and "worked" in report["verification_details"]
    assert "hunter2" not in json.dumps(report)
    assert world.fixes()[0]["status"] == "COMPLETED"
    world.scan()
    assert world.issues() == {} and world.open_incidents() == set()
    assert set(world.kube.jobs) == {"migrate", world.kube.created[0]["metadata"]["name"]}, "the failed job stays"


def test_the_copy_does_the_same_and_belongs_to_nobody(world):
    argo, helm = "argocd.argoproj.io/instance", "app.kubernetes.io/managed-by"
    item = raw_job("migrate", annotations={"kubectl.kubernetes.io/last-applied-configuration": "{}", "team": "a"})
    item["metadata"]["labels"].update({argo: "shop", helm: "Helm", "app.kubernetes.io/instance": "shop", "app.kubernetes.io/name": "migrate"})
    copied = agent.job_copy(item, "migrate-rerun-1", "migrate")
    assert copied["metadata"] == {
        "name": "migrate-rerun-1", "namespace": NS, "labels": {"app": "shop", "app.kubernetes.io/name": "migrate"},
        "annotations": {agent.RERUN_OF_ANNOTATION: "migrate"},
    }
    assert "selector" not in copied["spec"] and copied["spec"]["backoffLimit"] == 2
    assert copied["spec"]["template"]["metadata"]["labels"] == {"app": "shop"}
    assert copied["spec"]["template"]["spec"] == item["spec"]["template"]["spec"]
    assert "status" not in copied and "selector" in item["spec"], "the failed job itself is left as it is"


def test_one_approval_never_starts_a_job_twice(world):
    world.kube.add(raw_job("migrate"))
    world.kube.outcome = "Failed"
    world.scan()
    task = world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"])
    world.run(task)
    agent._SEEN_ACTIONS.clear()  # the agent was restarted, so it doesn't remember the fix
    report = agent.execute_and_verify_remediation(task, "fix", token=world.token, cluster_id=world.id)
    assert report["status"] == "FAILED" and "already exists" in report["stderr"]
    assert len(world.kube.created) == 1


def test_a_run_that_fails_again_is_the_same_problem(world):
    world.kube.add(raw_job("migrate"))
    world.kube.outcome = "Failed"
    world.scan()
    report = world.run(world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"]))
    assert report["status"] == "FAILED" and "exit code 3" in report["verification_details"]
    world.scan()
    issues = world.issues()
    assert list(issues) == ["migrate"] and world.open_incidents() == {"migrate"}, "one incident, under the first job's name"
    assert "Its last 2 runs failed, the last one is migrate-rerun-" in issues["migrate"]["message"]
    assert issues["migrate"]["job"]["name"].startswith("migrate-rerun-")
    # What to do now isn't the same as before the first try.
    plan = plan_fix(issues["migrate"])
    assert plan["already_tried"] is True and plan["action"] == "rerun_job"
    assert plan["fix"].startswith("It was run again and failed too. Remove the cause first: its log shows it.")

    # Not proposed again: somebody has to look at the cause first. A person can start it, under a name of the same length.
    world.scan()
    assert world.fixes(status="PENDING_APPROVAL") == []
    again = world.ask("migrate", "rerun_job").json()["action_id"]
    world.kube.outcome = "Complete"
    assert world.run(world.approve(again))["verified"]
    assert {len(j["metadata"]["name"]) for j in world.kube.created} == {len("migrate-rerun-") + 8}
    world.scan()
    assert world.issues() == {}


def test_a_long_run_is_not_called_a_success_nor_started_twice(world):
    world.kube.add(raw_job("migrate"))
    world.kube.outcome = None
    world.scan()
    report = world.run(world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"]))
    assert (report["status"], report["verified"]) == ("COMPLETED", False) and "still runs after 5 minutes" in report["verification_details"]
    assert world.fixes()[0]["status"] == "UNVERIFIED"
    world.scan()
    plan = world.issues()["migrate"]["fix_plan"]
    assert plan["action"] is None and "running again now" in plan["fix"]
    assert world.ask("migrate", "rerun_job").status_code == 409 and len(world.kube.created) == 1


def test_a_cronjob_gets_one_extra_run(world):
    world.kube.add_cron()
    world.kube.add(raw_job("backup-1", cron="backup"))
    world.scan()
    plan = world.issues()["backup"]["fix_plan"]
    assert plan["action"] == "rerun_job" and "--from=cronjob/backup" in plan["command"]
    waiting = world.fixes(status="PENDING_APPROVAL")[0]
    assert "Runs scheduled job backup" in waiting["preview"]["change"] and "at the same time" in waiting["rollback_plan"]["caveats"][0]
    report = world.run(world.approve(waiting["action_id"]))
    assert report["verified"] and world.kube.changes[0].startswith("create job backup-rerun-")
    world.scan()
    assert world.issues() == {}


@pytest.mark.parametrize("remembers, verified", [(True, True), (False, False)])
def test_a_run_that_is_deleted_as_soon_as_it_ended(world, remembers, verified):
    world.kube.add_cron()
    world.kube.add(raw_job("backup-1", cron="backup"))
    world.kube.deletes_ended_runs = True
    world.scan()
    task = world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"])
    if remembers:
        world.kube.crons["backup"]["status"]["lastSuccessfulTime"] = _at(-60)
    assert world.run(task)["verified"] is verified


def test_a_volume_is_made_bigger_once_somebody_approved_it(world):
    world.rules("auto")
    world.kube.add_claim()
    world.scan()
    plan = world.issues()["data-db-0"]["fix_plan"]
    assert (plan["action"], plan["target_size"]) == ("grow_volume", "15Gi")
    (waiting,) = world.fixes(status="PENDING_APPROVAL")
    assert '"storage":"15Gi"' in waiting["proposed_command"]
    assert "from 10Gi (95% full), to 15Gi" in waiting["preview"]["change"] and "can't be made smaller" in waiting["rollback_plan"]["undo"]

    task = world.approve(waiting["action_id"])
    assert task["target_size"] == "15Gi" and world.kube.changes == []
    report = world.run(task)
    assert report["verified"] and "has 15Gi now and is 63% full" in report["verification_details"]
    world.scan()
    assert world.issues() == {} and world.open_incidents() == set()


def test_the_clusters_events_dont_call_a_job_or_volume_a_pod(world):
    world.kube.add_claim()
    world.kube.add(raw_job("migrate"))
    world.kube.add_cron()
    world.kube.add(raw_job("backup-1", cron="backup"))
    world.scan()
    assert len(world.fixes(status="PENDING_APPROVAL")) == 3
    events = client.get(f"/api/v1/clusters/{world.id}/events").json()
    proposed = {e["object"] for e in events if e["reason"] == "PENDING_APPROVAL"}
    assert proposed == {"job/migrate", "cronjob/backup", "pvc/data-db-0"} == {e["object"] for e in events}


def test_two_volumes_of_one_app_are_two_problems(world):
    world.kube.add_claim("data-db-0")
    world.kube.add_claim("data-db-1")
    world.scan()
    waiting = {f["pod_name"]: f for f in world.fixes(status="PENDING_APPROVAL")}
    assert set(waiting) == {"data-db-0", "data-db-1"}
    world.run(world.approve(waiting["data-db-0"]["action_id"]))
    assert world.open_incidents() == {"data-db-1"}


@pytest.mark.parametrize("storage, status, says", [
    ("waits", "COMPLETED", "Restart that pod"),
    ("stuck", "COMPLETED", "hasn't made the volume bigger after 5 minutes"),
    ("refuses", "FAILED", "only dynamically provisioned pvc can be resized"),
])
def test_storage_that_doesnt_grow_is_no_success(world, storage, status, says):
    world.kube.add_claim()
    world.kube.storage = storage
    world.scan()
    report = world.run(world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"]))
    assert report["status"] == status and not report["verified"]
    assert says in f"{report['verification_details']} {report['stderr']}"
    world.scan()
    assert world.open_incidents() == {"data-db-0"} and world.fixes(status="PENDING_APPROVAL") == []
    if storage != "refuses":
        plan = world.issues()["data-db-0"]["fix_plan"]
        assert plan["action"] is None and "being made bigger already, from 10Gi to 15Gi" in plan["fix"]


# ------------------------------------------------------------------------------------------- who decides, and when

def test_a_person_waits_for_approval_too_also_without_saved_rules(world):
    world.kube.add_claim()
    world.kube.add(raw_job("migrate"))
    world.scan()
    for name, action in (("data-db-0", "grow_volume"), ("migrate", "rerun_job")):
        assert world.ask(name, action).json()["status"] == "PENDING_APPROVAL"
    assert world.scan()["pending_actions"] == []


def test_a_rejected_fix_isnt_back_with_the_next_report(world):
    world.kube.add(raw_job("migrate"))
    world.scan()
    client.post(f"/api/v1/remediations/{world.fixes()[0]['action_id']}/reject")
    world.scan()
    world.scan()
    assert [f["status"] for f in world.fixes()] == ["REJECTED"]
    assert world.ask("migrate", "rerun_job").json()["status"] == "PENDING_APPROVAL", "a person can still ask"


def test_a_job_that_worked_meanwhile_takes_its_fix_along(world):
    world.kube.add_cron()
    world.kube.add(raw_job("backup-1", cron="backup"))
    world.scan()
    (waiting,) = world.fixes(status="PENDING_APPROVAL")
    world.kube.add(raw_job("backup-2", "Complete", age=30, cron="backup"))
    world.scan()
    assert world.fixes()[0]["status"] == "EXPIRED"
    assert client.post(f"/api/v1/remediations/{waiting['action_id']}/approve").status_code == 400


def test_the_next_incident_gets_its_own_proposal(world):
    world.kube.add_cron()
    world.kube.add(raw_job("backup-1", cron="backup"))
    world.scan()
    client.post(f"/api/v1/remediations/{world.fixes()[0]['action_id']}/reject")
    world.kube.add(raw_job("backup-2", "Complete", age=30, cron="backup"))
    world.scan()
    assert world.open_incidents() == set()
    with SessionLocal() as db:  # it was a while ago
        for act in db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == world.id):
            act.queued_at = datetime.now(timezone.utc) - timedelta(hours=2)
        db.commit()
    world.kube.add(raw_job("backup-3", age=10, cron="backup"))
    world.scan()
    assert [f["status"] for f in world.fixes()] == ["PENDING_APPROVAL", "REJECTED"]


def test_a_run_that_fails_after_the_agent_stopped_waiting_isnt_proposed_again(world):
    world.kube.add(raw_job("migrate"))
    world.kube.outcome = None
    world.scan()
    world.run(world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"]))
    (started,) = [world.kube.jobs[j["metadata"]["name"]] for j in world.kube.created]
    started["status"] = raw_job("x", "Failed", age=0)["status"]
    world.scan()
    assert world.issues()["migrate"]["fix_plan"]["action"] == "rerun_job"
    assert [f["status"] for f in world.fixes()] == ["UNVERIFIED"]


@pytest.mark.parametrize("days, reported", [(2, True), (8, False)])
def test_a_suspended_cronjob_is_left_alone(world, days, reported):
    world.kube.add_cron(suspend=True)
    world.kube.add(raw_job("backup-1", age=days * 86400, cron="backup"))
    world.scan()
    assert world.fixes() == []
    if not reported:
        assert world.issues() == {}, "no later run will ever close it"
        return
    issue = world.issues()["backup"]
    assert issue["job"]["rerun"] == "suspended" and issue["fix_plan"]["action"] is None
    assert "until somebody resumes it" in issue["fix_plan"]["fix"]
    assert world.ask("backup", "rerun_job").status_code == 409
    assert "switched it off" in agent.prepare_rerun("backup", NS, "a")[1]
    world.kube.jobs.clear()
    assert "switched it off" in agent.prepare_rerun("backup", NS, "a")[1], "also without a kept run"


def test_rules_that_dont_name_them_dont_allow_them(world):
    world.rules("approve", ["restart"])
    world.kube.add(raw_job("migrate"))
    world.scan()
    assert world.fixes() == []
    assert "don't allow this kind of fix: Run a job again." in world.ask("migrate", "rerun_job").json()["message"]


@pytest.mark.parametrize("name, action", [("other", "rerun_job"), ("migrate", "grow_volume"), ("web-0", "rerun_job"), ("target-workload", "grow_volume")])
def test_only_a_reported_problem_can_be_fixed(world, name, action):
    world.kube.add(raw_job("migrate"))
    world.scan()
    before = len(world.fixes())
    assert world.ask(name, action).status_code == 409
    assert len(world.fixes()) == before


def test_a_read_only_agent_gets_none(world):
    world.kube.add(raw_job("migrate"))
    world.scan(permissions={"profile": "readonly", "namespaces": []})
    assert world.fixes() == []


def test_a_volume_is_made_bigger_twice_a_day_at_most(world):
    world.kube.add_claim()
    for size in ("15Gi", "23Gi"):
        world.scan()
        assert world.run(world.approve(world.fixes(status="PENDING_APPROVAL")[0]["action_id"]))["verified"], size
        world.kube.used = world.kube.fs_size * 0.95
        with SessionLocal() as db:  # the two weren't within ten minutes, where another limit counts
            for act in db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == world.id):
                act.queued_at = act.completed_at = datetime.now(timezone.utc) - timedelta(hours=2)
            db.commit()
    world.scan()
    assert world.fixes(status="PENDING_APPROVAL") == []
    assert "already made bigger 2 times" in world.ask("data-db-0", "grow_volume").json()["message"]


def test_an_older_agent_gets_the_advice_only():
    job = {"pod_name": "migrate", "namespace": NS, "status": "JobFailed", "message": "x", "job": {"name": "migrate", "still_trying": False, "helm_hook": False}}
    volume = {"pod_name": "data", "namespace": NS, "status": "VolumeAlmostFull", "message": "x",
              "volume": {"percent": 95, "size": "10Gi", "storage_class": "gp3", "expandable": True, "shared": False}}
    assert plan_fix(job)["action"] is None and plan_fix(volume)["action"] is None
    assert plan_fix({**volume, "volume": {**volume["volume"], "can_grow": True}})["action"] == "grow_volume"
    assert plan_fix({**volume, "volume": {**volume["volume"], "can_grow": True, "shared": True}})["action"] is None


# ------------------------------------------------------------------------------------------------ what isn't run again

@pytest.mark.parametrize("job, rerun, says", [
    (raw_job("j", annotations={"helm.sh/hook": "post-install"}), "helm_hook", "helm upgrade"),
    (raw_job("j", annotations={"argocd.argoproj.io/hook": "PreSync"}), "argo_hook", "sync the app again"),
    (raw_job("j", owner={"kind": "Workflow", "name": "w", "controller": True}), "controlled", "Another program"),
    (raw_job("j", spec={"manualSelector": True}), "special", "create it again"),
    (raw_job("j", spec={"managedBy": "kueue.x-k8s.io/multikueue"}), "special", "create it again"),
])
def test_jobs_that_others_run_are_left_to_them(kube, job, rerun, says):
    kube.add(job)
    (issue,) = agent.collect_cluster_telemetry("c")["issues"]
    assert issue["job"]["rerun"] == rerun
    plan = plan_fix(issue)
    assert plan["action"] is None and says in plan["fix"]
    assert agent.prepare_rerun("j", NS, "a")[0] is None


@pytest.mark.parametrize("reason, scheduled, offered", [
    ("OOMKilled (exit code 137)", False, False), ("StartError (exit code 128)", False, False), ("Error (exit code 1)", False, True),
    ("OOMKilled (exit code 137)", True, True),  # it uses the CronJob's definition as it is by then
])
def test_a_copy_that_would_fail_the_same_way_isnt_offered(reason, scheduled, offered):
    issue = {"pod_name": "j", "namespace": NS, "status": "CronJobFailed" if scheduled else "JobFailed", "last_reason": reason,
             "job": {"name": "j", "still_trying": False, "helm_hook": False, "rerun": "ok"}}
    assert (plan_fix(issue)["action"] == "rerun_job") is offered


LONG = "nightly-export-of-all-orders-to-the-data-warehouse"


@pytest.mark.parametrize("name, run, tried", [
    ("migrate", agent.rerun_name("migrate", "act-1"), True),
    (LONG, agent.rerun_name(LONG, "act-1"), True),  # the agent shortens it
    ("migrate", "migrate", False),
    ("migrate-rerun-0a1b2c3d", "migrate-rerun-0a1b2c3d", False),  # the job's own name, not a run of another one
    ("migrate", "other-rerun-0a1b2c3d", False),
    ("migrate", "migrate-rerun-today", False),
    ("migrate", None, False),
])
@pytest.mark.parametrize("scheduled", [False, True])
def test_a_job_that_was_run_again_in_vain_needs_its_cause_removed(name, run, tried, scheduled):
    issue = {"pod_name": name, "namespace": NS, "status": "CronJobFailed" if scheduled else "JobFailed", "last_reason": "Error (exit code 3)",
             "job": {"name": run, "still_trying": False, "helm_hook": False, "rerun": "ok"}}
    plan = plan_fix(issue)
    assert plan["action"] == "rerun_job" and plan["needs_approval"] is True  # still possible: the cause may be gone by now
    assert plan["already_tried"] is tried
    assert plan["fix"].startswith("It was run again and failed too.") is tried
    assert "safe to run twice" in plan["fix"] and ("cause first" in plan["fix"]) is (tried or scheduled)


@pytest.mark.parametrize("schedule, spec, often", [
    ("* * * * *", {}, True), ("*/5 * * * *", {}, True), ("@hourly", {}, True), ("CRON_TZ=UTC 0 * * * *", {}, True),
    ("0 3 * * *", {}, False), ("0 */2 * * *", {}, False), ("0 * * * 1", {}, False), ("@daily", {}, False), ("", {}, False),
    ("* * * * *", {"suspend": True}, False),
])
def test_a_cronjob_that_runs_every_hour_needs_nobody(kube, schedule, spec, often):
    kube.add_cron(schedule=schedule, **spec)
    kube.add(raw_job("backup-1", cron="backup"))
    (issue,) = agent.collect_cluster_telemetry("c")["issues"]
    assert (issue["job"]["rerun"] == "often") is often
    assert (plan_fix(issue)["action"] is None) is (often or bool(spec))  # a suspended one was switched off


def _cluster(kube, *jobs, cron=False):
    if cron:
        kube.add_cron("j")
    for item in jobs:
        kube.add(item)


@pytest.mark.parametrize("jobs, cron, says", [
    ([], False, "no job or CronJob j"),
    ([raw_job("j", "Complete")], False, "last run worked"),
    ([raw_job("j", "")], False, "still tries it again"),
    ([raw_job("j-1", cron="j"), raw_job("j-2", "Complete", age=9, cron="j")], True, "last run worked"),
    ([raw_job("j-1", cron="j"), raw_job("j-2", "", age=9, cron="j")], True, "running again already"),
    ([raw_job("j"), raw_job("j-1", cron="j")], True, "both have this name"),
    ([raw_job("j", deletionTimestamp=_at())], False, "no job or CronJob j"),
])
def test_what_the_agent_checks_before_it_starts_a_job(kube, jobs, cron, says):
    _cluster(kube, *jobs, cron=cron)
    change, why = agent.prepare_rerun("j", NS, "a")
    assert change is None and says in why


def test_jobs_that_cant_be_read_arent_run(kube):
    kube.add(raw_job("j"))
    kube.unreadable = True
    assert "couldn't read" in agent.prepare_rerun("j", NS, "a")[1]


def test_a_cronjob_without_kept_runs_can_run(kube):
    kube.add_cron("j")
    assert agent.prepare_rerun("j", NS, "a")[0]["args"][:2] == ["create", "job"]


@pytest.mark.parametrize("title", ["j", "a" * 63, "a" * 39 + "-" * 5 + "b", "a.b-c", "j-rerun-0123abcd"])
def test_the_new_name_fits_and_belongs_to_the_fix(title):
    name = agent.rerun_name(title, "act-1")
    assert name == agent.rerun_name(title, "act-1") != agent.rerun_name(title, "act-2")
    assert len(name) <= 55 and agent.validate_k8s_name(name) == name and name.count("-rerun-") == 1


def test_a_name_on_a_job_that_isnt_one_is_ignored(kube):
    kube.add(raw_job("j", annotations={agent.RERUN_OF_ANNOTATION: "x; rm -rf"}))
    assert agent.collect_cluster_telemetry("c")["issues"][0]["pod_name"] == "j"


# ---------------------------------------------------------------------------------------------- how big a volume gets

@pytest.mark.parametrize("has, asked, size, says", [
    ("10Gi", None, "", "no size"), ("10Gi", None, "15Gi --x", "no size"), ("10Gi", None, "0Gi", "no size"), ("10Gi", None, "15Ti", "no size"),
    ("15Gi", None, "15Gi", "already has 15Gi"), ("20Gi", None, "15Gi", "already has 20Gi"),
    ("10Gi", "12Gi", "15Gi", "being made bigger already, from 10Gi to 12Gi"),
    ("10Gi", None, "21Gi", "more than this agent"), ("64Mi", None, "3Gi", "more than this agent"),
    ("", None, "15Gi", "no volume"),
])
def test_what_the_agent_checks_before_it_makes_a_volume_bigger(kube, has, asked, size, says):
    kube.add_claim("data", size=has, asked=asked)
    change, why = agent.prepare_growth("data", NS, size)
    assert change is None and says in why


def test_every_size_the_server_suggests_is_one_the_agent_accepts(kube):
    from app.services.fix_planner import bigger_volume

    for has in ("64Mi", "500Mi", "1Gi", "1536Mi", "2Gi", "3Gi", "10Gi", "100Gi", "1Ti", "16Ti", "10G"):
        kube.add_claim("data", size=has)
        change, why = agent.prepare_growth("data", NS, bigger_volume(has))
        assert change, (has, why)


def test_a_deleted_claim_is_left_alone(kube):
    assert "couldn't read" in agent.prepare_growth("data", NS, "15Gi")[1]


def test_a_volume_its_node_didnt_measure_yet_isnt_confirmed(kube, monkeypatch):
    kube.add_claim("data", size="15Gi")
    monkeypatch.setattr(agent, "measure_volumes", lambda *a: None)
    ok, verified, says = agent.verify_growth("data", NS, 15 * 1024, 10 * GIB)
    assert (ok, verified) == (True, False) and "hasn't measured it yet" in says


# ----------------------------------------------------------------------------------------------------- small rules

def test_the_signature_covers_the_size_and_older_messages_stay_the_same():
    task = {"action_id": "a", "action_type": "grow_volume", "cluster_id": "c", "expires_at": 1, "key_id": "k", "namespace": NS, "pod_name": "p"}
    assert b"target_size" not in action_message(task, "t")
    sized = {**task, "target_size": "15Gi"}
    assert action_message(sized, "t") == agent.ed25519_action_message(sized, "t")
    assert action_message(sized, "t") != action_message({**task, "target_size": "16Gi"}, "t")


@pytest.mark.parametrize("a, b, same", [
    (("data-db-0", "PersistentVolumeClaim"), ("data-db-1", "PersistentVolumeClaim"), False),
    (("data-db-0", "PersistentVolumeClaim"), ("data-db-0", "PersistentVolumeClaim"), True),
    (("db", "PersistentVolumeClaim"), ("db", "Job"), False),
    (("db", "Job"), ("db", None), True),
])
def test_jobs_and_volumes_are_told_apart_by_their_whole_name(a, b, same):
    owners = [(kind, name) if kind else None for name, kind in (a, b)]
    assert same_workload(a[0], b[0], *owners) is same


def test_an_unconfirmed_result_says_so_in_its_own_words():
    assert classify_agent_result("rerun_job", "COMPLETED", False, False, "kubectl create")[1].endswith("couldn't confirm that it worked.")


def test_migration_034_adds_and_removes_the_column(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    url = f"sqlite:///{(tmp_path / 'm034.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))

    def columns():
        engine = create_engine(url)
        try:
            return {c["name"] for c in inspect(engine).get_columns("remediation_actions")}
        finally:
            engine.dispose()

    command.upgrade(cfg, "034_target_size")
    assert "target_size" in columns()
    command.downgrade(cfg, "033_new_org_invites")
    assert "target_size" not in columns()
