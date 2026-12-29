"""Roadmap item 19, part B: a fix waiting for approval shows its rollback plan: what happens if it fails, how it is
watched after, and how it would be undone by hand. The plan must say what the agent really does."""

import itertools

import pytest

from app.agent import push_agent as pa
from app.services import remediation_preview as rp
from tests.action_keys import AGENT_TOKEN, signed
from tests.agent_fakes import FakeCluster, proc
from tests.test_v4_item19a_dry_run import DEPLOYMENTS, NS, _act, _cluster_obj, _listed, _queue, _register_cluster, _set


def plan(action, deployments=DEPLOYMENTS, dry_run=None, **extra):
    act = _act(action, **extra)
    return rp.build_rollback_plan(act, rp.build_preview(act, _cluster_obj(deployments)), dry_run)


def passed(workload, **extra):
    return {"state": "PASSED", "workload": workload, "details": "Kubernetes accepted every change.", **extra}


# --------------------------------------------------------------------------- what each plan says


def test_a_restart_has_nothing_to_undo_and_is_undone_if_it_never_gets_ready():
    p = plan("restart")
    assert p["reversible"] == "nothing_to_undo" and p["undo_commands"] == []
    assert "rollout undo on deployment/web by itself" in p["on_failure"]
    assert "15 minutes" in p["watch"] and "regressed" in p["watch"]
    assert "incident stays open" in p["on_failure"]


def test_a_memory_raise_is_undone_to_the_revision_running_now():
    p = plan("scale_memory", dry_run=passed("deployment/web", memory_limit="384Mi", container="app"))
    assert p["reversible"] == "yes"
    assert p["undo_commands"] == ["kubectl rollout undo deployment/web -n shop --to-revision=7"]
    # The dry run's limit is the new one: the sentence is about the old one, which this report doesn't have.
    assert p["undo"] == "Put the old memory limit back by rolling deployment/web back to the revision before the fix."
    assert "out-of-memory kills come back" in " ".join(p["caveats"])
    assert "by itself" in p["on_failure"]


def test_a_rollback_is_never_undone_automatically_but_can_be_by_hand():
    p = plan("rollback")
    assert p["reversible"] == "yes"
    assert "Not undone automatically" in p["on_failure"]
    assert p["undo_commands"] == ["kubectl rollout undo deployment/web -n shop --to-revision=7"]
    assert "revision 7" in p["undo"] and "the version that was failing" in " ".join(p["caveats"])


def test_deleting_a_pod_or_clearing_finalizers_cant_be_undone():
    delete = plan("delete")
    assert delete["reversible"] == "no" and delete["undo_commands"] == []
    assert "emptyDir" in delete["undo"]
    fin = plan("clear_finalizers")
    assert fin["reversible"] == "no" and "30 s" in fin["watch"] and "30 s" in fin["on_failure"]
    assert "volume still attached" in fin["undo"]


def test_a_coredns_reload_has_nothing_to_undo():
    p = plan("coredns_reload", deployments=[])
    assert p["reversible"] == "nothing_to_undo"
    assert "deployment/coredns in kube-system" in p["on_failure"]


def test_an_unknown_action_has_no_plan_to_run():
    p = plan("mystery")
    assert p["reversible"] == "no" and p["undo_commands"] == []
    assert "Unknown action" in p["on_failure"]


def test_a_statefulset_named_by_the_dry_run_is_undone_without_a_revision():
    # Only Deployments' revision numbers are reported; another kind is undone to its previous revision.
    p = plan("scale_memory", deployments=[], pod="db-0",
             dry_run=passed("statefulset/db", details="statefulset/db uses the OnDelete update strategy, so ..."))
    assert p["undo_commands"] == ["kubectl rollout undo statefulset/db -n shop"]
    caveats = " ".join(p["caveats"])
    assert "right after the fix" in caveats and "OnDelete" in caveats
    assert "replaces pod db-0 again" in p["on_failure"]


def test_a_revision_is_only_used_for_the_deployment_it_belongs_to():
    # The agent found another owner than the Deployment the preview matched by name: its revision would be wrong.
    p = plan("rollback", dry_run=passed("deployment/web-canary"))
    assert p["undo_commands"] == ["kubectl rollout undo deployment/web-canary -n shop"]
    assert "revision 7" not in p["undo"]


def test_without_a_known_workload_no_command_is_offered():
    p = plan("scale_memory", deployments=[])
    assert p["undo_commands"] == [] and "a dry run names it" in " ".join(p["caveats"])


def test_only_kubernetes_names_go_into_a_command():
    # Values the plan can't vouch for are never put in a command someone may paste into a shell.
    assert plan("rollback", dry_run=passed("deployment/web; rm -rf /"))["undo_commands"] == [
        "kubectl rollout undo deployment/web -n shop --to-revision=7"
    ]
    assert plan("rollback", deployments=[], dry_run=passed("deployment/web; rm -rf /"))["undo_commands"] == []
    bad_ns = [{**DEPLOYMENTS[0], "namespace": "shop $(id)"}]
    assert plan("rollback", deployments=bad_ns, ns="shop $(id)")["undo_commands"] == []
    assert plan("rollback", deployments=[], dry_run=passed("deployment/web\n"))["undo_commands"] == []
    assert plan("rollback", deployments=[], ns="shop\n", dry_run=passed("deployment/web"))["undo_commands"] == []
    odd_revision = [{**DEPLOYMENTS[0], "revision": "7; reboot"}]
    assert plan("rollback", deployments=odd_revision)["undo_commands"] == ["kubectl rollout undo deployment/web -n shop"]


# --------------------------------------------------------------------------- the plan matches the agent


@pytest.fixture
def k8s(monkeypatch):
    fake = FakeCluster()
    monkeypatch.setattr(pa.subprocess, "run", fake)
    monkeypatch.setattr(pa.time, "sleep", lambda s: None)
    monkeypatch.setattr(pa, "_post_agent_report", lambda *a, **k: True)
    monkeypatch.setenv("VERIFY_SETTLE_SECONDS", "0")
    monkeypatch.setenv("ROLLOUT_VERIFY_TIMEOUT", "5")
    return fake


_ids = itertools.count(1)


@pytest.mark.parametrize("action", ["restart", "scale_memory", "rollback", "delete"])
def test_the_plan_says_the_agent_undoes_a_failed_rollout_exactly_when_it_does(k8s, action):
    pod = k8s.workload("web", ns="prod")
    k8s.fail.append(("rollout status", proc(1, "", "error: timed out waiting for the condition")))
    t = {"action_id": f"a-19b-{action}-{next(_ids)}", "action_type": action, "pod_name": pod, "namespace": "prod"}
    ack = pa.execute_and_verify_remediation(signed(t), "c1", token=AGENT_TOKEN)
    p = plan(action, ns="prod", pod=pod, deployments=[{**DEPLOYMENTS[0], "namespace": "prod"}])
    assert ack["status"] == "FAILED"
    assert ack["rolled_back"] is ("by itself" in p["on_failure"])


# --------------------------------------------------------------------------- on the Approvals page


def test_the_approvals_list_carries_the_plan_while_the_fix_waits():
    cluster = _register_cluster()
    act_id = _queue(cluster, action="rollback")
    listed = _listed(act_id)
    assert listed["rollback_plan"]["reversible"] == "yes"
    assert listed["rollback_plan"]["undo_commands"] == [f"kubectl rollout undo deployment/web -n {NS} --to-revision=7"]

    _set(act_id, status="REJECTED")
    assert _listed(act_id)["rollback_plan"] is None
