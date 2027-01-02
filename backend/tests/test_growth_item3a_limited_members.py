"""Growth item 3, part A: an admin limits a viewer or operator to chosen clusters, and the server shows them nothing else.

The organization here has two clusters with the same kinds of things in them. Everything of the one that the member may not see
has HIDDEN in its name, so that a single search of an answer finds a leak. REVIEWED lists every route that somebody who isn't
an admin can call, and says what it is checked for: a route added without an entry fails `test_every_route_is_reviewed`.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.orm import aliased

from app.api import telemetry_routes
from app.core.cache import response_cache
from app.core.cluster_access import allowed_clusters, cluster_column, event_for, limit_session
from app.core.crypto import encrypt_secret
from app.core.rbac import get_scoped_cluster, scoped_query
from app.core.security import create_access_token
from app.db.database import Base, SessionLocal
from app.db.models import (
    AlertDestinationDB,
    AuditLogDB,
    ClusterDB,
    ClusterTokenDB,
    GitRepositoryDB,
    IncidentDB,
    IncidentEventDB,
    IncidentMemoryDB,
    OrgInviteDB,
    RemediationActionDB,
    RemediationPolicyDB,
    RunbookDB,
    TelemetrySnapshotDB,
    UserDB,
)
from app.services import gitops_service
from tests.db_cleanup import ensure_orgs
from tests.test_qa_api_surface import PUBLIC_ROUTES, ROUTES, _call, _clear_auth_overrides, _fill, _min_role

SEEN, HIDDEN = "qseen", "qhidden"
API = "/api/v1"

# What a route is checked for.
ACCOUNT = "the caller's own account or session"
ADMINS = "for admins only, who are never limited"
WHOLE = "concerns the organization's clusters as a whole: refused"
PLAIN = "holds nothing about a cluster"
STREAM = "live updates, tested on their own"


def LIST(shows=True, **params):
    """Answers with what the member may see. `shows`: somebody without a limit gets the other cluster's too, which proves that
    there is something to leave out."""
    return SimpleNamespace(kind="list", shows=shows, params=params)


def BY_ID(body=None, **params):
    """The id in the address is another cluster's or belongs to one: answered as an id that doesn't exist."""
    return SimpleNamespace(kind="id", body=body, params=params)


def IN_BODY(body):
    """The same with the cluster or incident named in the request."""
    return SimpleNamespace(kind="body", body=body)


REVIEWED = {
    "GET /alerts/capabilities": PLAIN,
    "GET /alerts/destinations": LIST(),
    "POST /alerts/destinations/{destination_id}/test": BY_ID(),
    "GET /auth/me": ACCOUNT,
    "POST /auth/mfa/disable": ACCOUNT,
    "POST /auth/mfa/recovery-codes": ACCOUNT,
    "GET /auth/mfa/status": ACCOUNT,
    "POST /auth/password/change": ACCOUNT,
    "POST /auth/stream-token": ACCOUNT,
    "GET /clusters": LIST(),
    "POST /clusters": WHOLE,
    "GET /clusters/connection-options": PLAIN,
    "GET /clusters/discover": WHOLE,
    "POST /clusters/validate": WHOLE,
    "DELETE /clusters/{cluster_id}": BY_ID(),
    "GET /clusters/{cluster_id}": BY_ID(),
    "POST /clusters/{cluster_id}/ai-scan": BY_ID(),
    "GET /clusters/{cluster_id}/changes": BY_ID(),
    "POST /clusters/{cluster_id}/changes": BY_ID(dict(pod_name="p", namespace="n", change_type="IMAGE", previous_value="a", new_value="b")),
    "GET /clusters/{cluster_id}/events": BY_ID(),
    "POST /clusters/{cluster_id}/heal": BY_ID(pod_name="api-1", action="restart"),
    "GET /clusters/{cluster_id}/heartbeat-status": BY_ID(),
    "GET /clusters/{cluster_id}/mttr": BY_ID(),
    "GET /clusters/{cluster_id}/observability-context": BY_ID(),
    "GET /clusters/{cluster_id}/policy": BY_ID(),
    "GET /clusters/{cluster_id}/remediation-status": BY_ID(),
    "POST /clusters/{cluster_id}/self-heal": BY_ID(pod_name="api-1", action="restart", dry_run="true"),
    "GET /clusters/{cluster_id}/trends": BY_ID(),
    "POST /copilot/chat": IN_BODY(lambda ids: {"messages": [{"role": "user", "content": "why?"}], "incident_id": ids["incident_id"]}),
    "GET /copilot/learning-stats": LIST(),
    "GET /cost-radar": LIST(),
    "POST /cost-radar/lower-request": IN_BODY(
        lambda ids: dict(cluster_id=ids["cluster_id"], namespace="n", kind="Deployment", name="x", container="c")
    ),
    "POST /cost-radar/pricing/refresh": PLAIN,
    "GET /fleet/failing-pods": LIST(),
    "GET /fleet/namespaces": LIST(),
    "GET /fleet/nodes": LIST(),
    "GET /gitops/controllers/live": LIST(),
    "GET /gitops/drift": LIST(repository_id="repository_id"),
    "GET /gitops/repositories": LIST(),
    "GET /incidents": LIST(fixes="true"),
    "GET /incidents/summary": LIST(),
    "GET /incidents/{incident_id}": BY_ID(),
    "PATCH /incidents/{incident_id}/assign": BY_ID({"assigned_to": "me"}),
    "GET /incidents/{incident_id}/postmortem": BY_ID(),
    "GET /integrations/gitops/controllers": LIST(),
    "POST /k8s/events-webhook": IN_BODY(
        lambda ids: dict(cluster_id=ids["cluster_id"], cluster_name="x", event_reason="Failed", namespace="n", pod_name="p", message="m")
    ),
    "GET /org/invites": ADMINS,
    "POST /org/invites": ADMINS,
    "DELETE /org/invites/{invite_id}": ADMINS,
    "GET /org/members": ADMINS,
    "DELETE /org/members/{member_id}": ADMINS,
    "PATCH /org/members/{member_id}": ADMINS,
    "POST /org/members/{member_id}/mfa/reset": ADMINS,
    "GET /org/plan": PLAIN,
    "GET /org/scim": ADMINS,
    "POST /org/scim/tokens": ADMINS,
    "DELETE /org/scim/tokens/{scim_token_id}": ADMINS,
    "GET /org/security": ADMINS,
    "PUT /org/security": ADMINS,
    "GET /org/sso/oidc": ADMINS,
    "PUT /org/sso/oidc": ADMINS,
    "POST /org/sso/oidc/verify": ADMINS,
    "GET /org/sso/saml": ADMINS,
    "PUT /org/sso/saml": ADMINS,
    "GET /org/sso/saml/metadata": ADMINS,
    "GET /remediations/approvals": LIST(),
    "POST /remediations/{action_id}/approve": BY_ID(),
    "POST /remediations/{action_id}/dry-run": BY_ID(),
    "GET /remediations/{action_id}/pull-request": BY_ID(),
    "POST /remediations/{action_id}/pull-request": BY_ID({"digest": "x"}),
    "POST /remediations/{action_id}/reject": BY_ID(),
    "GET /reports/fleet-summary": LIST(),
    "GET /runbooks": PLAIN,
    "GET /runbooks/{runbook_id}": PLAIN,
    "POST /runbooks/{runbook_id}/run": IN_BODY(lambda ids: dict(cluster_id=ids["cluster_id"], pod_name="api-1", namespace="shop")),
    "GET /scorecard/{cluster_id}": BY_ID(),
    "GET /security-audit": LIST(),
    "GET /stream/events": STREAM,
}


def _of(kind):
    return [key for key, check in REVIEWED.items() if getattr(check, "kind", check) == kind]


@pytest.fixture(autouse=True)
def _real_auth(default_auth_override):
    _clear_auth_overrides()
    yield


def _member(org_id, role="viewer", clusters=None):
    with SessionLocal() as db:
        user = UserDB(
            id=f"user-3a-{uuid.uuid4().hex[:8]}", email=f"m-{uuid.uuid4().hex[:8]}@acme.test", hashed_password="x", org_id=org_id,
            role=role, cluster_ids_json=None if clusters is None else json.dumps(clusters),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        db.expunge(user)
    return SimpleNamespace(
        user=user, id=user.id, token=create_access_token({"sub": user.id, "email": user.email, "org_id": org_id, "role": role})
    )


def _telemetry(word):
    return {
        "agent_version": "1.29.0",
        "nodes": [{"name": f"{word}-node", "status": "Ready", "role": "worker", "kubelet_version": "v1.31.2", "cpu_capacity": "4", "memory_capacity": "8Gi"}],
        "namespaces": [{"namespace": f"{word}-ns", "pod_count": 1}, {"namespace": "argocd", "pod_count": 1}],
        "issues": [{"pod_name": f"{word}-api-7c9d8f6b5-bbbbb", "namespace": f"{word}-ns", "status": "CrashLoopBackOff", "restart_count": 4,
                    "last_reason": "Error", "owner_kind": "Deployment", "owner_name": f"{word}-api"}],
        "deployments": [{"namespace": f"{word}-ns", "name": f"{word}-api", "replicas": 1, "ready_replicas": 1, "revision": "2", "image": "api:1"}],
        "workloads": [{"namespace": f"{word}-ns", "pod_name": f"{word}-api-7c9d8f6b5-bbbbb", "image": "api:1"}],
    }


def _fill_cluster(db, org_id, word):
    """One cluster with a row in every table that has clusters, and what to find them by."""
    now = datetime.now(timezone.utc)
    cid = f"cluster-{word}-{uuid.uuid4().hex[:8]}"
    db.add(ClusterDB(
        id=cid, name=f"{word} cluster", org_id=org_id, provider="EKS", connection_mode="agent-push", kubeconfig_content="agent-push",
        is_mock=False, overall_status="Warning", total_nodes=1, ready_nodes=1, total_pods=1, problematic_pods_count=1,
        last_telemetry_pushed_at=now, raw_telemetry_json=json.dumps(_telemetry(word)),
    ))
    db.flush()
    pod = dict(namespace=f"{word}-ns", pod_name=f"{word}-api-7c9d8f6b5-bbbbb")
    incident = IncidentDB(cluster_id=cid, org_id=org_id, cluster_name=f"{word} cluster", issue_type="CrashLoopBackOff", severity="CRITICAL",
                          message=f"{word} broke", status="ACTIVE", created_at=now - timedelta(hours=1), **pod)
    action = RemediationActionDB(id=f"act-{word}-{uuid.uuid4().hex[:8]}", cluster_id=cid, org_id=org_id, action_type="restart", status="PENDING_APPROVAL",
                                 queued_at=now.isoformat(), **pod)
    repository = GitRepositoryDB(org_id=org_id, url=f"https://git.example.com/acme/{word}", all_clusters=False, cluster_ids_json=json.dumps([cid]))
    destination = AlertDestinationDB(org_id=org_id, name=f"{word} on call", channel="webhook", target_enc=encrypt_secret("https://alerts.example.com/h"),
                                     all_clusters=False, cluster_ids_json=json.dumps([cid]))
    db.add_all([incident, action, repository, destination])
    db.flush()
    db.add_all([
        IncidentEventDB(cluster_id=cid, org_id=org_id, incident_id=incident.id, event_type="ASSIGNED", details=f"assigned_to={word}-owner (by x)",
                        ts=now.isoformat(), **pod),
        RemediationPolicyDB(cluster_id=cid, org_id=org_id, mode="approval"),
        ClusterTokenDB(cluster_id=cid, token_hash=uuid.uuid4().hex, token_prefix="zq_live_x..."),
        TelemetrySnapshotDB(cluster_id=cid, org_id=org_id, ts=now),
        IncidentMemoryDB(org_id=org_id, cluster_id=cid, error_signature=f"{word}-sig", root_cause=f"{word} cause", suggested_action="restart", kubectl_fix_cmd="x"),
    ])
    db.commit()
    return {"cluster_id": cid, "incident_id": incident.id, "action_id": action.id, "destination_id": destination.id, "repository_id": repository.id}


@pytest.fixture
def org(monkeypatch):
    """Two clusters, a repository and an alert destination for both, and for each one of its own."""
    response_cache.clear()
    org_id = f"org-3a-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        ensure_orgs(db, org_id)
        seen, hidden = _fill_cluster(db, org_id, SEEN), _fill_cluster(db, org_id, HIDDEN)
        both = json.dumps([seen["cluster_id"], hidden["cluster_id"]])
        shared = GitRepositoryDB(org_id=org_id, url="https://git.example.com/acme/shared", all_clusters=False, cluster_ids_json=both)
        runbook = RunbookDB(org_id=org_id, name="Restart it", steps_json='[{"type": "restart"}]')
        db.add_all([
            shared, runbook,
            AlertDestinationDB(org_id=org_id, name="Both", channel="webhook", target_enc=encrypt_secret("https://alerts.example.com/b"),
                               all_clusters=False, cluster_ids_json=both),
        ])
        db.commit()
        for ids in (seen, hidden):
            ids["runbook_id"] = runbook.id
        shared_id = shared.id
    workloads = {(f"{w}-ns", f"{w}-api"): {"kind": "Deployment", "replicas": 3, "containers": [("api", "api:2")]} for w in (SEEN, HIDDEN)}
    monkeypatch.setattr(gitops_service, "read_manifests", lambda *a, **k: SimpleNamespace(
        workloads=workloads, source="git", problem=None, unread=[], running_in=lambda running: workloads))

    async def argocd(*_a, **_k):
        return {"connected": True, "total": 1, "applications": [{"name": f"{HIDDEN}-app"}]}

    monkeypatch.setattr(gitops_service, "fetch_live_argocd_applications", argocd)
    monkeypatch.setattr(gitops_service, "get_org_gitops_controllers_raw", lambda *_a: {
        "argocd_enabled": True, "argocd_url": "https://argocd.example.com", "argocd_token": "", "flux_enabled": False, "flux_url": "", "flux_token": "", "flux_namespace": ""})
    chosen = [seen["cluster_id"]]
    yield SimpleNamespace(
        id=org_id, seen=seen, hidden=hidden, shared_repository=shared_id, admin=_member(org_id, "admin"), everything=_member(org_id, "operator"),
        operator=_member(org_id, "operator", chosen), viewer=_member(org_id, "viewer", chosen),
    )
    response_cache.clear()


def _ask(key, who, ids=None, body=None, params=None):
    method, path = key.split(" ")
    return _call(method, _fill(API + path, ids or {}), who.token, json=body if method != "GET" else None, params=params or {})


def _rows(org_id):
    """Everything stored about the organization, apart from the audit log."""
    with SessionLocal() as db:
        return {
            m.class_.__tablename__: sorted(
                json.dumps({c.name: str(getattr(row, c.name)) for c in m.class_.__table__.columns}, sort_keys=True)
                for row in db.query(m.class_).filter(m.class_.org_id == org_id)
            )
            for m in Base.registry.mappers if hasattr(m.class_, "org_id") and m.class_ is not AuditLogDB
        }


# ------------------------------------------------------------------------------------------------------- every route


def test_every_route_is_reviewed():
    """A new route that a viewer or operator can call needs an entry in REVIEWED that says what a limited member gets."""
    theirs = {
        f"{m} {r.path.removeprefix(API)}" for m, r in ROUTES
        if (m, r.path) not in PUBLIC_ROUTES and not r.path.startswith((f"{API}/scim/", "/api/public/")) and _min_role(r) != "admin"
    }
    assert sorted(theirs - set(REVIEWED)) == [], "say in REVIEWED what somebody limited to chosen clusters gets from it"
    assert sorted(set(REVIEWED) - theirs) == [], "these routes no longer exist, or are for admins only now"


@pytest.mark.parametrize("key", _of("list"))
def test_a_list_holds_only_the_members_clusters(org, key):
    def params(asked_for):
        return {k: org.shared_repository if v == "repository_id" else v for k, v in asked_for.items()}

    check = REVIEWED[key]
    whole = _ask(key, org.everything, params=params(check.params))
    assert whole.status_code == 200 and (HIDDEN in whole.text) == check.shows, whole.text[:300]
    for who, first in ((org.viewer, False), (org.operator, True)):
        if first:  # nothing is cached yet: what the operator gets must not become everybody's answer
            response_cache.clear()
        for _ in range(2):  # the second time from whatever is cached
            limited = _ask(key, who, params=params(check.params))
            assert limited.status_code == 200, limited.text[:300]
            assert HIDDEN not in limited.text, limited.text[max(0, limited.text.find(HIDDEN) - 200):][:400]
    assert SEEN in limited.text, "their own cluster is there"
    again = _ask(key, org.everything, params=params(check.params))
    assert HIDDEN in again.text, "what the limited member asked for isn't cached for the others"


@pytest.mark.parametrize("key", _of("id"))
def test_an_id_of_another_cluster_is_answered_like_one_that_does_not_exist(org, key):
    check = REVIEWED[key]
    before = _rows(org.id)
    real = _ask(key, org.operator, org.hidden, check.body, check.params)
    absent = _ask(key, org.operator, {}, check.body, check.params)
    assert real.status_code == absent.status_code == 404, (real.text[:200], absent.text[:200])
    asked = next(name for name in org.hidden if "{" + name + "}" in key)
    assert real.text.replace(org.hidden[asked], "ID") == absent.text.replace("qa-missing", "ID"), "nothing tells that it exists"
    assert _rows(org.id) == before, "and nothing was changed"
    own = _ask(key, org.operator, org.seen, check.body, check.params)
    assert own.status_code != 404 and own.status_code < 500, own.text[:300]


@pytest.mark.parametrize("key", _of("body"))
def test_a_request_that_names_another_cluster_is_refused(org, key, monkeypatch):
    async def answer(messages, fleet_context, **_):
        return {"role": "assistant", "content": json.dumps([messages, fleet_context], default=str), "provider": "x"}

    monkeypatch.setattr("app.services.ai_gateway.call_copilot_chat", answer)
    check, before = REVIEWED[key], _rows(org.id)
    nothing = {**dict.fromkeys(org.hidden, "qa-missing"), "runbook_id": org.hidden["runbook_id"]}
    real = _ask(key, org.operator, org.hidden, check.body(org.hidden))
    absent = _ask(key, org.operator, nothing, check.body(nothing))
    assert real.status_code == absent.status_code == 404, (real.text[:200], absent.text[:200])
    real_text = real.text.replace(org.hidden["cluster_id"], "qa-missing").replace(org.hidden["incident_id"], "qa-missing")
    assert real_text == absent.text and _rows(org.id) == before
    own = _ask(key, org.operator, org.seen, check.body(org.seen))
    assert own.status_code not in (404, 422) and own.status_code < 500 and HIDDEN not in own.text, own.text[:300]


@pytest.mark.parametrize("key", _of(ADMINS) + _of(WHOLE))
def test_what_concerns_the_whole_organization_is_refused(org, key):
    bodies = {"PUT /org/security": {"require_mfa": True}, "POST /clusters": {"name": "new", "is_mock": True}, "POST /clusters/validate": {"name": "new", "is_mock": True}}
    before = _rows(org.id)
    res = _ask(key, org.operator, {**org.seen, "member_id": org.viewer.id}, bodies.get(key, {}))
    assert res.status_code == 403, res.text[:300]
    assert _rows(org.id) == before
    if key == "POST /clusters":
        assert "limited you to chosen clusters" in res.json()["detail"]


@pytest.mark.parametrize("key", _of(PLAIN))
def test_what_holds_nothing_about_clusters_says_nothing_about_the_other_one(org, key):
    res = _ask(key, org.operator, org.seen, {})
    assert res.status_code == 200 and HIDDEN not in res.text, res.text[:300]


def test_the_plan_does_not_tell_how_many_clusters_there_are(org):
    usage = _ask("GET /org/plan", org.viewer).json()["usage"]
    assert usage["clusters"] is None and usage["nodes"] is None and usage["users"] == 4
    usage = _ask("GET /org/plan", org.everything).json()["usage"]
    assert usage["clusters"] == 2 and usage["nodes"] == 2


def test_the_chat_is_told_only_about_their_clusters(org, monkeypatch):
    told = []

    async def answer(fleet_context, **_):
        told.append(json.dumps(fleet_context, default=str))
        return {"role": "assistant", "content": "x", "provider": "x"}

    monkeypatch.setattr("app.services.ai_gateway.call_copilot_chat", answer)
    for who in (org.viewer, org.everything):
        assert _ask("POST /copilot/chat", who, body={"messages": [{"role": "user", "content": "what fails?"}]}).status_code == 200
    assert SEEN in told[0] and HIDDEN not in told[0]
    assert SEEN in told[1] and HIDDEN in told[1]


@pytest.mark.parametrize("path, body", [
    ("/integrations/alertmanager/webhook", lambda cid: {"cluster_id": cid, "alerts": [{"status": "firing", "labels": {"alertname": "X", "pod": "p"}}]}),
    ("/integrations/pagerduty/webhook", lambda cid: {"cluster_id": cid, "event_action": "trigger", "payload": {"summary": "x", "severity": "critical"}}),
    ("/integrations/opsgenie/webhook", lambda cid: {"cluster_id": cid, "action": "Create", "alert": {"message": "x"}}),
])
def test_alerts_sent_in_with_a_members_session_reach_only_their_clusters(org, path, body):
    before = _rows(org.id)
    res = _call("POST", API + path, org.operator.token, json=body(org.hidden["cluster_id"]))
    assert res.status_code == 404 and _rows(org.id) == before, res.text
    assert _call("POST", API + path, org.operator.token, json=body(org.seen["cluster_id"])).status_code == 200


def test_a_fix_of_another_cluster_cannot_be_decided_through_slacks_address(org):
    body = {"action_id": org.hidden["action_id"], "decision": "approve", "slack_user": "x"}
    assert _call("POST", f"{API}/integrations/slack/actions", org.operator.token, json=body).status_code == 404
    body["action_id"] = org.seen["action_id"]
    assert _call("POST", f"{API}/integrations/slack/actions", org.operator.token, json=body).status_code == 200


def test_logs_and_metrics_are_not_shown_because_they_could_be_another_clusters(org, monkeypatch):
    """One Prometheus and one Loki for the whole organization, asked by namespace and pod name only."""
    asked = []

    async def context(**kwargs):
        asked.append(kwargs)
        return {"enabled": True}

    monkeypatch.setattr("app.services.observability_context_service.fetch_pod_observability_context", context)
    key = "GET /clusters/{cluster_id}/observability-context"
    params = {"pod_name": "db-0", "namespace": "shop"}
    refused = _ask(key, org.operator, org.seen, params=params)
    assert refused.status_code == 403 and "could come from another cluster" in refused.json()["detail"] and asked == []
    assert _ask(key, org.everything, org.seen, params=params).status_code == 200 and len(asked) == 1


@pytest.mark.parametrize("who, reads", [("operator", 0), ("everything", 1)])
def test_a_scan_by_a_limited_member_does_not_read_them_either(org, monkeypatch, who, reads):
    asked = []

    async def context(**kwargs):
        asked.append(kwargs)

    monkeypatch.setattr("app.services.remediation_service.is_observability_context_enabled", lambda **_: True)
    monkeypatch.setattr("app.services.remediation_service.fetch_pod_observability_context", context)
    assert _ask("POST /clusters/{cluster_id}/ai-scan", getattr(org, who), org.seen).status_code == 200
    assert len(asked) == reads


def test_a_report_says_that_it_does_not_cover_the_whole_organization(org):
    for who, whole in ((org.viewer, False), (org.everything, True)):
        assert _ask("GET /reports/fleet-summary", who).json()["covers_all_clusters"] is whole
        text = _ask("GET /reports/fleet-summary", who, params={"format": "markdown"}).text
        assert ("not the whole organization" in text) is not whole and (HIDDEN in text) is whole


def test_repositories_and_destinations_do_not_name_the_other_cluster(org):
    (own, shared) = _ask("GET /gitops/repositories", org.viewer).json()["repositories"]
    assert SEEN in own["repo_url"] and shared["cluster_ids"] == [org.seen["cluster_id"]] and shared["all_clusters"] is False
    (own, both) = _ask("GET /alerts/destinations", org.viewer).json()["destinations"]
    assert own["name"] == f"{SEEN} on call" and both["cluster_ids"] == [org.seen["cluster_id"]]
    hidden = _ask("GET /gitops/drift", org.viewer, params={"repository_id": org.hidden["repository_id"]})
    absent = _ask("GET /gitops/drift", org.viewer, params={"repository_id": "x"})
    assert (hidden.status_code, hidden.json()) == (absent.status_code, absent.json()) == (404, {"detail": "This repository isn't connected any more."})
    live = _ask("GET /gitops/controllers/live", org.viewer).json()["argocd_live"]
    assert live["connected"] is False and live["applications"] == [] and "covers every cluster" in live["error"]


# ---------------------------------------------------------------------------------------------- whatever a query is like


def _queries(db):
    other = aliased(ClusterDB)
    yield "every row", [c.id for c in db.query(ClusterDB)]
    yield "one by id", [c.id for c in [db.get(ClusterDB, db.info["hidden"])] if c]
    yield "a column", [c for (c,) in db.query(ClusterDB.id)]
    yield "an alias", [c for (c,) in db.query(other.id)]
    yield "a select", list(db.scalars(select(ClusterDB.id)))
    yield "through a join", [c for (c,) in db.query(IncidentDB.cluster_id).join(ClusterDB, ClusterDB.id == IncidentDB.cluster_id)]
    yield "in a subquery", list(db.scalars(select(OrgInviteDB.id).where(OrgInviteDB.id.in_(select(ClusterDB.id)))))


def test_scoped_query_limits_also_in_a_session_that_does_not(org):
    """The first layer alone, as in code that opens a database session of its own."""
    with SessionLocal() as db:
        for model in (ClusterDB, IncidentDB, RemediationActionDB, TelemetrySnapshotDB):
            column = cluster_column(model)
            for who, sees in ((org.viewer, {org.seen["cluster_id"]}), (org.everything, {org.seen["cluster_id"], org.hidden["cluster_id"]})):
                assert {getattr(row, column.key) for row in scoped_query(db, model, who.user)} == sees, model.__tablename__
        with pytest.raises(HTTPException) as refused:
            get_scoped_cluster(db, org.hidden["cluster_id"], org.viewer.user)
        assert refused.value.status_code == 404


def test_a_query_that_forgets_the_limit_still_finds_nothing_of_another_cluster(org):
    """The second layer: code that reads a table by hand, without `scoped_query`."""
    with SessionLocal() as db:
        db.info["hidden"] = org.hidden["cluster_id"]
        limit_session(db, org.viewer.user)
        for what, found in _queries(db):
            assert org.hidden["cluster_id"] not in found, what
        models = [m.class_ for m in Base.registry.mappers if hasattr(m.class_, "cluster_id")]
        assert len(models) >= 7
        for model in models:
            found = {row.cluster_id for row in db.query(model)}
            assert org.seen["cluster_id"] in found and org.hidden["cluster_id"] not in found, model.__tablename__
            counted = db.query(model).filter(model.cluster_id == org.hidden["cluster_id"]).count()
            assert counted == 0 == db.scalar(select(func.count(model.cluster_id)).where(model.cluster_id == org.hidden["cluster_id"]))
        assert db.query(IncidentDB).filter(IncidentDB.id == org.hidden["incident_id"]).update({"status": "RESOLVED"}, synchronize_session=False) == 0
        assert db.query(IncidentDB).filter(IncidentDB.id == org.hidden["incident_id"]).delete(synchronize_session=False) == 0
        db.rollback()
        limit_session(db, org.everything.user)
        db.expire_all()
        assert {c.id for c in db.query(ClusterDB).filter(ClusterDB.org_id == org.id)} == {org.seen["cluster_id"], org.hidden["cluster_id"]}


@pytest.mark.parametrize("role, stored, allowed", [
    ("viewer", None, None),
    ("operator", '["a", "b"]', {"a", "b"}),
    ("viewer", "[]", set()),
    ("admin", '["a"]', None),
    ("viewer", "not json", set()),  # what can't be read allows nothing, never everything
    ("viewer", '{"a": 1}', set()),
    ("viewer", "", set()),
    ("viewer", "null", set()),
    (None, '["a", 7]', {"a"}),
])
def test_what_is_stored_decides(role, stored, allowed):
    found = allowed_clusters(UserDB(role=role, cluster_ids_json=stored))
    assert found == (None if allowed is None else frozenset(allowed))


def test_a_member_with_no_cluster_left_sees_none(org):
    nobody = _member(org.id, "viewer", [])
    for key in _of("list"):
        res = _ask(key, nobody, params={"repository_id": org.seen["repository_id"]} if "drift" in key else {})
        assert SEEN not in res.text and HIDDEN not in res.text and res.status_code in (200, 404), key
    _call("DELETE", f"{API}/clusters/{org.seen['cluster_id']}", org.operator.token)
    assert _ask("GET /clusters", org.viewer).json() == [], "removing their only cluster doesn't open the others"


# --------------------------------------------------------------------------------------------------------- live updates


def _heard(who, *events, between=None):
    """The events a member's open page gets."""
    async def read():
        response = await telemetry_routes.stream_live_telemetry_events(user=who.user)
        heard = [await anext(response.body_iterator)]
        for event in events:
            await telemetry_routes.broadcaster.broadcast(event)
        if between:
            between()
        try:
            while True:
                heard.append(await asyncio.wait_for(anext(response.body_iterator), 0.5))
        except (TimeoutError, asyncio.TimeoutError, StopAsyncIteration) as end:
            return [json.loads(h.removeprefix("data: ")) for h in heard[1:]], isinstance(end, StopAsyncIteration)

    return asyncio.run(read())


