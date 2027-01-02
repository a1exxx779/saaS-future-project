"""Problems that aren't pods (agent 1.19.0): a job that failed, a CronJob whose last run failed, and a volume that is almost
full. What the agent can't check is said, never left out.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import ssl
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

import app.agent.push_agent as agent
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB
from app.main import app
from app.services import alerting, notifier
from app.services.change_tracking_service import _collect_image_map
from app.services.fix_planner import JOB_FAILED, VOLUME_FULL, bigger_volume, failure_family, plan_fix
from app.services.runbooks import TRIGGER_KINDS
from app.services.security_audit import run_cluster_security_audit
from tests.db_cleanup import purge_clusters

client = TestClient(app)
NS = "shop"
GIB = 1024 ** 3


def _ago(seconds):
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------------------------------------- the cluster

def job(name, result="", *, attempts=0, ended=60, created=None, cron=None, reason="BackoffLimitExceeded", message="", **meta):
    status = {"failed": attempts}
    if result:
        status["conditions"] = [{"type": result, "status": "True", "reason": reason, "message": message, "lastTransitionTime": _ago(ended)}]
        if result == "Complete":
            status["completionTime"] = _ago(ended)
    owners = [{"kind": "CronJob", "name": cron, "controller": True}] if cron else []
    return {
        "metadata": {"name": name, "namespace": NS, "uid": f"uid-{name}", "creationTimestamp": _ago(ended + 60 if created is None else created),
                     "ownerReferences": owners, **meta},
        "spec": {"template": {"spec": {"containers": [{"name": "run", "image": "shop/migrate:7"}]}}},
        "status": status,
    }


def cronjob(name, last_success=None):
    return {"metadata": {"name": name, "namespace": NS}, "status": {"lastSuccessfulTime": _ago(last_success)} if last_success is not None else {}}


def attempt(job_name, n=1, *, code=1, reason="Error", message=None, phase="Failed", created=90):
    term = {"exitCode": code, "reason": reason, **({"message": message} if message else {})}
    return {
        "metadata": {"name": f"{job_name}-{n}", "namespace": NS, "uid": f"p-{job_name}-{n}", "creationTimestamp": _ago(created),
                     "ownerReferences": [{"kind": "Job", "name": job_name, "controller": True}]},
        "spec": {"nodeName": "n1", "containers": [{"name": "run", "image": "shop/migrate:7"}]},
        "status": {"phase": phase, "containerStatuses": [{"name": "run", "restartCount": 0, "state": {"terminated": term}}]},
    }


def database(name="db-0", claim="data-db-0", node="n1", started=3600, **volume):
    volume = volume or {"persistentVolumeClaim": {"claimName": claim}}
    return {
        "metadata": {"name": name, "namespace": NS, "uid": f"p-{name}"},
        "spec": {"nodeName": node, "containers": [{"name": "app", "image": "postgres:17"}], "volumes": [{"name": "data", **volume}]},
        "status": {"phase": "Running", "startTime": _ago(started),
                   "containerStatuses": [{"name": "app", "ready": True, "restartCount": 0, "state": {"running": {"startedAt": _ago(started)}}}]},
    }


def claim(name="data-db-0", size="10Gi", storage_class="gp3", uid="c1"):
    return {"metadata": {"name": name, "namespace": NS, "uid": uid}, "spec": {"storageClassName": storage_class},
            "status": {"phase": "Bound", "capacity": {"storage": size}}}


def node(name="n1", ready="True"):
    return {"metadata": {"name": name}, "status": {"conditions": [{"type": "Ready", "status": ready}]}}


def figures(percent, name="data-db-0", size=10 * GIB, files=5):
    free = size * (100 - percent) // 100
    return {"pods": [{"podRef": {"name": "db-0"}, "volume": [
        {"name": "token", "usedBytes": 1, "availableBytes": 1},
        {"name": "data", "pvcRef": {"name": name, "namespace": NS}, "capacityBytes": size, "usedBytes": size - free, "availableBytes": free,
         "inodesUsed": files, "inodesFree": 100 - files},
    ]}]}


@pytest.fixture
def scan(monkeypatch):
    """scan(pods, jobs=…, claims=…, stats=…): the agent's report. `scan.asked` lists the nodes whose figures were read."""
    for name in ("DISK_USAGE_INTERVAL", "VOLUME_FULL_PERCENT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(agent, "_failing_pods", {})
    monkeypatch.setattr(agent, "fetch_pod_metrics", dict)
    for reads_kubectl in ("collect_deployment_revisions", "collect_configmap_hashes", "collect_workload_revisions"):
        monkeypatch.setattr(agent, reads_kubectl, lambda *a, **k: [])
    monkeypatch.setattr(agent, "collect_trivy_operator_reports", lambda: None)
    reads = []
    monkeypatch.setattr(agent, "fetch_pod_logs", lambda pod, *a, **k: reads.append(pod) or f"log of {pod}")
    monkeypatch.setattr(agent, "fetch_pod_events", lambda *a, **k: ["Warning  BackoffLimitExceeded"])
    clock = {"now": 1000.0}
    real_measure = agent.measure_volumes
    monkeypatch.setattr(agent, "measure_volumes", lambda nodes, in_use, now: real_measure(nodes, in_use, clock["now"]))

    def _scan(*pods, jobs=(), cron=(), claims=(), nodes=(node(),), stats=None, classes=(), after=0):
        clock["now"] += after
        lists = {"pods": pods, "nodes": nodes, "jobs": jobs, "cronjobs": cron, "storageclasses": classes, "services": (), **dict.fromkeys([*agent._ROUTE_KINDS.values(), *agent._CERTIFICATE_KINDS.values()], ())}

        def _list(args):
            found = lists[args[1]]
            if isinstance(found, str):
                raise agent.ClusterUnreadable(found)
            return {"items": list(found)}

        def _stats(asked):
            _scan.asked.append(asked["metadata"]["name"])
            if isinstance(stats, str):
                raise agent.KubeletUnreadable(stats)
            return stats or {}

        monkeypatch.setattr(agent, "run_kubectl_json", _list)
        monkeypatch.setattr(agent, "list_claims", lambda: None if claims is None else list(claims))
        monkeypatch.setattr(agent, "_node_stats", _stats)
        _scan.report = agent.collect_cluster_telemetry("c")
        return _scan.report["issues"]

    _scan.asked, _scan.reads = [], reads
    return _scan


# -------------------------------------------------------------------------------------------------------------- jobs

def test_a_failed_job_is_one_issue_with_its_cause_and_log(scan):
    pods = [attempt("migrate", n, created=100 - n) for n in range(1, 5)]
    [issue] = scan(*pods, jobs=[job("migrate", "Failed", attempts=4)])
    assert (issue["pod_name"], issue["status"], issue["owner_kind"], issue["container_name"]) == ("migrate", "JobFailed", "Job", "run")
    assert issue["message"] == "Kubernetes tried it 4 times and gave up. The last attempt ended with Error (exit code 1)."
    assert issue["last_reason"] == "Error (exit code 1)" and issue["image"] == "shop/migrate:7"
    assert issue["log_tail"] == "log of migrate-4"  # the newest attempt
    assert scan.report["workloads"] == []  # its failed pods aren't listed as pods without a problem


def test_the_log_of_a_job_that_gave_up_is_read_once(scan):
    failed = [job("migrate", "Failed", attempts=1)]
    scan(attempt("migrate"), jobs=failed)
    [later] = scan(jobs=failed)  # Kubernetes has deleted its pod since
    assert scan.reads == ["migrate-1"] and later["log_tail"] == "log of migrate-1"
    scan()
    assert agent._JOB_DETAILS == {}


@pytest.mark.parametrize("make, reported", [
    (lambda: job("j", "Complete", attempts=2), False),  # worked in the end
    (lambda: job("j", attempts=2), False),  # Kubernetes is still trying
    (lambda: job("j", attempts=3), True),  # ... but it fails again and again
    (lambda: job("j", "Failed", attempts=1, ended=6 * 86400), True),
    (lambda: job("j", "Failed", attempts=1, ended=8 * 86400), False),  # history
    (lambda: job("j", "Failed", attempts=1, deletionTimestamp=_ago(5)), False),
    (lambda: job("j", attempts=9, deletionTimestamp=_ago(5)), False),
    (lambda: job("j", "Suspended"), False),
])
def test_when_a_job_counts_as_failed(scan, make, reported):
    assert [i["status"] for i in scan(attempt("j"), jobs=[make()])] == (["JobFailed"] if reported else [])


@pytest.mark.parametrize("make, pod, says", [
    (lambda: job("j", "Failed", attempts=1), {}, "Kubernetes tried it once and gave up."),
    (lambda: job("j", "Failed"), {}, "as often as the job allows"),  # restarts in one pod aren't counted as attempts
    (lambda: job("j", "Failed", reason="DeadlineExceeded"), {}, "ran longer than its time limit"),
    (lambda: job("j", "Failed", reason="PodFailurePolicy", message="Container run failed with exit code 42"), {}, "exit code 42"),
    (lambda: job("j", attempts=3), {}, "failed 3 times so far, and Kubernetes is still trying"),
    (lambda: job("j", "Failed", attempts=1), {"code": 137, "reason": "OOMKilled"}, "ended with OOMKilled (exit code 137)."),
    (lambda: job("j", "Failed", attempts=1), {"code": 128, "reason": "StartError", "message": 'exec: "/migrate": not found'}, 'exec: "/migrate": not found'),
])
def test_the_message_says_what_happened(scan, make, pod, says):
    [issue] = scan(attempt("j", **pod), jobs=[make()])
    assert says in issue["message"]


def test_an_attempt_that_just_ended_is_no_failing_pod(scan):
    """Its pod counts as running for a moment longer. The real-cluster test found this: one incident for each attempt."""
    ending = attempt("migrate", phase="Running")
    ended = ending["status"]["containerStatuses"][0]["state"]["terminated"]
    ended["finishedAt"] = _ago(2)
    assert scan(ending, jobs=[job("migrate")]) == []
    # Another container keeps the pod running, so the job never ends by itself.
    ended["finishedAt"] = _ago(300)
    assert [(i["pod_name"], i["status"]) for i in scan(ending, jobs=[job("migrate")])] == [("migrate-1", "Error")]


def test_the_pod_of_a_job_deleted_meanwhile_is_no_failing_pod(scan):
    """A CronJob keeps only its last runs. The jobs are read after the pods, so a pod can belong to a run that was deleted in
    between. The real-cluster test found this: a second incident, closed again by the next report."""
    old = attempt("backup-1")
    [issue] = scan(old, attempt("backup-2"), jobs=[job("backup-2", "Failed", cron="backup")], cron=[cronjob("backup")])
    assert (issue["pod_name"], issue["status"]) == ("backup", "CronJobFailed")
    assert scan.report["workloads"] == []
    still_ending = attempt("backup-1", phase="Running")
    still_ending["status"]["containerStatuses"][0]["state"]["terminated"]["finishedAt"] = _ago(2)
    assert scan(still_ending, jobs=[]) == []

    # Without the permission to read jobs, and for another program's kind of job, the pod is all there is to report.
    assert [i["pod_name"] for i in scan(old, jobs="kubectl get jobs: Forbidden")] == [old["metadata"]["name"]]
    old["metadata"]["ownerReferences"][0]["apiVersion"] = "batch.volcano.sh/v1alpha1"
    assert [i["pod_name"] for i in scan(old, jobs=[])] == [old["metadata"]["name"]]


def restarting(restarts, state=None, sidecar=False):
    """A job's pod whose container Kubernetes restarts in place (restartPolicy: OnFailure)."""
    pod = attempt("sync", phase="Running")
    crashed = {"terminated": {"exitCode": 4, "reason": "Error", "finishedAt": _ago(5)}}
    status = {"name": "run", "restartCount": restarts, "state": state or {"waiting": {"reason": "CrashLoopBackOff"}}, "lastState": crashed}
    if sidecar:
        pod["spec"]["initContainers"] = [{"name": "run", "restartPolicy": "Always"}]
    pod["status"] = {"phase": "Running", "initContainerStatuses" if sidecar else "containerStatuses": [status]}
    return pod


def test_restarts_in_one_pod_are_attempts_of_the_job(scan):
    def sync(result=""):
        made = job("sync", result, attempts=1 if result else 0)
        made["spec"]["template"]["spec"]["restartPolicy"] = "OnFailure"
        return made

    assert scan(restarting(1), jobs=[sync()]) == []  # two attempts
    [issue] = scan(restarting(2), jobs=[sync()])
    assert (issue["pod_name"], issue["status"]) == ("sync", "JobFailed") and issue["log_tail"] == "log of sync-1"
    assert issue["message"] == ("It has failed 3 times so far, and Kubernetes is still trying again. The last attempt ended with Error (exit code 4).")
    running = {"running": {"startedAt": _ago(1)}}
    assert "failed 3 times" in scan(restarting(3, running), jobs=[sync()])[0]["message"]  # the fourth attempt runs
    # When it gives up, Kubernetes deletes the pod and counts one failure: the cause and the log stay.
    [issue] = scan(jobs=[sync("Failed")])
    assert issue["log_tail"] == "log of sync-1" and issue["last_reason"] == "Error (exit code 4)"
    assert "as often as the job allows" in issue["message"]


def test_the_log_of_a_job_that_still_tries_is_the_last_attempts(scan):
    trying = [job("j", attempts=3)]
    assert scan(attempt("j", 3), jobs=trying)[0]["log_tail"] == "log of j-3"
    assert scan(attempt("j", 3), attempt("j", 4, created=10), jobs=trying)[0]["log_tail"] == "log of j-4"


def test_a_sidecar_that_crashes_is_no_attempt_of_the_job(scan):
    assert [(i["pod_name"], i["status"]) for i in scan(restarting(9, sidecar=True), jobs=[job("sync")])] == [("sync-1", "CrashLoopBackOff")]


def test_a_job_whose_pod_cant_start_is_still_reported_as_that_pod(scan):
    """It never fails by itself: Kubernetes waits for the image without end."""
    waiting = attempt("migrate", phase="Pending")
    waiting["status"]["containerStatuses"][0]["state"] = {"waiting": {"reason": "ImagePullBackOff"}}
    assert [(i["pod_name"], i["status"]) for i in scan(waiting, jobs=[job("migrate")])] == [("migrate-1", "ImagePullBackOff")]


def test_a_cronjob_is_one_issue_until_a_run_succeeds(scan):
    runs = [job(f"nightly-{n}", "Failed", attempts=1, ended=n * 3600, cron="nightly") for n in (1, 2, 3)]
    earlier = job("nightly-4", "Complete", ended=4 * 3600, cron="nightly")
    [issue] = scan(jobs=[earlier, *runs], cron=[cronjob("nightly", 4 * 3600)])
    assert (issue["pod_name"], issue["status"], issue["owner_name"]) == ("nightly", "CronJobFailed", "nightly")
    assert issue["message"].startswith("Its last 3 runs failed, the last one is nightly-1. ") and issue["job"]["name"] == "nightly-1"
    # The next run is on its way: nobody knows yet whether it works.
    assert len(scan(jobs=[*runs, job("nightly-0", created=5, cron="nightly")], cron=[cronjob("nightly", 4 * 3600)])) == 1
    assert scan(jobs=[*runs, job("nightly-0", "Complete", ended=5, cron="nightly")], cron=[cronjob("nightly", 5)]) == []


def test_a_monthly_cronjob_stays_failed_longer_than_a_job_would(scan):
    assert len(scan(jobs=[job("m-1", "Failed", attempts=1, ended=20 * 86400, cron="m")], cron=[cronjob("m")])) == 1


def test_a_cronjob_that_keeps_no_successful_runs(scan):
    """Only its own status says that a later run worked."""
    failed = [job("n-1", "Failed", attempts=1, ended=3600, cron="n")]
    assert scan(jobs=failed, cron=[cronjob("n", 60)]) == []
    assert len(scan(jobs=failed, cron=[cronjob("n", 7200)])) == 1


def test_a_list_that_fails_once_doesnt_close_the_incident(scan):
    failed = [job("migrate", "Failed", attempts=1)]
    assert len(scan(attempt("migrate"), jobs=failed)) == 1
    assert [i["status"] for i in scan(attempt("migrate"), jobs="kubectl get jobs -A failed: no answer within 60 s")] == ["JobFailed"]
    assert scan.report["not_checked"] == []


def test_without_permission_a_failed_attempt_is_reported_as_before_and_said_so(scan):
    """An agent image that is newer than its Helm release's permissions."""
    denied = 'kubectl get jobs -A failed: Error from server (Forbidden): jobs.batch is forbidden: User "x" cannot list'
    assert [(i["pod_name"], i["status"]) for i in scan(attempt("migrate"), jobs=denied)] == [("migrate-1", "Error")]
    [reason] = scan.report["not_checked"]
    assert reason.startswith("Failed jobs: the agent isn't allowed")


def test_a_pod_with_the_name_of_a_job_comes_first(scan):
    pod = attempt("other")
    pod["metadata"].update(name="migrate", ownerReferences=[])
    issues = scan(pod, jobs=[job("migrate", "Failed", attempts=1)])
    assert [(i["pod_name"], i["status"]) for i in issues] == [("migrate", "Error")]


def test_only_the_newest_failed_jobs_are_sent_and_few_logs_read(scan):
    many = [job(f"j-{n}", "Failed", attempts=1, ended=60 + n) for n in range(agent.MAX_JOB_ISSUES + 5)]
    issues = scan(*(attempt(f"j-{n}") for n in range(20)), jobs=many)
    assert len(issues) == agent.MAX_JOB_ISSUES and issues[0]["pod_name"] == "j-0"
    assert len(scan.reads) == agent.MAX_JOB_DETAILS


# ------------------------------------------------------------------------------------------------------------ volumes

GROWS = {"metadata": {"name": "gp3"}, "allowVolumeExpansion": True}
FIXED = {"metadata": {"name": "gp3"}}


def test_an_almost_full_volume_is_reported_with_who_uses_it(scan):
    [issue] = scan(database(), claims=[claim()], stats=figures(93), classes=[GROWS])
    assert (issue["pod_name"], issue["status"], issue["last_reason"]) == ("data-db-0", "VolumeAlmostFull", "93% full")
    assert issue["message"] == "It is 93% full: 717 MiB of 10 GiB left. Used by db-0."
    assert issue["volume"] == {"percent": 93, "size": "10Gi", "storage_class": "gp3", "expandable": True, "shared": False, "can_grow": True, "growing_to": None}
    assert scan.report["problematic_pods_count"] == 1 and scan.report["not_checked"] == []


def test_the_limit_and_the_margin_below_it(scan, monkeypatch):
    def percent(value):
        return len(scan(database(), claims=[claim()], stats=figures(value), after=61))

    assert [percent(p) for p in (89, 90, 86, 84, 89)] == [0, 1, 1, 0, 0]
    monkeypatch.setenv("VOLUME_FULL_PERCENT", "80")
    assert percent(82) == 1
    monkeypatch.setenv("VOLUME_FULL_PERCENT", "a lot")
    assert percent(80) == 0


def test_a_volume_can_run_out_of_files_too(scan):
    [issue] = scan(database(), claims=[claim()], stats=figures(40, files=97))
    assert issue["message"].startswith("It has used 97% of the number of files it can hold, and 40% of its space.")
    assert issue["last_reason"] == "97% of its files"


def test_a_shared_disk_is_named_as_such(scan):
    [issue] = scan(database(), claims=[claim(size="1Gi")], stats=figures(95, size=100 * GIB), classes=[GROWS])
    assert "the disk behind it, which is larger than the claim (1Gi)" in issue["message"] and issue["volume"]["shared"] is True


def test_nodes_are_asked_once_a_minute_and_only_those_with_volumes(scan):
    pods = [database(), database("cache-0", "x", "n2", emptyDir={})]
    nodes = [node(), node("n2")]
    scan(*pods, nodes=nodes, claims=[claim()], stats=figures(10))
    scan(*pods, nodes=nodes, claims=[claim()], stats=figures(10), after=30)
    assert scan.asked == ["n1"]
    scan(*pods, nodes=nodes, claims=[claim()], stats=figures(10), after=31)
    assert scan.asked == ["n1", "n1"]


def test_the_last_figures_count_while_a_node_doesnt_answer(scan):
    assert len(scan(database(), claims=[claim()], stats=figures(95))) == 1
    assert len(scan(database(), claims=[claim()], stats="unreachable", after=61)) == 1
    assert scan.report["not_checked"] == ["How full volumes are, on 1 of 1 node: the node didn't answer the agent (port 10250)."]
    scan(database(), claims=[claim()], stats=figures(95), after=120)
    assert len(scan.asked) == 2  # left alone for a while
    assert len(scan(database(), claims=[claim()], stats=figures(20), after=900)) == 0
    assert scan.report["not_checked"] == []


def test_figures_go_with_their_claim(scan):
    assert len(scan(database(), claims=[claim()], stats=figures(95))) == 1
    assert len(scan(claims=[claim()])) == 1  # scaled to zero: its disk is as full as before
    assert len(scan(claims=None)) == 1  # the claims couldn't be listed this time
    assert scan(claims=[claim(uid="another")]) == []


def test_a_node_that_is_down_is_not_waited_for(scan):
    scan(database(), nodes=[node(ready="Unknown")], claims=[claim()], stats=figures(95))
    assert scan.asked == [] and "didn't answer" in scan.report["not_checked"][0]
    assert len(scan(database(), claims=[claim()], stats=figures(95), after=5)) == 1  # it is back


def test_a_slow_cluster_is_read_in_turns(scan, monkeypatch):
    monkeypatch.setattr(agent, "_KUBELETS_SECONDS", -1)
    pods, nodes = [database(f"db-{n}", f"d{n}", f"n{n}") for n in range(9)], [node(f"n{n}") for n in range(9)]
    scan(*pods, nodes=nodes)
    assert scan.asked == [] and scan.report["not_checked"] == []
    monkeypatch.setattr(agent, "_KUBELETS_SECONDS", 5)
    scan(*pods, nodes=nodes)
    assert sorted(scan.asked) == [f"n{n}" for n in range(9)]


@pytest.mark.parametrize("why, says", [("certificate", "serverTLSBootstrap"), ("forbidden", "nodes/stats")])
def test_why_volumes_cant_be_checked_is_said(scan, why, says):
    assert scan(database(), claims=[claim()], stats=why) == []
    [reason] = scan.report["not_checked"]
    assert reason.startswith("How full volumes are, on 1 of 1 node: ") and says in reason


def test_storage_that_doesnt_report_is_said_but_not_for_a_new_volume(scan):
    scan(database(started=20), claims=[claim()])
    assert scan.report["not_checked"] == []
    scan(database(), claims=[claim()], after=61)
    assert scan.report["not_checked"][0].startswith("How full 1 of 1 volume is (shop/data-db-0): the storage doesn't report it.")
    scan()
    assert scan.report["not_checked"] == []  # no volumes, nothing to miss


def test_a_volume_kubernetes_makes_for_one_pod(scan):
    [issue] = scan(database(ephemeral={"volumeClaimTemplate": {}}), claims=[claim("db-0-data")], stats=figures(95, "db-0-data"))
    assert issue["pod_name"] == "db-0-data" and "Used by db-0." in issue["message"]


@pytest.mark.parametrize("odd", [
    {"pods": None}, {"pods": [None, {"volume": None}, {"volume": [{"pvcRef": {"name": "x"}}]}]},
    {"pods": [{"volume": [{"pvcRef": {"name": "x"}, "usedBytes": 0, "availableBytes": 0}]}]},
    {"pods": [{"volume": [{"pvcRef": {"name": "x"}, "usedBytes": "9", "availableBytes": 1}]}]},
])
def test_odd_figures_are_no_figures(odd):
    assert agent.volume_figures(odd) == {}


def test_figures_of_another_form_dont_stop_the_report(scan):
    assert scan(database(), claims=[claim()], stats={"pods": 5}) == []
    assert "didn't answer" in scan.report["not_checked"][0]


# ------------------------------------------------------------------------------------------- how a node is asked

def _certificate(name, issuer=None, *, ip=None):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(timezone.utc)
    builder = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(issuer[0].subject if issuer else subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=issuer is None, path_length=None), critical=True)
    )
    if ip:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))]), critical=False)
    signer = issuer[1] if issuer else key
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    aki = x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key())
    builder = builder.add_extension(ski, critical=False).add_extension(aki, critical=False)
    if issuer is None:
        usage = dict.fromkeys(("digital_signature", "content_commitment", "key_encipherment", "data_encipherment", "key_agreement",
                               "encipher_only", "decipher_only"), False)
        builder = builder.add_extension(x509.KeyUsage(key_cert_sign=True, crl_sign=True, **usage), critical=True)
    return builder.sign(signer, hashes.SHA256()), key


