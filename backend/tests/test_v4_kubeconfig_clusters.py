"""Issue #75, item 26 part C: no fix is proposed where nothing can run it.

A cluster read with a kubeconfig gets incidents and alerts but no fixes, and its waiting fixes expire instead of
holding the workload forever. An approved fix on a demo cluster without an agent is simulated. The kubeconfig
collector flags the same waiting reasons as the agent: not ContainerCreating, which every rollout passes through.
"""

import ast
import asyncio
import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.api.telemetry_routes import broadcaster
from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB, utc_now_str
from app.k8s.collector import ISSUE_WAITING_REASONS, K8sClusterCollector
from app.main import app
from app.services.ai_gateway import _AI_CONFIG
from app.services.poller import ClusterPollerService
from app.services.remediation_policy import DEMO_SIMULATED
from app.services.stale_fixes import KUBECONFIG_REASON
from tests.db_cleanup import purge_clusters

client = TestClient(app)

POD = "api-6c8d7f9b4-xk2lp"
NS = "shop"


@pytest.fixture
def ai_on():
    saved = {k: _AI_CONFIG.get(k) for k in ("enabled", "auto_heal")}
    _AI_CONFIG["enabled"] = True
    _AI_CONFIG["auto_heal"] = True
    yield
    _AI_CONFIG.update(saved)


def _register() -> dict:
    reg = client.post("/api/v1/clusters", json={"name": f"partc-{uuid.uuid4().hex[:6]}", "is_mock": True})
    assert reg.status_code == 200, reg.text
    cid = reg.json()["cluster_id"]
    with SessionLocal() as db:
        org = db.query(ClusterDB).filter(ClusterDB.id == cid).first().org_id
    return {"id": cid, "org": org}


@pytest.fixture
def demo_cluster():
    cluster = _register()
    yield cluster
    with SessionLocal() as db:
        purge_clusters(db, cluster["id"])


@pytest.fixture
def kubeconfig_cluster():
    """A cluster read with a kubeconfig, whose last collection found a pod that can't start (a missing ConfigMap)."""
    cluster = _register()
    telemetry = {
        "nodes": [],
        "namespaces": [],
        "issues": [
            {
                "pod_name": POD,
                "namespace": NS,
                "status": "CreateContainerConfigError",
                "restart_count": 0,
                "message": 'configmap "api-settings" not found',
            }
        ],
    }
    with SessionLocal() as db:
        row = db.query(ClusterDB).filter(ClusterDB.id == cluster["id"]).first()
        row.is_mock = False
        row.connection_mode = "direct"
        row.kubeconfig_content = "not-read-by-the-poller"
        row.overall_status = "Warning"
        row.raw_telemetry_json = json.dumps(telemetry)
        db.commit()
    yield cluster
    with SessionLocal() as db:
        purge_clusters(db, cluster["id"])


def _action(cluster, status, action="restart") -> str:
    act_id = f"act-partc-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(
            RemediationActionDB(
                id=act_id,
                cluster_id=cluster["id"],
                org_id=cluster["org"],
                action_type=action,
                pod_name=POD,
                namespace=NS,
                status=status,
                queued_at=utc_now_str(),
            )
        )
        db.commit()
    return act_id


def _incident(cluster):
    with SessionLocal() as db:
        db.add(
            IncidentDB(
                cluster_id=cluster["id"],
                org_id=cluster["org"],
                cluster_name="partc",
                issue_type="CrashLoopBackOff",
                namespace=NS,
                pod_name=POD,
                severity="CRITICAL",
                message="boom",
                status="ACTIVE",
            )
        )
        db.commit()


def _status(act_id) -> tuple[str, str]:
    with SessionLocal() as db:
        act = db.query(RemediationActionDB).filter(RemediationActionDB.id == act_id).first()
        return act.status, act.verification_details or ""


def _poll() -> tuple[list, list]:
    """One poll. Returns the alerts it scheduled and the live events it published."""
    alerts, events = [], []
    poller = ClusterPollerService(poll_interval_seconds=30)
    with patch("app.services.poller.schedule_alerts", side_effect=alerts.extend), patch.object(
        broadcaster, "broadcast", new=AsyncMock(side_effect=events.append)
    ):
        asyncio.run(poller.poll_all_clusters())
    return alerts, events