def test_live_updates_tell_only_about_their_clusters(org):
    seen, hidden = org.seen["cluster_id"], org.hidden["cluster_id"]
    events = [
        {"event": "A", "org_id": org.id, "cluster_id": hidden},
        {"event": "B", "org_id": org.id, "cluster_id": seen, "more": 1},
        {"event": "C", "org_id": org.id},
        {"event": "D", "org_id": org.id, "cluster_id": "all"},
        {"event": "E", "org_id": org.id, "cluster_ids": [hidden, seen], "created_incidents": ["i"], "timestamp": "t"},
        {"event": "F", "org_id": org.id, "cluster_ids": [hidden]},
        {"event": "G", "org_id": "org-default", "cluster_id": seen},
    ]
    assert _heard(org.viewer, *events)[0] == [events[1], events[3], {"event": "E", "org_id": org.id, "timestamp": "t"}]
    assert _heard(org.everything, *events)[0] == events[:-1]


def test_every_live_update_says_which_cluster_it_is_about(org, monkeypatch):
    """One that doesn't isn't sent to a limited member, whose page would then show old data."""
    sent = []
    monkeypatch.setattr(telemetry_routes.broadcaster, "publish_nowait", lambda e: sent.append(e) or True)
    cid = org.seen["cluster_id"]
    for path, body in (
        ("/integrations/alertmanager/webhook", {"cluster_id": cid, "alerts": [{"status": "firing", "labels": {"alertname": "X", "pod": "p"}}]}),
        ("/integrations/pagerduty/webhook", {"cluster_id": cid, "event_action": "trigger", "payload": {"summary": "x", "severity": "critical"}}),
        ("/integrations/opsgenie/webhook", {"cluster_id": cid, "action": "Create", "alert": {"message": "x"}}),
    ):
        assert _call("POST", API + path, org.operator.token, json=body).status_code == 200
    assert len(sent) == 3 and all(event_for(frozenset([cid]), e) for e in sent)