def _pem(certificate, key=None):
    pem = certificate.public_bytes(serialization.Encoding.PEM)
    if key is not None:
        pem += key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return pem


@pytest.fixture
def kubelet(tmp_path):
    """kubelet(status, body, signed=…): a node's HTTPS port with such an answer -> (port, the service account's folder, requests)."""
    ca = _certificate("cluster")
    servers = []

    def _start(status=200, body=b'{"pods": []}', *, signed=True, headers=()):
        requests = []

        class Kubelet(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append((self.path, self.headers.get("Authorization")))
                self.send_response(status)
                for header in headers:
                    self.send_header(*header)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        served = _certificate("n1", ca if signed else None, ip="127.0.0.1")
        (tmp_path / "node.pem").write_bytes(_pem(*served))
        (tmp_path / "ca.crt").write_bytes(_pem(ca[0]))
        (tmp_path / "token").write_text("the-agents-token\n")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tmp_path / "node.pem")
        server = HTTPServer(("127.0.0.1", 0), Kubelet)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.handle_error = lambda *a: None  # a refused handshake is what one test wants
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        servers.append(server)
        return server.server_port, str(tmp_path), requests

    yield _start
    for server in servers:
        server.shutdown()
        server.server_close()


def _why(port, account):
    with pytest.raises(agent.KubeletUnreadable) as refused:
        agent.read_kubelet_stats("127.0.0.1", port, account)
    return str(refused.value)


