"""Audit v4 item 8, part B: fixes the agent's RBAC profile doesn't allow are refused before they are queued.

The Helm chart tells the agent its profile (RBAC_PROFILE, REMEDIATION_NAMESPACES); the agent reports it with its
telemetry; the policy engine refuses a fix a read-only agent, or a namespaced one outside its namespaces, couldn't
apply. Agents that report nothing (older ones, or agent.py run by hand) are not judged.
"""

import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.agent import push_agent as pa
from app.db.database import SessionLocal
from app.db.models import ClusterDB, ClusterTokenDB, RemediationActionDB
from app.main import app
from app.services.remediation_policy import (
    agent_permission_block_reason,
    evaluate_and_queue_remediation,
    reported_agent_permissions,
    upsert_cluster_policy,
)
from tests.action_keys import AGENT_TOKEN, signed
from tests.agent_fakes import FakeCluster, proc
from tests.db_cleanup import purge_clusters

client = TestClient(app)


def _cluster(db, permissions=None) -> str:
    cid = f"c-v4-perm-{uuid.uuid4().hex[:8]}"
    raw = json.dumps({"cluster_name": "perm", "permissions": permissions}) if permissions is not None else None
    db.add(ClusterDB(id=cid, name="V4 Agent Permissions", org_id="org-default", is_mock=False, raw_telemetry_json=raw))
    db.commit()
    upsert_cluster_policy(
        db, cluster_id=cid, org_id="org-default", mode="auto", allowed_actions=["*"],
        allowed_namespaces=["*", "kube-system"], max_actions_per_hour=50,
    )
    return cid


def _evaluate(db, cid, action="restart", namespace="payments", **extra):
    return evaluate_and_queue_remediation(
        db=db, cluster_id=cid, org_id="org-default", pod_name=f"api-{uuid.uuid4().hex[:6]}-x1y2z",
        namespace=namespace, action_type=action, respect_ai_toggle=False, initiated_by="human", **extra,
    )


def _drop(db, cid):
    purge_clusters(db, cid)


# --------------------------------------------------------------------------- the decision


def test_block_reason_by_profile():
    assert agent_permission_block_reason(None, ["prod"]) is None
    assert agent_permission_block_reason("readonly", ["prod"]) is None  # not a report: not judged
    assert agent_permission_block_reason({"profile": "remediation", "namespaces": []}, ["kube-system"]) is None
    readonly = agent_permission_block_reason({"profile": "readonly"}, ["prod"])
    assert "read-only" in readonly and "rbac.profile=remediation" in readonly
    scoped = {"profile": "remediation-namespaced", "namespaces": ["payments", "web"]}
    assert agent_permission_block_reason(scoped, ["payments"]) is None
    outside = agent_permission_block_reason(scoped, ["prod"])
    assert "payments, web" in outside and "'prod'" in outside and "rbac.remediationNamespaces" in outside
    # An action is checked against every namespace it changes
    assert "'kube-system'" in agent_permission_block_reason(scoped, ["payments", "kube-system"])
    assert agent_permission_block_reason({"profile": "remediation-namespaced"}, ["payments"])


def test_reported_permissions_are_read_from_the_last_telemetry():
    with SessionLocal() as db:
        cid = _cluster(db, {"profile": "readonly", "namespaces": []})
        bare = _cluster(db)
        try:
            assert reported_agent_permissions(db, cid) == {"profile": "readonly", "namespaces": []}
            assert reported_agent_permissions(db, bare) is None
            assert reported_agent_permissions(db, "no-such-cluster") is None
            db.query(ClusterDB).filter(ClusterDB.id == bare).update({"raw_telemetry_json": "{not json"})
            db.commit()
            assert reported_agent_permissions(db, bare) is None
        finally:
            _drop(db, cid)
            _drop(db, bare)


# --------------------------------------------------------------------------- the policy engine