@pytest.mark.parametrize("change, ends", [(None, False), ("limit", True), ("other cluster", True)])
def test_an_open_page_gets_a_new_connection_when_the_limit_changes(org, monkeypatch, change, ends):
    monkeypatch.setattr(telemetry_routes, "STREAM_ACCOUNT_CHECK_SECONDS", 0)
    who = org.everything if change == "limit" else org.viewer

    def set_limit():
        if change:
            body = {"all_clusters": False, "cluster_ids": [org.hidden["cluster_id"] if change == "other cluster" else org.seen["cluster_id"]]}
            assert _call("PATCH", f"{API}/org/members/{who.id}", org.admin.token, json=body).status_code == 200

    event = {"event": "A", "org_id": org.id, "cluster_id": org.seen["cluster_id"]}
    set_limit()
    heard, ended = _heard(who, event, event)
    assert (ended, heard) == ((True, []) if ends else (False, [event, event]))


# ------------------------------------------------------------------------------------------------------ an admin decides


def _limit(org, member_id, **body):
    return _call("PATCH", f"{API}/org/members/{member_id}", org.admin.token, json=body)


def test_an_admin_limits_a_member_and_lifts_the_limit(org):
    who, cid = org.everything, org.seen["cluster_id"]
    res = _limit(org, who.id, all_clusters=False, cluster_ids=[cid, cid, f" {cid} "])
    assert res.status_code == 200 and (res.json()["all_clusters"], res.json()["cluster_ids"]) == (False, [cid])
    assert [c["cluster_id"] for c in _ask("GET /clusters", who).json()] == [cid], "at once, in the session they have"
    me = _ask("GET /auth/me", who).json()
    assert me["limited_to_clusters"] is True
    assert _limit(org, who.id, is_active=True).json()["cluster_ids"] == [cid], "another change leaves it"
    assert _limit(org, who.id, role="viewer").json()["cluster_ids"] == [cid]
    res = _limit(org, who.id, all_clusters=True)
    assert (res.json()["all_clusters"], res.json()["cluster_ids"]) == (True, [])
    assert len(_ask("GET /clusters", who).json()) == 2 and _ask("GET /auth/me", who).json()["limited_to_clusters"] is False
    with SessionLocal() as db:
        logged = [d for (d,) in db.query(AuditLogDB.details).filter(AuditLogDB.org_id == org.id, AuditLogDB.action == "ORG_MEMBER_UPDATE").order_by(AuditLogDB.created_at, AuditLogDB.id)]
    assert sum(f"clusters:all->{cid}" in d for d in logged) == 1 and sum(f"clusters:{cid}->all" in d for d in logged) == 1
    assert sum("clusters:" in d for d in logged) == 2


