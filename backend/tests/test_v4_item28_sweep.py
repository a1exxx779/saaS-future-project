"""Issue #75, item 28: fixes from the review sweep of items 26 and 27.

- A fix records a Deployment revision only for a Deployment's pod, found by the owner the agent reports: a
  StatefulSet's or DaemonSet's pod (db-0) no longer borrows the revision of an unrelated Deployment (db), whose next
  rollout would have expired the fix.
- The onboarding heartbeat API's install command reads the token at a hidden prompt, never on the command line.
- A kubeconfig cluster's switch instructions name what the Agent and token tab offers (an admin replaces the token).
"""

import shlex
import uuid

import pytest
from fastapi.testclient import TestClient

from app.db.database import SessionLocal
from app.db.models import ClusterDB, RemediationActionDB
from app.main import app
from app.services import direct_collection as dc
from app.services import remediation_policy
from app.services.fix_planner import plan_fix
from app.services.scorecard_service import build_cluster_heartbeat_status
from app.services.stale_fixes import target_revision_for
from tests.db_cleanup import purge_clusters

client = TestClient(app)
NS = "shop"
DEPLOYMENTS = [
    {"name": "db", "namespace": NS, "revision": "3"},  # an unrelated Deployment named like the StatefulSet
    {"name": "payments", "namespace": NS, "revision": "8"},
]


# --------------------------------------------------------------------------- the revision a fix records


@pytest.mark.parametrize("kind", ["StatefulSet", "DaemonSet", "ReplicaSet", "Job", ""])
def test_a_pod_not_owned_by_a_deployment_records_no_revision(kind):
    # Not even the revision the agent attached by guessing the Deployment from the pod name.
    assert target_revision_for("restart", NS, "db-0", "3", DEPLOYMENTS, owner_kind=kind, owner_name="db") is None
    assert target_revision_for("rollback", NS, "db-0", None, DEPLOYMENTS, owner_kind=kind, owner_name="db") is None


def test_a_deployments_pod_is_looked_up_by_its_owner():
    # The owner's name, not one guessed from the pod name.
    assert target_revision_for("restart", NS, "pay-x1-abcde", None, DEPLOYMENTS, owner_kind="Deployment", owner_name="payments") == "8"
    assert target_revision_for("restart", NS, "payments-5d9f8b6c5d-abcde", "9", DEPLOYMENTS, owner_kind="Deployment", owner_name="payments") == "9"


def test_an_agent_that_reports_no_owner_keeps_the_name_guess():
    assert target_revision_for("restart", NS, "payments-5d9f8b6c5d-abcde", None, DEPLOYMENTS) == "8"
    assert target_revision_for("restart", NS, "payments-5d9f8b6c5d-abcde", None, DEPLOYMENTS, owner_kind=None) == "8"


@pytest.fixture
def cluster():
    reg = client.post("/api/v1/clusters", json={"name": f"sweep-{uuid.uuid4().hex[:6]}", "is_mock": True})
    assert reg.status_code == 200
    data = reg.json()
    yield {"id": data["cluster_id"], "token": data["agent_token"]}
    with SessionLocal() as db:
        purge_clusters(db, data["cluster_id"])


def test_a_pushed_statefulset_fix_records_no_deployment_revision(cluster, monkeypatch):
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda org_id: {"enabled": True, "auto_heal": True})
    issue = {
        "pod_name": "db-0", "namespace": NS, "status": "CrashLoopBackOff", "message": "boom", "restart_count": 6,
        "deployment_revision": "3",  # what the agent guessed from the pod name: the Deployment "db"
        "owner_kind": "StatefulSet", "owner_name": "db",
    }
    payload = {"cluster_id": cluster["id"], "cluster_name": "sweep", "problematic_pods_count": 1, "issues": [issue], "deployments": DEPLOYMENTS}
    res = client.post("/api/v1/telemetry/push", json=payload, headers={"X-Zelqora-Agent-Token": cluster["token"]})
    assert res.status_code == 200, res.text
    with SessionLocal() as db:
        acts = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster["id"]).all()
    assert acts, "the crash loop should have produced a fix"
    assert all(a.target_revision is None for a in acts)


# --------------------------------------------------------------------------- the onboarding API command


def test_the_onboarding_command_never_puts_the_token_on_the_command_line():
    cmd = build_cluster_heartbeat_status(ClusterDB(id="c-1", name="prod", is_mock=False))["install_command"]
    assert "--token" not in cmd and "<CLUSTER_TOKEN>" not in cmd
    assert "stty -echo; read -r CLUSTER_TOKEN; stty echo" in cmd and "export CLUSTER_TOKEN" in cmd
    assert 'case "$CLUSTER_TOKEN" in zq_live_*)' in cmd  # anything else doesn't start the agent
    args = shlex.split(cmd)
    assert args[args.index("--cluster") + 1] == "prod" and args[args.index("--cluster-id") + 1] == "c-1"


# --------------------------------------------------------------------------- the switch instructions


def test_the_switch_instructions_name_what_the_security_tab_offers():
    plan = plan_fix({"pod_name": "zelqora-agent", "namespace": "zelqora-system", "status": "AgentRequired", "restart_count": 0})
    for text in (plan["fix"], dc.AGENT_REQUIRED_MESSAGE):
        assert "Agent and token tab" in text and "admin replaces the agent token" in text and "install commands" in text
        assert "issue an agent token" not in text