def test_a_read_only_agent_gets_no_fixes_queued():
    with SessionLocal() as db:
        cid = _cluster(db, {"profile": "readonly", "namespaces": []})
        try:
            res = _evaluate(db, cid)
            assert res["status"] == "BLOCKED_BY_POLICY" and res["blocked_by"] == "agent_permissions"
            assert "read-only" in res["reason"]
            assert db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).count() == 0
        finally:
            _drop(db, cid)


def test_a_namespaced_agent_gets_fixes_only_in_its_namespaces():
    with SessionLocal() as db:
        cid = _cluster(db, {"profile": "remediation-namespaced", "namespaces": ["payments"]})
        try:
            assert _evaluate(db, cid, namespace="payments")["status"] == "PENDING"
            blocked = _evaluate(db, cid, namespace="web")
            assert blocked["status"] == "BLOCKED_BY_POLICY" and "'web'" in blocked["reason"]
            # coredns_reload changes kube-system whatever pod triggered it
            dns = _evaluate(db, cid, action="coredns_reload", namespace="payments")
            assert dns["status"] == "BLOCKED_BY_POLICY" and "'kube-system'" in dns["reason"]
        finally:
            _drop(db, cid)


def test_agents_that_report_nothing_or_full_remediation_are_unchanged():
    with SessionLocal() as db:
        old = _cluster(db)
        full = _cluster(db, {"profile": "remediation", "namespaces": []})
        try:
            assert _evaluate(db, old, namespace="web")["status"] == "PENDING"
            assert _evaluate(db, full, namespace="web")["status"] == "PENDING"
        finally:
            _drop(db, old)
            _drop(db, full)


def test_permissions_in_the_telemetry_being_processed_win_over_the_stored_ones():
    with SessionLocal() as db:
        cid = _cluster(db, {"profile": "remediation", "namespaces": []})
        try:
            res = _evaluate(db, cid, agent_permissions={"profile": "readonly", "namespaces": []})
            assert res["status"] == "BLOCKED_BY_POLICY"
        finally:
            _drop(db, cid)


def test_manual_self_heal_on_a_read_only_agent_explains_why():
    with SessionLocal() as db:
        cid = _cluster(db, {"profile": "readonly", "namespaces": []})
        db.query(ClusterDB).filter(ClusterDB.id == cid).update({"connection_mode": "agent-push"})
        db.commit()
    try:
        from app.services.remediation_service import trigger_self_healing_service

        with SessionLocal() as db:
            user = type("U", (), {"id": "u1", "org_id": "org-default", "role": "admin", "email": "a@example.com"})()
            res = trigger_self_healing_service(
                db, cluster_id=cid, user=user, pod_name="api-7d9f8b6c5-x1y2z", namespace="payments",
                action="restart", broadcast_fn=lambda event: None,
            )
        assert res["status"] == "BLOCKED_BY_POLICY" and "read-only" in res["message"]
    finally:
        with SessionLocal() as db:
            _drop(db, cid)


# --------------------------------------------------------------------------- telemetry


def test_telemetry_accepts_and_stores_the_agents_permissions():
    with SessionLocal() as db:
        cid = _cluster(db)
        raw = f"zq_tok_{uuid.uuid4().hex}"
        db.add(ClusterTokenDB(cluster_id=cid, token_hash=hashlib.sha256(raw.encode()).hexdigest(), token_prefix=raw[:8], is_revoked=False))
        db.commit()
    body = {"cluster_id": cid, "cluster_name": "perm", "agent_version": "1.4.0", "total_nodes": 1, "ready_nodes": 1,
            "permissions": {"profile": "remediation-namespaced", "namespaces": ["payments"]}}
    headers = {"X-Zelqora-Agent-Token": raw}
    try:
        assert client.post("/api/v1/telemetry/push", headers=headers, json=body).status_code == 200
        with SessionLocal() as db:
            assert reported_agent_permissions(db, cid) == {"profile": "remediation-namespaced", "namespaces": ["payments"]}
        bad = dict(body, permissions={"profile": "cluster-admin", "namespaces": []})
        assert client.post("/api/v1/telemetry/push", headers=headers, json=bad).status_code == 422
    finally:
        with SessionLocal() as db:
            _drop(db, cid)