@pytest.mark.parametrize("body, why", [
    (dict(all_clusters=False), "Choose at least one cluster"),
    (dict(all_clusters=False, cluster_ids=["", " "]), "Choose at least one cluster"),
    (dict(all_clusters=False, cluster_ids=["nowhere"]), "Unknown cluster(s): nowhere"),
    (dict(all_clusters=True, cluster_ids=["SEEN"]), "Send all_clusters as false"),
    (dict(cluster_ids=["SEEN"]), "Send all_clusters as false"),
    (dict(all_clusters=False, cluster_ids=["SEEN"], role="admin"), "An admin always sees every cluster"),
])
def test_a_choice_that_makes_no_sense_changes_nothing(org, body, why):
    body = {**body, **({"cluster_ids": [org.seen["cluster_id"] if c == "SEEN" else c for c in body["cluster_ids"]]} if "cluster_ids" in body else {})}
    before = _rows(org.id)
    res = _limit(org, org.everything.id, **body)
    assert res.status_code == 400 and why in res.json()["detail"], res.text
    assert _rows(org.id) == before
    if "role" not in body:
        res = _call("POST", f"{API}/org/invites", org.admin.token, json=body)
        assert res.status_code == 400 and why in res.json()["detail"] and _rows(org.id) == before


def test_another_organizations_cluster_cannot_be_given(org):
    other = f"org-3a-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        ensure_orgs(db, other)
        cid = _fill_cluster(db, other, SEEN)["cluster_id"]
    assert _limit(org, org.viewer.id, all_clusters=False, cluster_ids=[cid]).status_code == 400
    stray = _member(org.id, "operator", [cid])
    assert _ask("GET /clusters", stray).json() == [] and _ask("GET /clusters/{cluster_id}", stray, {"cluster_id": cid}).status_code == 404


