"""Domain service for self-healing orchestration, remediation approvals, policy updates, and autonomous AI scans."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from fastapi import HTTPException
from sqlalchemy import case
from sqlalchemy.orm import Session

from app.core.rbac import scoped_query
from app.core.security import validate_k8s_name
from app.db.models import (
    ClusterDB,
    IncidentDB,
    RemediationActionDB,
    UserDB,
    utc_now_str,
)
from app.services.ai_copilot import diagnose_pod_issue
from app.services.ai_diagnosis import NOT_FOR_THE_MODEL
from app.services.ai_gateway import (
    call_custom_ai_copilot,
    get_ai_config,
    is_custom_ai_ready,
)
from app.services.ai_learning import enrich_deterministic_diagnosis_with_memory
from app.services.analysis_worker import apply_diagnosis_to_issue
from app.services.audit import record_audit_event
from app.services.fix_names import fix_name
from app.services.fix_planner import plan_fix
from app.services.fix_pull_requests import PULL_REQUEST, clusters_with_pull_requests
from app.services.incidents import NOT_PODS, namespace_of
from app.services.investigation_evidence import InvestigationBudget
from app.services.observability_context_service import (
    fetch_pod_observability_context,
    is_observability_context_enabled,
    with_observability,
)
from app.services.remediation_policy import (
    ALWAYS_APPROVED_ACTIONS,
    REPORTED_ONLY_ACTIONS,
    canonicalize_action,
    claim_fix_status,
    evaluate_and_queue_remediation,
    record_incident_event,
    runs_no_agent_demo,
    same_target,
    simulate_demo_fix,
    upsert_cluster_policy,
)
from app.services.remediation_preview import fix_view
from app.services.restart_impact import assess_restart_impact
from app.services.self_healing import execute_self_healing
from app.services.stale_fixes import expire_if_stale, stale_reason, stored_revisions, target_revision_for
from app.services.workload_owner import owner_of, reported_owner

logger = logging.getLogger(__name__)


def fire_and_forget_broadcast(payload: dict[str, Any]) -> None:
    """Dispatches a non-blocking SSE event to the active event loop if running."""
    try:
        from app.api.telemetry_routes import broadcaster

        broadcaster.publish_nowait(payload)
    except Exception as exc:
        logger.warning("Non-blocking SSE broadcast failed (%s)", type(exc).__name__)


def _reported_plan(cluster: Optional[ClusterDB], namespace: str, name: str, a_pod: bool) -> Optional[dict[str, Any]]:
    """The fix plan for the failing pod `name` in the cluster's last report, or for the failed job or almost full volume of
    that name; None when it has none."""
    try:
        report = json.loads((cluster.raw_telemetry_json if cluster else None) or "{}")
        issues, deployments = report.get("issues"), report.get("deployments")
    except (ValueError, AttributeError):
        return None
    for issue in issues if isinstance(issues, list) else []:
        if isinstance(issue, dict) and (issue.get("status") in NOT_PODS) != a_pod and issue.get("pod_name") == name and namespace_of(issue.get("namespace")) == namespace:
            return plan_fix(issue, deployments if isinstance(deployments, list) else ())
    return None


def trigger_self_healing_service(
    db: Session,
    *,
    cluster_id: str,
    user: UserDB,
    client_ip: Optional[str] = None,
    pod_name: Optional[str] = None,
    target_resource: Optional[str] = None,
    namespace: str = "default",
    action: Optional[str] = None,
    action_type: Optional[str] = None,
    dry_run: bool = False,
    simulate_error: Optional[str] = None,
    broadcast_fn: Callable[[dict[str, Any]], None] = fire_and_forget_broadcast,
) -> dict[str, Any]:
    """Validates inputs, evaluates cluster remediation policy, and dispatches or queues self-healing."""
    resolved_pod = pod_name or target_resource or "target-workload"
    requested_action = action or action_type or "restart"
    resolved_action = canonicalize_action(requested_action)
    if resolved_action is None:
        raise HTTPException(status_code=400, detail=f"Unsupported remediation action: '{str(requested_action)[:64]}'")

    if resolved_pod not in ("target-workload", "all"):
        try:
            resolved_pod = validate_k8s_name(resolved_pod, "pod_name")
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))

    if namespace:
        try:
            namespace = validate_k8s_name(namespace, "namespace")
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))

    caller_org = user.org_id
    cluster_obj = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
    if cluster_obj is not None and cluster_obj.org_id != caller_org:
        raise HTTPException(status_code=404, detail=f"Cluster '{cluster_id}' not found.")
    if cluster_obj is None and not (dry_run or simulate_error):
        raise HTTPException(status_code=404, detail=f"Cluster '{cluster_id}' not found.")
    is_live_agent = bool(
        cluster_obj
        and not cluster_obj.is_mock
        and (cluster_obj.connection_mode == "agent-push" or cluster_obj.kubeconfig_content == "agent-push")
    )
    target_org_id = cluster_obj.org_id if cluster_obj else caller_org

    only_reported = resolved_action in REPORTED_ONLY_ACTIONS
    # A memory fix is run on any app; the plan says which limit it sets when the agent reports the one the app has.
    planned = only_reported or resolved_action == "scale_memory"
    plan = _reported_plan(cluster_obj, namespace, resolved_pod, resolved_action not in ALWAYS_APPROVED_ACTIONS) if planned else None
    if only_reported and (plan is None or plan["action"] != resolved_action):
        # Never on a guess: only for a problem the agent reports, and only when it says that this can be done.
        raise HTTPException(
            status_code=409,
            detail=plan["fix"] if plan else f"The cluster's last report shows no problem of '{resolved_pod}' in namespace '{namespace}' that this would solve.",
        )
    if plan and plan["action"] != resolved_action:
        plan = None

    res = execute_self_healing(
        cluster_id=cluster_id,
        pod_name=resolved_pod,
        namespace=namespace,
        action=resolved_action,
        dry_run=dry_run,
        simulate_error=simulate_error,
        planned_command=plan["command"] if plan else None,
        target_memory_limit=plan["target_size"] if plan and resolved_action == "scale_memory" else None,
    )

    deployments: list[Any] = []
    if cluster_obj is not None and cluster_obj.raw_telemetry_json:
        try:
            deployments = (json.loads(cluster_obj.raw_telemetry_json) or {}).get("deployments") or []
        except (ValueError, TypeError, AttributeError):
            deployments = []
    owner = reported_owner(cluster_obj, namespace, resolved_pod)
    impact = assess_restart_impact(deployments, namespace, resolved_pod, resolved_action, owner=owner)
    res["restart_impact"] = impact
    if impact and res.get("status") != "FAILED" and not dry_run:
        res["blast_radius"] = impact["summary"]

    action_id = None
    is_queued_or_ok = res.get("status") in ("SUCCESS", "QUEUED")
    is_direct_cluster = bool(cluster_obj and not cluster_obj.is_mock and not is_live_agent)
    if is_direct_cluster and not (dry_run or simulate_error):
        # Nothing in ZELQORA runs kubectl against a kubeconfig cluster: queuing here would wait forever.
        command = res.get("executed_command") or res.get("proposed_command")
        res.update(
            {
                "status": "MANUAL_REQUIRED",
                "remote_agent_queued": False,
                "action_id": None,
                "verification_state": "NEEDS_AGENT",
                "suggested_fix": command,
                "message": (
                    "This cluster is connected with a kubeconfig, not the in-cluster agent, so ZELQORA can't run "
                    "fixes on it. Run the command yourself, or install the agent to fix it from here."
                ),
            }
        )
    elif dry_run or simulate_error:
        res["remote_agent_queued"] = False
        res["action_id"] = None
        res["verification_state"] = "FAILED"
    else:
        pol_res = evaluate_and_queue_remediation(
            db=db,
            cluster_id=cluster_id,
            org_id=target_org_id,
            pod_name=resolved_pod,
            namespace=namespace,
            action_type=resolved_action,
            reason="Started by a person, not proposed by ZELQORA.",
            respect_ai_toggle=False,
            initiated_by="human",
            target_revision=target_revision_for(
                resolved_action, namespace, resolved_pod, None, stored_revisions(cluster_obj),
                owner_kind=owner[0] if owner else None, owner_name=owner[1] if owner else None,
            ),
            owner=owner,
            target_size=plan["target_size"] if plan else None,
            planned_command=plan["command"] if plan else None,
        )
        pol_status = pol_res.get("status")
        if pol_status in ("BLOCKED_BY_POLICY", "THROTTLED"):
            db.commit()
            res["status"] = pol_status
            res["policy_reason"] = pol_res.get("reason")
            res["message"] = pol_res.get("reason") or res.get("message")
            res["remote_agent_queued"] = False
            res["action_id"] = None
            res["verification_state"] = pol_status
        elif pol_status == "PENDING_APPROVAL":
            db.commit()
            action_id = pol_res.get("action_id")
            broadcast_fn(
                {
                    "event": "REMEDIATION_PENDING_APPROVAL",
                    "org_id": target_org_id,
                    "cluster_id": cluster_id,
                    "action_id": action_id,
                    "pod_name": resolved_pod,
                    "namespace": namespace,
                    "action": resolved_action,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            )
            res["status"] = "PENDING_APPROVAL"
            res["remote_agent_queued"] = False
            res["action_id"] = action_id
            res["verification_state"] = "PENDING_APPROVAL"
        else:
            db.commit()
            action_id = pol_res.get("action_id")
            if not pol_res.get("deduplicated"):
                broadcast_fn(
                    {
                        "event": "REMEDIATION_TRIGGERED",
                        "org_id": target_org_id,
                        "cluster_id": cluster_id,
                        "pod_name": resolved_pod,
                        "namespace": namespace,
                        "action": resolved_action,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                )
            is_mock_cluster = bool(cluster_obj and cluster_obj.is_mock)
            if is_queued_or_ok and not is_live_agent and is_mock_cluster:
                act_rec = db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).first() if action_id else None
                simulate_demo_fix(db, cluster_id, resolved_pod, act_rec, utc_now_str())
                db.commit()

            res["remote_agent_queued"] = True
            res["action_id"] = action_id
            if is_live_agent:
                res["verification_state"] = "QUEUED_FOR_AGENT"
            elif is_mock_cluster:
                res["verification_state"] = "SIMULATED"
                res["message"] = f"Demo cluster, simulated: {fix_name(resolved_action)}, for {resolved_pod}. Nothing ran in a real cluster."
            else:
                res["verification_state"] = "QUEUED_NO_AGENT"

    record_audit_event(
        db,
        action="REMEDIATION_REQUEST",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{cluster_id}/{resolved_pod}",
        result=res.get("status", "SUCCESS") if isinstance(res, dict) else "SUCCESS",
        ip_address=client_ip,
        details=f"action={resolved_action}, dry_run={dry_run}, restart_impact={impact['level'] if impact else 'n/a'}",
    )
    return res


def get_cluster_remediation_status_service(db: Session, cluster_id: str) -> dict[str, Any]:
    """Returns the latest remediation actions and their live verification status for a cluster."""
    actions = (
        db.query(RemediationActionDB)
        .filter(RemediationActionDB.cluster_id == cluster_id)
        .order_by(RemediationActionDB.queued_at.desc())
        .limit(10)
        .all()
    )
    return {
        "cluster_id": cluster_id,
        "actions": [
            {
                "action_id": a.id,
                "action_type": a.action_type,
                "pod_name": a.pod_name,
                "namespace": a.namespace,
                "status": a.status,
                "proposed_command": a.proposed_command,
                "reason": a.reason,
                "target_memory_limit": a.target_memory_limit,
                "approved_by": a.approved_by,
                "approved_at": a.approved_at,
                "verification_details": a.verification_details,
                "rolled_back": bool(a.rolled_back),
                "queued_at": a.queued_at,
                "dispatched_at": a.dispatched_at,
                "completed_at": a.completed_at,
            }
            for a in actions
        ],
    }


def update_cluster_policy_service(
    db: Session,
    *,
    cluster: ClusterDB,
    user: UserDB,
    client_ip: Optional[str],
    mode: str,
    allowed_actions: list[str],
    allowed_namespaces: list[str],
    max_actions_per_hour: int,
) -> dict[str, Any]:
    """Updates a cluster's remediation policy and writes an audit event."""
    try:
        updated = upsert_cluster_policy(
            db,
            cluster_id=cluster.id,
            org_id=cluster.org_id,
            mode=mode,
            allowed_actions=allowed_actions,
            allowed_namespaces=allowed_namespaces,
            max_actions_per_hour=max_actions_per_hour,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    record_audit_event(
        db,
        action="POLICY_UPDATE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=cluster.id,
        result="SUCCESS",
        ip_address=client_ip,
        details=f"mode={updated['mode']}, max_actions_per_hour={updated['max_actions_per_hour']}",
    )
    return updated


def list_remediation_approvals_service(
    db: Session,
    user: UserDB,
    status: Optional[str] = None,
) -> dict[str, Any]:
    """Returns pending approval actions and recent reviewed remediations for the user's organization."""
    q = scoped_query(db, RemediationActionDB, user)
    if status:
        q = q.filter(RemediationActionDB.status == status)
    else:
        q = q.filter(
            RemediationActionDB.status.in_(
                [
                    "PENDING_APPROVAL", "PENDING", "DISPATCHED", "COMPLETED", "FAILED", "REJECTED", "UNVERIFIED", "REGRESSED",
                    "EXPIRED", "SIMULATED", PULL_REQUEST,
                ]
            )
        )
    # What waits comes first: many newer fixes must not push one that needs a decision off the list.
    waits_first = case((RemediationActionDB.status == "PENDING_APPROVAL", 0), (RemediationActionDB.status == PULL_REQUEST, 1), else_=2)
    rows = q.order_by(waits_first, RemediationActionDB.queued_at.desc()).limit(50).all()

    clusters = {c.id: c for c in scoped_query(db, ClusterDB, user).all()}
    now = datetime.now(timezone.utc)
    incidents = _open_incidents_of(db, user, [a for a in rows if a.status in ("PENDING_APPROVAL", PULL_REQUEST)])
    to_git = clusters_with_pull_requests(db, user.org_id)
    return {
        "approvals": [{**fix_view(a, clusters.get(a.cluster_id), now, to_git(a.cluster_id)), "incident_id": incidents.get(a.id)} for a in rows],
        "pending_count": sum(1 for a in rows if a.status == "PENDING_APPROVAL"),
    }


def _open_incidents_of(db: Session, user: UserDB, waiting: list[RemediationActionDB]) -> dict[str, str]:
    """The open incident each waiting fix would solve, by fix: its own pod's, else another pod's of the same workload."""
    if not waiting:
        return {}
    is_open = (IncidentDB.status == "ACTIVE", IncidentDB.cluster_id.in_({a.cluster_id for a in waiting}))
    by_place: dict[tuple[str, str], list[IncidentDB]] = {}
    for inc in scoped_query(db, IncidentDB, user).filter(*is_open).order_by(IncidentDB.created_at.desc()):
        by_place.setdefault((inc.cluster_id, namespace_of(inc.namespace)), []).append(inc)
    found = {}
    for act in waiting:
        same = [
            inc
            for inc in by_place.get((act.cluster_id, namespace_of(act.namespace)), [])
            if same_target(act.action_type, act.pod_name, inc.pod_name, owner_of(act), owner_of(inc))
        ]
        if same:
            found[act.id] = next((inc for inc in same if inc.pod_name == act.pod_name), same[0]).id
    return found


def _decide_waiting_fix(db: Session, act: RemediationActionDB, values: dict[str, Any]) -> None:
    """Records a decision on a fix only if it still waits for one when the decision is written.

    Two decisions can read the same waiting fix at once. The status is re-checked by the UPDATE itself, so only the first
    to commit takes effect; the other gets 409 and records nothing. Without it, a reject that read the fix before an
    approval committed would mark an approved (possibly already dispatched) fix REJECTED while the agent runs it.
    """
    if not claim_fix_status(db, act, _CAN_BE_DECIDED, values):
        db.rollback()
        raise HTTPException(status_code=409, detail=f"Action '{act.id}' was decided by someone else in the meantime.")


# A fix in a pull request can still be run in the cluster as well, or given up.
_CAN_BE_DECIDED = ("PENDING_APPROVAL", PULL_REQUEST)


def approve_remediation_action_service(
    db: Session,
    *,
    action_id: str,
    user: UserDB,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    """Approves a remediation action that waits for a decision, so the outbound agent can execute it."""
    caller_org = user.org_id
    act = db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).first()
    if not act or act.org_id != caller_org:
        raise HTTPException(status_code=404, detail=f"Remediation action '{action_id}' not found.")
    if act.status not in _CAN_BE_DECIDED:
        raise HTTPException(
            status_code=400,
            detail=f"Action '{action_id}' is in status '{act.status}', expected PENDING_APPROVAL.",
        )
    if act.status == PULL_REQUEST:  # not run, but not over either: its change may just have arrived
        cluster = db.query(ClusterDB).filter(ClusterDB.id == act.cluster_id).first()
        outdated = stale_reason(db, act, stored_revisions(cluster), cluster=cluster)
        if outdated:
            raise HTTPException(status_code=409, detail=outdated)
    stale = expire_if_stale(db, act)
    if stale:
        record_audit_event(
            db,
            action="REMEDIATION_APPROVE",
            org_id=user.org_id,
            actor_id=user.id,
            actor_email=user.email,
            target=f"{act.cluster_id}/{act.pod_name}",
            result="EXPIRED",
            ip_address=client_ip,
            details=f"action_id={act.id}, action_type={act.action_type}",
        )
        raise HTTPException(status_code=409, detail=stale)

    now_iso = datetime.now(timezone.utc).isoformat()
    _decide_waiting_fix(db, act, {"status": "PENDING", "approved_by": user.email, "approved_at": now_iso, "dispatched_at": None})
    record_incident_event(
        db,
        cluster_id=act.cluster_id,
        org_id=act.org_id or user.org_id,
        pod_name=act.pod_name,
        namespace=act.namespace,
        event_type="APPROVED",
        details=f"Approved by {user.email} ({fix_name(act.action_type)})",
        ts=now_iso,
    )
    cluster = db.query(ClusterDB).filter(ClusterDB.id == act.cluster_id).first()
    if runs_no_agent_demo(cluster):
        simulate_demo_fix(db, act.cluster_id, act.pod_name, act, utc_now_str())
    db.commit()
    record_audit_event(
        db,
        action="REMEDIATION_APPROVE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{act.cluster_id}/{act.pod_name}",
        result="SUCCESS",
        ip_address=client_ip,
        details=f"action_id={act.id}, action_type={act.action_type}",
    )
    return {
        "status": "APPROVED",
        "action_id": act.id,
        "next_status": act.status,
        "approved_by": user.email,
        "approved_at": now_iso,
    }


def reject_remediation_action_service(
    db: Session,
    *,
    action_id: str,
    user: UserDB,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    """Rejects a remediation action that waits for a decision. A pull request with it stays as it is in Git."""
    caller_org = user.org_id
    act = db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).first()
    if not act or act.org_id != caller_org:
        raise HTTPException(status_code=404, detail=f"Remediation action '{action_id}' not found.")
    if act.status not in _CAN_BE_DECIDED:
        raise HTTPException(
            status_code=400,
            detail=f"Action '{action_id}' is in status '{act.status}', expected PENDING_APPROVAL.",
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    _decide_waiting_fix(
        db, act, {"status": "REJECTED", "approved_by": user.email, "approved_at": now_iso, "completed_at": now_iso}
    )
    record_incident_event(
        db,
        cluster_id=act.cluster_id,
        org_id=act.org_id or user.org_id,
        pod_name=act.pod_name,
        namespace=act.namespace,
        event_type="REJECTED",
        details=f"Rejected by {user.email} ({fix_name(act.action_type)})",
        ts=now_iso,
    )
    db.commit()
    record_audit_event(
        db,
        action="REMEDIATION_REJECT",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"{act.cluster_id}/{act.pod_name}",
        result="REJECTED",
        ip_address=client_ip,
        details=f"action_id={act.id}, action_type={act.action_type}",
    )
    return {"status": "REJECTED", "action_id": act.id, "rejected_by": user.email, "rejected_at": now_iso}


async def run_autonomous_ai_cluster_scan_service(
    db: Session,
    *,
    cluster_id: str,
    user: UserDB,
    auto_heal: bool = True,
) -> dict[str, Any]:
    """Actively scans a cluster with the connected AI agent (or built-in SRE engine) and queues verified self-healing."""
    cluster = scoped_query(db, ClusterDB, user).filter(ClusterDB.id == cluster_id).first()
    if not cluster:
        # 404 like every other route that takes a cluster by ID; another organization's cluster answers the same.
        raise HTTPException(status_code=404, detail="Cluster not found.")

    issues_list = []
    telemetry_dict = {}
    if cluster.raw_telemetry_json:
        try:
            telemetry_dict = json.loads(cluster.raw_telemetry_json)
            issues_list = telemetry_dict.get("issues", []) or []
        except Exception:
            issues_list = []
    reported_deployments = telemetry_dict.get("deployments") or [] if isinstance(telemetry_dict, dict) else []

    now_iso = datetime.now(timezone.utc).isoformat()
    diagnoses = []
    actions_queued = []
    updated_issues = []
    investigations = InvestigationBudget()

    for iss in issues_list:
        p_name = iss.get("pod_name", "workload")
        p_ns = iss.get("namespace", "default")
        p_status = iss.get("status", "CrashLoopBackOff")
        p_msg = iss.get("message")
        p_reason = iss.get("last_reason")
        p_container = iss.get("container_name")
        p_restarts = iss.get("restart_count", 0)
        p_logs = iss.get("log_tail")
        p_events = list(iss.get("recent_events") or [])

        obs_ctx: Optional[dict[str, Any]] = None
        if is_observability_context_enabled(org_id=user.org_id):
            obs_ctx = await fetch_pod_observability_context(
                org_id=user.org_id,
                namespace=p_ns,
                pod_name=p_name,
            )

        diag = None
        if p_status not in NOT_FOR_THE_MODEL and is_custom_ai_ready(org_id=user.org_id):
            try:
                diag = await call_custom_ai_copilot(
                    pod_name=p_name,
                    namespace=p_ns,
                    status=p_status,
                    last_reason=p_reason,
                    message=p_msg,
                    container_name=p_container,
                    log_tail=p_logs,
                    recent_events=p_events,
                    restart_count=p_restarts,
                    org_id=user.org_id,
                    observability_context=obs_ctx,
                    lookups=investigations.lookups_for(
                        db, org_id=user.org_id, cluster=cluster, namespace=p_ns, pod_name=p_name
                    ),
                    reported=iss,
                )
            except Exception:
                diag = None

        if not diag:
            known_logs, known_events = with_observability(p_logs, p_events, obs_ctx)
            diag = diagnose_pod_issue(
                pod_name=p_name,
                namespace=p_ns,
                status=p_status,
                last_reason=p_reason,
                message=p_msg,
                container_name=p_container,
                log_tail=known_logs,
                recent_events=known_events,
                deployments=reported_deployments,
                restart_count=p_restarts or 0,
                image=iss.get("image"),
                deployment_revision=iss.get("deployment_revision"),
                reported=iss,
            )
            enrich_deterministic_diagnosis_with_memory(db, diag, p_status, p_reason, p_msg, org_id=cluster.org_id)

        apply_diagnosis_to_issue(iss, diag, reported_deployments)
        resolved_act = iss["action_type"]
        updated_issues.append(iss)

        act_id = None
        policy_status = None if resolved_act else "NO_AUTOMATIC_FIX"
        if auto_heal and resolved_act:
            pol_res = evaluate_and_queue_remediation(
                db=db,
                cluster_id=cluster_id,
                org_id=cluster.org_id,
                pod_name=p_name,
                namespace=p_ns,
                action_type=resolved_act,
                reason=diag.get("root_cause") or f"Autonomous AI scan remediation for {p_name}",
                current_memory_mb=iss.get("memory_limit_mb"),
                respect_ai_toggle=False,
                target_revision=target_revision_for(
                    resolved_act, p_ns, p_name, iss.get("deployment_revision"), stored_revisions(cluster),
                    owner_kind=iss.get("owner_kind"), owner_name=iss.get("owner_name"),
                ),
                rollback_to=iss["fix_plan"]["rollback_to"],
                rollback_change=iss["fix_plan"]["rollback_change"],
                needs_approval=iss["fix_plan"]["needs_approval"],
                target_size=iss["fix_plan"]["target_size"],
                planned_command=iss["fix_plan"]["command"],
            )
            policy_status = pol_res.get("status")
            if pol_res.get("action_id"):
                act_id = pol_res["action_id"]
                actions_queued.append(
                    {
                        "action_id": act_id,
                        "pod_name": p_name,
                        "namespace": p_ns,
                        "action_type": resolved_act,
                        "kubectl_fix_cmd": pol_res.get("proposed_command") or diag.get("kubectl_fix_cmd"),
                        "status": policy_status or "PENDING",
                    }
                )

        diagnoses.append(
            {
                "pod_name": p_name,
                "namespace": p_ns,
                "status": p_status,
                "root_cause": diag.get("root_cause"),
                "action_type": resolved_act,
                "kubectl_fix_cmd": iss["kubectl_fix_cmd"],
                "kubectl_command": iss["kubectl_fix_cmd"],
                "fix_plan": iss["fix_plan"],
                "queued_action_id": act_id,
                "policy_status": policy_status,
                "ai_provider": diag.get("ai_provider"),
                "confidence_score": diag.get("confidence_score", 0.92),
                "ai_checks": diag.get("checks"),
            }
        )

    if telemetry_dict and updated_issues:
        telemetry_dict["issues"] = updated_issues
        cluster.raw_telemetry_json = json.dumps(telemetry_dict)
    db.commit()

    org_ai_cfg = get_ai_config(org_id=user.org_id)
    return {
        "status": "SCAN_COMPLETE",
        "cluster_id": cluster_id,
        "cluster_name": cluster.name,
        "ai_provider": diagnoses[0]["ai_provider"]
        if diagnoses
        else (
            f"{str(org_ai_cfg.get('provider', 'openai')).title()} ({org_ai_cfg.get('model_name', '')})"
            if is_custom_ai_ready(org_id=user.org_id)
            else "Built-in diagnosis"
        ),
        "message": (
            f"Scanned {len(diagnoses)} failing workload(s) and queued {len(actions_queued)} verified self-healing action(s)."
            if diagnoses
            else "Nothing is failing in this cluster's last report."
        ),
        "issues_scanned": len(diagnoses),
        "diagnoses": diagnoses,
        "scan_results": diagnoses,
        "actions_queued": actions_queued,
        "scanned_at": now_iso,
    }