# --------------------------------------------------------------------------- the agent


@pytest.mark.parametrize(
    "env, expected",
    [
        ({}, None),
        ({"RBAC_PROFILE": "cluster-admin"}, None),
        ({"RBAC_PROFILE": "readonly", "REMEDIATION_NAMESPACES": "ignored"}, {"profile": "readonly", "namespaces": []}),
        ({"RBAC_PROFILE": "remediation"}, {"profile": "remediation", "namespaces": []}),
        (
            {"RBAC_PROFILE": "remediation-namespaced", "REMEDIATION_NAMESPACES": "payments, web,,"},
            {"profile": "remediation-namespaced", "namespaces": ["payments", "web"]},
        ),
    ],
)
def test_agent_reports_the_profile_its_chart_set(monkeypatch, env, expected):
    monkeypatch.delenv("RBAC_PROFILE", raising=False)
    monkeypatch.delenv("REMEDIATION_NAMESPACES", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert pa.agent_permissions() == expected


@pytest.mark.parametrize(
    "profile, hint",
    [
        ("readonly", "--set rbac.profile=remediation"),
        ("remediation-namespaced", "add prod to rbac.remediationNamespaces"),
        ("", "remediation profile"),
    ],
)
def test_a_forbidden_fix_says_how_to_allow_it(monkeypatch, profile, hint):
    fake = FakeCluster()
    monkeypatch.setattr(pa.subprocess, "run", fake)
    monkeypatch.setattr(pa.time, "sleep", lambda s: None)
    monkeypatch.setenv("RBAC_PROFILE", profile)
    pod = fake.workload("checkout")
    fake.fail.append(("rollout restart", proc(1, "", 'Error from server (Forbidden): deployments.apps "checkout" is forbidden')))
    ack = pa.execute_and_verify_remediation(
        signed({"action_id": "a1", "action_type": "restart", "pod_name": pod, "namespace": "prod"}), "c1", token=AGENT_TOKEN
    )
    assert ack["status"] == "FAILED" and ack["verified"] is False
    assert "isn't allowed to make it in namespace prod" in ack["verification_details"]
    assert hint in ack["verification_details"]
    assert "forbidden" in ack["stderr"]


def test_a_non_permission_failure_gets_no_permission_note(monkeypatch):
    fake = FakeCluster()
    monkeypatch.setattr(pa.subprocess, "run", fake)
    pod = fake.workload("checkout")
    fake.fail.append(("rollout undo", proc(1, "", "error: no rollout history found")))
    ack = pa.execute_and_verify_remediation(
        signed({"action_id": "a2", "action_type": "rollback", "pod_name": pod, "namespace": "prod"}), "c1", token=AGENT_TOKEN
    )
    assert ack["status"] == "FAILED" and "allowed" not in (ack["verification_details"] or "")


def test_token_on_the_command_line_is_warned_about(monkeypatch, caplog):
    monkeypatch.setattr(pa.sys, "argv", ["agent.py", "--url", "https://zelqora.example.com", "--token=zq_tok_x"])
    monkeypatch.setattr(pa, "collect_cluster_telemetry", lambda name: (_ for _ in ()).throw(KeyboardInterrupt()))
    with caplog.at_level("WARNING"):
        pa.main()  # stops at the first collection, as on Ctrl-C
    assert "CLUSTER_TOKEN environment variable" in caplog.text


def test_token_from_the_environment_is_not_warned_about(monkeypatch, caplog):
    monkeypatch.setattr(pa.sys, "argv", ["agent.py", "--url", "https://zelqora.example.com"])
    monkeypatch.setenv("CLUSTER_TOKEN", "zq_tok_x")
    monkeypatch.setattr(pa, "collect_cluster_telemetry", lambda name: (_ for _ in ()).throw(KeyboardInterrupt()))
    with caplog.at_level("WARNING"):
        pa.main()  # stops at the first collection, as on Ctrl-C
    assert "CLUSTER_TOKEN environment variable" not in caplog.text