def test_an_admin_is_never_limited_and_the_limit_waits_for_the_day_they_stop_being_one(org):
    who = org.viewer
    res = _limit(org, who.id, role="admin").json()
    assert (res["all_clusters"], res["cluster_ids"]) == (True, [])
    assert len(_ask("GET /clusters", who).json()) == 2
    res = _limit(org, who.id, role="viewer").json()
    assert (res["all_clusters"], res["cluster_ids"]) == (False, [org.seen["cluster_id"]])
    assert len(_ask("GET /clusters", who).json()) == 1


def test_an_invite_gives_only_the_chosen_clusters(org):
    cid = org.seen["cluster_id"]
    made = _call("POST", f"{API}/org/invites", org.admin.token, json={"role": "operator", "all_clusters": False, "cluster_ids": [cid]})
    assert made.status_code == 200 and (made.json()["all_clusters"], made.json()["cluster_ids"]) == (False, [cid]), made.text
    plain = _call("POST", f"{API}/org/invites", org.admin.token, json={"role": "operator"}).json()
    assert (plain["all_clusters"], plain["cluster_ids"]) == (True, [])
    listed = {i["id"]: i["cluster_ids"] for i in _call("GET", f"{API}/org/invites", org.admin.token).json()["invites"]}
    assert listed == {made.json()["invite_id"]: [cid], plain["invite_id"]: []}
    for invite, sees in ((made.json(), 1), (plain, 2)):
        joined = _call("POST", f"{API}/auth/register", json={
            "email": f"new-{uuid.uuid4().hex[:8]}@acme.test", "password": "Corr3ct-Horse-Battery", "invite_token": invite["invite_token"]})
        assert joined.status_code == 200 and joined.json()["user"]["limited_to_clusters"] is (sees == 1), joined.text
        assert len(_call("GET", f"{API}/clusters", joined.json()["access_token"]).json()) == sees