# --- Kubeconfig clusters -----------------------------------------------------------------------------------------


def test_a_kubeconfig_cluster_gets_an_incident_and_an_alert_but_no_fix(kubeconfig_cluster, ai_on):
    alerts, _ = _poll()
    with SessionLocal() as db:
        incidents = db.query(IncidentDB).filter(IncidentDB.cluster_id == kubeconfig_cluster["id"]).all()
        fixes = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == kubeconfig_cluster["id"]).count()
    assert [(i.pod_name, i.issue_type, i.status) for i in incidents] == [(POD, "CreateContainerConfigError", "ACTIVE")]
    assert [a.event for a in alerts if a.cluster_id == kubeconfig_cluster["id"]] == ["incident"]
    # Before, the poller queued a restart here (keyword rules), which can't fix a missing ConfigMap and never ran.
    assert fixes == 0


def test_waiting_fixes_on_a_kubeconfig_cluster_expire_on_the_next_poll(kubeconfig_cluster):
    approval = _action(kubeconfig_cluster, "PENDING_APPROVAL")
    approved = _action(kubeconfig_cluster, "PENDING", action="rollback")
    done = _action(kubeconfig_cluster, "COMPLETED")

    _, events = _poll()

    assert _status(approval) == ("EXPIRED", KUBECONFIG_REASON)
    assert _status(approved) == ("EXPIRED", KUBECONFIG_REASON)
    assert _status(done)[0] == "COMPLETED"
    expired = {e["action_id"] for e in events if e.get("event") == "REMEDIATION_EXPIRED"}
    assert expired == {approval, approved}
    assert all(e["org_id"] == kubeconfig_cluster["org"] for e in events if e.get("event") == "REMEDIATION_EXPIRED")
    with SessionLocal() as db:
        recorded = db.query(IncidentEventDB).filter(
            IncidentEventDB.cluster_id == kubeconfig_cluster["id"], IncidentEventDB.event_type == "EXPIRED"
        ).count()
    assert recorded == 2


def test_an_expired_fix_no_longer_blocks_a_new_one_for_the_workload(kubeconfig_cluster):
    """The waiting fix was the workload's one open fix: once it expires, a fix asked for later isn't deduplicated
    into it (the human path then says to run the command, since nothing runs it here)."""
    stuck = _action(kubeconfig_cluster, "PENDING")
    _poll()
    with SessionLocal() as db:
        open_fixes = (
            db.query(RemediationActionDB)
            .filter(
                RemediationActionDB.cluster_id == kubeconfig_cluster["id"],
                RemediationActionDB.status.in_(["PENDING", "PENDING_APPROVAL", "DISPATCHED"]),
            )
            .count()
        )
    assert _status(stuck)[0] == "EXPIRED" and open_fixes == 0


def test_approving_a_fix_on_a_kubeconfig_cluster_is_refused(kubeconfig_cluster):
    act_id = _action(kubeconfig_cluster, "PENDING_APPROVAL")
    res = client.post(f"/api/v1/remediations/{act_id}/approve")
    assert res.status_code == 409
    assert res.json()["detail"] == KUBECONFIG_REASON
    assert _status(act_id)[0] == "EXPIRED"


# --- Demo clusters -----------------------------------------------------------------------------------------------


def test_an_approved_fix_on_a_demo_cluster_is_simulated(demo_cluster):
    _incident(demo_cluster)
    act_id = _action(demo_cluster, "PENDING_APPROVAL")
    res = client.post(f"/api/v1/remediations/{act_id}/approve")
    assert res.status_code == 200, res.text
    assert res.json()["next_status"] == "SIMULATED"
    assert _status(act_id) == ("SIMULATED", DEMO_SIMULATED)
    with SessionLocal() as db:
        inc = db.query(IncidentDB).filter(IncidentDB.cluster_id == demo_cluster["id"], IncidentDB.pod_name == POD).first()
    assert inc.status == "RESOLVED"


def test_a_demo_cluster_an_agent_pushes_to_keeps_the_fix_for_the_agent(demo_cluster):
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.id == demo_cluster["id"]).first().last_telemetry_pushed_at = utc_now_str()
        db.commit()
    _incident(demo_cluster)
    act_id = _action(demo_cluster, "PENDING_APPROVAL")
    res = client.post(f"/api/v1/remediations/{act_id}/approve")
    assert res.status_code == 200, res.text
    assert res.json()["next_status"] == "PENDING"
    assert _status(act_id)[0] == "PENDING"