def test_the_kubelet_is_asked_with_the_agents_token(kubelet, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")  # the way to ZELQORA, not to a node
    port, account, requests = kubelet(body=json.dumps(figures(95)).encode())
    assert agent.volume_figures(agent.read_kubelet_stats("127.0.0.1", port, account))[(NS, "data-db-0")]["space"] == 95
    assert requests == [("/stats/summary", "Bearer the-agents-token")]


def test_a_node_the_cluster_didnt_sign_never_gets_the_token(kubelet):
    port, account, requests = kubelet(signed=False)
    assert _why(port, account) == "certificate" and requests == []


@pytest.mark.parametrize("status, body, headers, why", [
    (403, b"", (), "forbidden"), (401, b"", (), "forbidden"), (500, b"", (), "unreachable"), (200, b"not json", (), "unreachable"),
    (200, b"[]", (), "unreachable"), (302, b"", (("Location", "https://elsewhere.example.com/"),), "unreachable"),
])
def test_other_answers_of_a_kubelet(kubelet, status, body, headers, why):
    port, account, requests = kubelet(status, body, headers=headers)
    assert _why(port, account) == why and len(requests) == 1


def test_an_answer_without_end_is_not_read(kubelet, monkeypatch):
    monkeypatch.setattr(agent, "_KUBELET_MAX_BYTES", 10)
    port, account, _requests = kubelet(body=b" " * 11)
    assert _why(port, account) == "unreachable"


def test_nobody_answers(tmp_path):
    assert _why(1, str(tmp_path)) == "unreachable"  # not even a certificate to check with


def test_in_the_cluster_the_node_is_asked_directly_and_outside_through_the_api_server(monkeypatch, tmp_path):
    n1 = {"metadata": {"name": "n1"}, "status": {
        "addresses": [{"type": "Hostname", "address": "n1"}, {"type": "InternalIP", "address": "10.0.0.7"}],
        "daemonEndpoints": {"kubeletEndpoint": {"Port": 10255}}}}
    monkeypatch.setattr(agent, "_SERVICE_ACCOUNT", str(tmp_path))
    paths = []
    monkeypatch.setattr(agent, "_kubectl_raw_json", lambda path, timeout: paths.append(path) or ({"pods": []}, "ok"))
    assert agent._node_stats(n1) == {"pods": []} and paths == ["/api/v1/nodes/n1/proxy/stats/summary"]
    monkeypatch.setattr(agent, "_kubectl_raw_json", lambda path, timeout: (None, "forbidden"))
    with pytest.raises(agent.KubeletUnreadable, match="forbidden"):
        agent._node_stats(n1)

    (tmp_path / "token").write_text("t")
    monkeypatch.setattr(agent, "read_kubelet_stats", lambda host, port: {"asked": (host, port)})
    assert agent._node_stats(n1) == {"asked": ("10.0.0.7", 10255)}
    with pytest.raises(agent.KubeletUnreadable, match="unreachable"):
        agent._node_stats({"metadata": {"name": "n2"}, "status": {}})


# ----------------------------------------------------------------------------------------------------- what to do

def _job_issue(**more):
    return {"pod_name": "migrate", "namespace": NS, "status": "JobFailed", "message": "Kubernetes tried it 4 times and gave up.",
            "last_reason": "Error (exit code 1)", "log_tail": "boom", "owner_kind": "Job", "job": {"name": "migrate"}, **more}


def test_the_plan_for_a_failed_job():
    plan = plan_fix(_job_issue())
    assert (plan["kind"], plan["action"], plan["automatic"]) == (JOB_FAILED, None, False)
    assert plan["problem"] == "Job migrate failed. Kubernetes tried it 4 times and gave up."
    assert "if it is safe to run twice" in plan["fix"] and plan["command"] == "kubectl logs job/migrate -n shop"
    assert plan_fix(_job_issue(log_tail=None))["command"] == "kubectl describe job migrate -n shop"


@pytest.mark.parametrize("more, says", [
    ({"last_reason": "OOMKilled (exit code 137)"}, "raise the memory limit"),
    ({"job": {"name": "migrate", "still_trying": True}}, "tries it again by itself"),
    ({"job": {"name": "migrate", "helm_hook": True}}, "run the helm upgrade again"),
    ({"status": "CronJobFailed", "job": {"name": "migrate-7"}}, "next scheduled time"),
])
def test_what_to_do_about_a_job(more, says):
    assert says in plan_fix(_job_issue(**more))["fix"]


def test_a_cronjob_is_planned_with_its_run():
    plan = plan_fix(_job_issue(pod_name="nightly", status="CronJobFailed", job={"name": "nightly-7"}))
    assert plan["problem"].startswith("Scheduled job nightly failed.") and plan["command"] == "kubectl logs job/nightly-7 -n shop"
    assert plan_fix(_job_issue(pod_name="nightly", status="CronJobFailed", job=None))["command"] == "kubectl get cronjobs -n shop"


def _volume_issue(**volume):
    return {"pod_name": "data-db-0", "namespace": NS, "status": "VolumeAlmostFull", "message": "It is 93% full.", "owner_kind": "PersistentVolumeClaim",
            "volume": {"size": "10Gi", "storage_class": "gp3", "expandable": True, "shared": False, **volume}}


def test_the_plan_for_a_volume_that_can_grow():
    plan = plan_fix(_volume_issue())
    assert (plan["kind"], plan["action"]) == (VOLUME_FULL, None)
    assert plan["problem"] == "Volume data-db-0 is almost full. It is 93% full. When it is full, apps that write to it fail."
    assert "from 10Gi to 15Gi" in plan["fix"] and "can't be made smaller again" in plan["fix"]
    assert plan["command"] == """kubectl patch pvc data-db-0 -n shop -p '{"spec":{"resources":{"requests":{"storage":"15Gi"}}}}'"""


@pytest.mark.parametrize("volume, says", [
    ({"expandable": False}, "storage class 'gp3' doesn't allow making volumes bigger"),
    ({"expandable": None}, "if its storage class allows that"),
    ({"shared": True}, "doesn't add space"),
    ({"size": None}, "if its storage class allows that"),
])
def test_a_bigger_volume_is_only_suggested_where_it_helps(volume, says):
    plan = plan_fix(_volume_issue(**volume))
    assert says in plan["fix"] and plan["command"] == "kubectl describe pvc data-db-0 -n shop"


@pytest.mark.parametrize("size, bigger", [("10Gi", "15Gi"), ("1Gi", "2Gi"), ("500Mi", "2Gi"), ("20Mi", "2Gi"), ("25Gi", "38Gi"), ("1Ti", "1536Gi"),
                                          ("0", None), ("", None), (None, None), (7, None), ("lots", None)])
def test_the_suggested_size(size, bigger):
    assert bigger_volume(size) == bigger


@pytest.mark.parametrize("issue", [
    _volume_issue() | {"pod_name": "x; rm -rf ~"}, _volume_issue() | {"namespace": "$(id)"}, _volume_issue(storage_class="'; id"),
    _job_issue(job={"name": "x`id`"}), _job_issue(namespace="a b"), _job_issue(job="text"), _volume_issue() | {"volume": ["x"]},
])
def test_a_report_with_other_names_puts_nothing_into_a_command(issue):
    plan = plan_fix(issue)
    assert not any(bad in plan["command"] for bad in ("rm -rf", "$(", "`", "a b", "'; id"))


def test_these_problems_are_told_apart_and_no_runbook_is_proposed():
    assert [failure_family(s) for s in ("JobFailed", "CronJobFailed", "VolumeAlmostFull")] == ["job", "job", "disk"]
    assert not {JOB_FAILED, VOLUME_FULL} & set(TRIGGER_KINDS)  # a runbook's steps act on a pod's workload


# --------------------------------------------------------------------------------------------------- the whole way

def test_from_the_report_to_the_incident_and_back(scan):
    data = client.post("/api/v1/clusters", json={"name": f"jobs-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid, headers = data["cluster_id"], {"X-Zelqora-Agent-Token": data["agent_token"]}

    def push():
        res = client.post("/api/v1/telemetry/push", json={**scan.report, "cluster_id": cid}, headers=headers)
        assert res.status_code == 200, res.text

    def incidents():
        with SessionLocal() as db:
            return {(i.pod_name, i.issue_type, i.status) for i in db.query(IncidentDB).filter(IncidentDB.cluster_id == cid)}

    try:
        secret = "password=hunter2hunter2"
        scan(database(), attempt("migrate", reason="StartError", message=secret), jobs=[job("migrate", "Failed", attempts=1)],
             claims=[claim()], stats=figures(93), classes=[GROWS])
        push()
        assert incidents() == {("migrate", "JobFailed", "ACTIVE"), ("data-db-0", "VolumeAlmostFull", "ACTIVE")}
        shown = client.get(f"/api/v1/clusters/{cid}").json()
        plans = {i["pod_name"]: i["fix_plan"] for i in shown["issues"]}
        assert plans["migrate"]["kind"] == JOB_FAILED and "from 10Gi to 15Gi" in plans["data-db-0"]["fix"]
        assert "hunter2" not in json.dumps(shown)
        assert shown["not_checked"] == []

        # None of the two is a pod for the rest of ZELQORA either.
        assert [i["restart_impact"] for i in shown["issues"]] == [None, None]
        events = client.get(f"/api/v1/clusters/{cid}/events").json()
        objects = {e["object"] for e in (events if isinstance(events, list) else events["events"])}
        assert {"job/migrate", "pvc/data-db-0"} <= objects and not any(o.startswith("pod/") for o in objects)
        with SessionLocal() as db:
            cluster = db.get(ClusterDB, cid)
            audited = {f["resource"] for f in run_cluster_security_audit([cluster])["findings"]}
            assert audited == {"pod/db-0"}  # its own settings, not the job or the volume

        scan(database(), claims=[claim(size="15Gi")], stats=figures(62, size=15 * GIB), after=61)
        push()
        assert {status for *_who, status in incidents()} == {"RESOLVED"}

        scan(database(), claims=[claim()], stats="forbidden", after=61)
        push()
        assert "nodes/stats" in client.get(f"/api/v1/clusters/{cid}").json()["not_checked"][0]
    finally:
        with SessionLocal() as db:
            purge_clusters(db, cid)


@pytest.mark.parametrize("status, kind, command", [
    ("JobFailed", "Job", "kubectl describe job nightly -n shop"),
    ("CronJobFailed", "Scheduled job", "kubectl get cronjobs -n shop"),
    ("VolumeAlmostFull", "Volume", "kubectl describe pvc nightly -n shop"),
    ("ServiceWithoutPods", "Service", "kubectl describe service nightly -n shop"),
    ("IngressWithoutService", "Ingress", "kubectl describe ingress nightly -n shop"),
    ("HTTPRouteWithoutService", "HTTP route", "kubectl describe httproute nightly -n shop"),
])
def test_an_alert_names_what_fails(monkeypatch, status, kind, command):
    incident = IncidentDB(cluster_id="c", org_id="o", cluster_name="prod", pod_name="nightly", namespace=NS, issue_type=status, severity="WARNING", message="It failed.")
    alert = alerting.alert_for_incident(incident, 0)
    assert alert.summary == f"{kind} nightly in shop is in state {status}" and not any("Restarts" in d for d in alert.details)

    sent = []
    monkeypatch.setattr(alerting, "send_email", lambda to, subject, text: sent.append(text) or (True, None))
    alerting._send_email("a@example.com", alert, False)
    assert f"\n{kind}:" in sent[0] and "Pod" not in sent[0].replace(status, "")

    class Channel:
        async def __aenter__(self): return self
        async def __aexit__(self, *_): return False
        async def post(self, _url, json, timeout): return sent.append(json) or SimpleNamespace(status_code=200)

    monkeypatch.setattr(notifier, "safe_async_http_client", lambda *_a, **_k: Channel())
    common = ("https://hooks.example.com/x", "prod", status, "WARNING", alert.summary)
    assert asyncio.run(notifier.send_slack_alert(*common, alert.details, pod_name="nightly", namespace=NS))
    assert asyncio.run(notifier.send_msteams_alert(*common, pod_name="nightly", namespace=NS))
    slack, teams = sent[1:]
    assert f"{kind.lower()} `nightly`" in slack["text"]
    assert command in slack["attachments"][0]["fields"][3]["value"]
    assert kind in [f["name"] for f in teams["sections"][0]["facts"]]
    assert not [w for w in re.findall(r"\w+", json.dumps([slack, teams])) if w.lower() in ("pod", "pods")]


def test_the_image_of_a_failed_job_is_no_new_version_of_the_app_with_its_name():
    issue = {"pod_name": "db", "namespace": NS, "image": "shop/migrate:7"}
    assert _collect_image_map([{**issue, "status": "JobFailed"}]) == {}
    assert _collect_image_map([{**issue, "status": "OOMKilled"}]) == {(NS, "db"): "shop/migrate:7"}


@pytest.mark.parametrize("sent, shown", [(None, []), ("x", 422), (["a", 5, None, "b" * 900], ["a", "b" * 399 + "…"])])
def test_what_an_agent_sends_as_not_checked(sent, shown):
    data = client.post("/api/v1/clusters", json={"name": f"nc-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid = data["cluster_id"]
    try:
        res = client.post("/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": data["agent_token"]},
                          json={"cluster_id": cid, "cluster_name": "nc", "total_pods": 1, "issues": [], "not_checked": sent})
        if shown == 422:
            assert res.status_code == 422
        else:
            assert client.get(f"/api/v1/clusters/{cid}").json()["not_checked"] == shown
    finally:
        with SessionLocal() as db:
            purge_clusters(db, cid)