def test_going_back_to_the_version_before_shows_nobody_more(tmp_path, monkeypatch):
    """It knows no limits, so the limited members are suspended and their open invites are gone; the rest stays as it was."""
    from alembic.config import Config

    from alembic import command

    url = f"sqlite:///{(tmp_path / 'm040.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(cfg, "040_member_clusters")
    engine = create_engine(url)
    try:
        with engine.begin() as db:
            db.execute(text("INSERT INTO organizations (id, name, created_at) VALUES ('org-m', 'M', '2027-01-01')"))
            for name, role, limit in (("free", "viewer", None), ("limited", "operator", '["c"]'), ("none-left", "viewer", "[]"), ("admin", "admin", '["c"]')):
                db.execute(text("INSERT INTO users (id, email, hashed_password, org_id, role, is_active, session_version, cluster_ids_json) "
                                "VALUES (:n, :n || '@m.test', 'x', 'org-m', :r, true, 0, :l)"), {"n": name, "r": role, "l": limit})
            for name, limit, used in (("open", None, None), ("limited", '["c"]', None), ("used", '["c"]', "2027-01-01")):
                db.execute(text("INSERT INTO org_invites (id, org_id, token_hash, role, expires_at, used_at, cluster_ids_json) "
                                "VALUES (:n, 'org-m', :n, 'viewer', '2999-01-01', :u, :l)"), {"n": name, "u": used, "l": limit})
        command.downgrade(cfg, "039_cost_facts")
        with engine.connect() as db:
            assert {i for (i,) in db.execute(text("SELECT id FROM users WHERE is_active"))} == {"free", "admin"}
            assert {i for (i,) in db.execute(text("SELECT id FROM org_invites"))} == {"open", "used"}
            assert not {"cluster_ids_json"} & {c["name"] for t in ("users", "org_invites") for c in inspect(db).get_columns(t)}
        command.upgrade(cfg, "040_member_clusters")
    finally:
        engine.dispose()


def test_a_removed_cluster_is_not_named_any_more(org):
    both = [org.seen["cluster_id"], org.hidden["cluster_id"]]
    assert _limit(org, org.viewer.id, all_clusters=False, cluster_ids=both).status_code == 200
    assert _call("DELETE", f"{API}/clusters/{both[1]}", org.admin.token).status_code == 200
    members = _call("GET", f"{API}/org/members", org.admin.token).json()["members"]
    assert next(m for m in members if m["id"] == org.viewer.id)["cluster_ids"] == both[:1]