def test_the_poller_proposes_no_fix_on_a_demo_cluster(demo_cluster, ai_on):
    telemetry = {"nodes": [], "namespaces": [], "issues": [{"pod_name": POD, "namespace": NS, "status": "CrashLoopBackOff"}]}
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.id == demo_cluster["id"]).first().raw_telemetry_json = json.dumps(telemetry)
        db.commit()
    _poll()
    with SessionLocal() as db:
        incidents = db.query(IncidentDB).filter(IncidentDB.cluster_id == demo_cluster["id"]).count()
        fixes = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == demo_cluster["id"]).count()
    assert incidents == 1
    assert fixes == 0


# --- What the kubeconfig collector counts as an issue -----------------------------------------------------------

KUBECONFIG = """
apiVersion: v1
clusters:
- cluster:
    server: https://10.0.0.1:6443
  name: prod
contexts:
- context:
    cluster: prod
    user: admin
  name: prod-ctx
current-context: prod-ctx
users:
- name: admin
  user:
    token: fake
"""


def _waiting_pod(name: str, reason: str, deleted=None) -> SimpleNamespace:
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, namespace=NS, deletion_timestamp=deleted),
        spec=SimpleNamespace(node_name="node-1", containers=[]),
        status=SimpleNamespace(
            container_statuses=[
                SimpleNamespace(
                    name="main",
                    restart_count=0,
                    state=SimpleNamespace(waiting=SimpleNamespace(reason=reason, message=f"{reason} message, token=hunter2"), terminated=None),
                )
            ]
        ),
    )


def test_a_pod_starting_up_is_not_an_issue_but_a_bad_image_name_is(tmp_path):
    kc_file = tmp_path / "config"
    kc_file.write_text(KUBECONFIG)
    pods = [
        _waiting_pod("api-6c8d7f9b4-start", "ContainerCreating"),
        _waiting_pod("api-6c8d7f9b4-badimg", "InvalidImageName"),
        _waiting_pod("api-6c8d7f9b4-config", "CreateContainerConfigError"),
        _waiting_pod("api-6c8d7f9b4-going", "CrashLoopBackOff", deleted="2026-12-28T00:52:10Z"),
    ]
    with patch("kubernetes.config.load_kube_config"), patch("kubernetes.client.CoreV1Api") as core_cls, patch(
        "kubernetes.client.AppsV1Api"
    ):
        core = MagicMock()
        core.list_node.return_value = SimpleNamespace(items=[])
        core.list_pod_for_all_namespaces.return_value = SimpleNamespace(items=pods)
        core.read_namespaced_pod_log.return_value = '{"password":"hunter2"}'
        core_cls.return_value = core
        overview = K8sClusterCollector(kubeconfig_path=str(kc_file), is_mock=False).get_cluster_overview("c-partc", "Part C")
    assert {(i.pod_name, i.status) for i in overview.issues} == {
        ("api-6c8d7f9b4-badimg", "InvalidImageName"),
        ("api-6c8d7f9b4-config", "CreateContainerConfigError"),
    }
    assert "hunter2" not in overview.model_dump_json()  # secrets are masked, as in what the agent sends
    assert {i.log_tail for i in overview.issues} == {'{"password":"***REDACTED***"}'}


def test_the_collector_flags_the_same_waiting_reasons_as_the_agent():
    """The agent's list is inline in push_agent.py: read it from the source so the two can't drift apart."""
    source = Path(__file__).resolve().parents[1] / "app" / "agent" / "push_agent.py"
    agent_lists = [
        {elt.value for elt in node.comparators[0].elts}
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
        if isinstance(node, ast.Compare)
        and isinstance(node.left, ast.Name)
        and node.left.id == "reason"
        and isinstance(node.ops[0], ast.In)
        and isinstance(node.comparators[0], ast.List)
        and any(isinstance(e, ast.Constant) and e.value == "CrashLoopBackOff" for e in node.comparators[0].elts)
    ]
    assert agent_lists == [set(ISSUE_WAITING_REASONS)]
    assert "ContainerCreating" not in ISSUE_WAITING_REASONS
