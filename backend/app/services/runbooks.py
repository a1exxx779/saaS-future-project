"""Runbooks: customer-defined fixes, under the same signing, policy and approval as the built-in ones (v4 item 20).

A runbook is an ordered list of steps from a fixed set. There is no step that runs a command or kubectl arguments
someone typed: each step is one of the changes the agent already knows how to make safely, or a wait or health check.
Every step acts on the pod the run is started for, or on its workload.

A run is one remediation action with action_type "runbook". It goes through the cluster's policy like any fix (mode,
allowed namespaces, the agent's permissions, one open fix per workload, the hourly limit), and every change step must
be in the policy's allowed actions. The action keeps a copy of the steps: that copy is what is approved, signed (the
signature covers every step, app.core.action_signing) and run, even if the runbook is edited or deleted after.

The agent (1.11.0+, MIN_RUNBOOK_VERSION) checks the signature and the steps again, runs the steps in order with the
workload locked, verifies each change like a single fix, and stops at the first step that fails.

A runbook can also be linked to error types (part B): the fix planner's kinds, such as "oom_killed". When an error of
one of them appears on a cluster whose agent runs runbooks, the runbook is proposed instead of the built-in fix, and
always waits for a person's approval (propose_runbook_for_issue). Each error type belongs to at most one runbook of an
organization, so which one is proposed is never a guess.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.core.rbac import get_scoped_cluster, scoped_query
from app.core.security import validate_k8s_name
from app.db.locks import advisory_xact_lock
from app.db.models import ClusterDB, RunbookDB, UserDB
from app.services.agent_versions import MIN_RUNBOOK_VERSION, version_at_least
from app.services.audit import record_audit_event
from app.services.ready_made_runbooks import READY_MADE_RUNBOOKS
from app.services.workload_owner import Owner

MAX_STEPS = 10
MAX_TOTAL_WAIT_SECONDS = 1800
MAX_NAME_LENGTH = 80
MAX_DESCRIPTION_LENGTH = 500
REPLICAS_RANGE = (1, 50)
WAIT_RANGE = (5, 600)
# Only Mi: the agent uses a memory hint only in Mi (push_agent.plan_memory_increase), as a floor for the new limit.
_MEMORY_LIMIT = re.compile(r"[1-9][0-9]{1,5}Mi")

# Each step type and its parameters: (name, required).
STEP_TYPES: dict[str, tuple[tuple[str, bool], ...]] = {
    "restart": (),
    "rollback": (),
    "scale_memory": (("memory_limit", False),),
    "scale_replicas": (("replicas", True),),
    "delete_pod": (),
    "wait": (("seconds", True),),
    "check_healthy": (),
}

# The error types a runbook can be proposed for: the fix planner's kinds of a failing pod that has a workload to act
# on, with how the Runbooks page names them. A stuck terminating pod, a lost node or a pod without a controller has
# none, so no runbook is proposed for them.
TRIGGER_KINDS: dict[str, str] = {
    "oom_killed": "Out of memory (OOMKilled)",
    "crash_loop": "Crash loop",
    "crash_after_rollout": "Crashing since a rollout",
    "probe_failing": "Failing health probe",
    "image_not_found": "Image not found",
    "image_access_denied": "Image access denied",
    "image_pull": "Image pull failing",
    "config_missing": "Missing config or secret",
    "cannot_start": "Container can't be started",
    "stuck_starting": "Pod stuck while starting",
    "unschedulable": "Pod can't be scheduled",
}

# The policy action each change step needs in the cluster's allowed actions. Waits and checks change nothing.
STEP_POLICY_ACTION = {
    "restart": "restart",
    "rollback": "rollback",
    "scale_memory": "scale_memory",
    "scale_replicas": "scale_replicas",
    "delete_pod": "delete",
}


def _int_param(step: dict[str, Any], name: str, low: int, high: int, index: int) -> int:
    value = step.get(name)
    # bool is an int in Python: true would pass as 1.
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ValueError(f"Step {index}: '{name}' must be a whole number from {low} to {high}.")
    return value


def normalize_steps(raw: Any) -> list[dict[str, Any]]:
    """The steps in their canonical form (only known keys), or ValueError saying what is wrong."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("A runbook needs at least one step.")
    if len(raw) > MAX_STEPS:
        raise ValueError(f"A runbook has at most {MAX_STEPS} steps.")
    steps: list[dict[str, Any]] = []
    for index, step in enumerate(raw, start=1):
        if not isinstance(step, dict):
            raise ValueError(f"Step {index} must be an object with a 'type'.")
        kind = step.get("type")
        if kind not in STEP_TYPES:
            raise ValueError(f"Step {index}: unknown type '{str(kind)[:40]}'. Known: {', '.join(STEP_TYPES)}.")
        params = STEP_TYPES[kind]
        unknown = sorted(set(step) - {"type"} - {name for name, _ in params})
        if unknown:
            raise ValueError(f"Step {index} ({kind}): unknown field(s) {', '.join(unknown)}.")
        clean: dict[str, Any] = {"type": kind}
        if kind == "scale_replicas":
            clean["replicas"] = _int_param(step, "replicas", *REPLICAS_RANGE, index)
        elif kind == "wait":
            clean["seconds"] = _int_param(step, "seconds", *WAIT_RANGE, index)
        elif kind == "scale_memory" and step.get("memory_limit") is not None:
            limit = step["memory_limit"]
            if not isinstance(limit, str) or not _MEMORY_LIMIT.fullmatch(limit):
                raise ValueError(f"Step {index}: 'memory_limit' must be in Mi, for example 512Mi.")
            clean["memory_limit"] = limit
        steps.append(clean)
    if not any(s["type"] in STEP_POLICY_ACTION for s in steps):
        raise ValueError("A runbook needs at least one step that changes something (only waits and checks).")
    if sum(s.get("seconds", 0) for s in steps) > MAX_TOTAL_WAIT_SECONDS:
        raise ValueError(f"A runbook waits at most {MAX_TOTAL_WAIT_SECONDS} seconds in all.")
    return steps


def step_text(step: dict[str, Any]) -> str:
    """One step in words, as the approver reads it."""
    kind = step.get("type")
    if kind == "restart":
        return "Restart the workload's pods"
    if kind == "rollback":
        return "Roll the workload back to its previous version"
    if kind == "scale_memory":
        floor = f" (to at least {step['memory_limit']})" if step.get("memory_limit") else ""
        return f"Raise the crashing container's memory limit{floor}"
    if kind == "scale_replicas":
        return f"Scale the workload to {step.get('replicas')} {'copy' if step.get('replicas') == 1 else 'copies'}"
    if kind == "delete_pod":
        return "Delete the pod the run was started for"
    if kind == "wait":
        return f"Wait {step.get('seconds')} s"
    if kind == "check_healthy":
        return "Check that every pod is ready and none fails; stop if not"
    return f"Unknown step '{kind}'"


def steps_summary(steps: list[dict[str, Any]]) -> str:
    return "; ".join(f"{i}. {step_text(s)}" for i, s in enumerate(steps, start=1))


def step_policy_actions(steps: list[dict[str, Any]]) -> list[str]:
    """The policy actions the steps need, in order, without repeats."""
    return list(dict.fromkeys(STEP_POLICY_ACTION[s["type"]] for s in steps if s.get("type") in STEP_POLICY_ACTION))


def normalize_triggers(raw: Any) -> list[str]:
    """The error types in a fixed order without repeats, or ValueError naming an unknown one."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("Triggers must be a list of error types.")
    unknown = sorted({str(t)[:40] for t in raw if not isinstance(t, str) or t not in TRIGGER_KINDS})
    if unknown:
        raise ValueError(f"Unknown error type(s): {', '.join(unknown)}. Known: {', '.join(TRIGGER_KINDS)}.")
    return [kind for kind in TRIGGER_KINDS if kind in raw]


def parse_triggers(text: Optional[str]) -> list[str]:
    """Stored triggers, [] when missing or unreadable; unknown kinds are dropped."""
    try:
        triggers = json.loads(text) if text else []
    except (ValueError, TypeError):
        return []
    return [t for t in triggers if t in TRIGGER_KINDS] if isinstance(triggers, list) else []


def parse_steps(text: Optional[str]) -> list[dict[str, Any]]:
    """Steps stored as JSON, [] when missing or unreadable."""
    try:
        steps = json.loads(text) if text else []
    except (ValueError, TypeError):
        return []
    return steps if isinstance(steps, list) else []


def runbook_unavailable_reason(cluster: Optional[ClusterDB]) -> Optional[str]:
    """Why a runbook can't run on this cluster, or None."""
    from app.services.direct_collection import is_direct_cluster
    from app.services.remediation_preview import agent_version_of

    if cluster is None:
        return "The cluster no longer exists."
    if not cluster.last_telemetry_pushed_at or is_direct_cluster(cluster):
        return "No agent runs in this cluster, and only the agent runs runbooks."
    version = agent_version_of(cluster)
    if not version_at_least(version, MIN_RUNBOOK_VERSION):
        return f"The cluster's agent ({version or 'unknown version'}) can't run runbooks: update it to {MIN_RUNBOOK_VERSION} or later."
    return None


def runbook_view(rb: RunbookDB) -> dict[str, Any]:
    steps = parse_steps(rb.steps_json)
    return {
        "id": rb.id,
        "name": rb.name,
        "description": rb.description,
        "version": rb.version,
        "steps": steps,
        "step_texts": [step_text(s) for s in steps],
        "policy_actions": step_policy_actions(steps),
        "triggers": parse_triggers(rb.triggers_json),
        "created_by": rb.created_by,
        "created_at": rb.created_at,
        "updated_by": rb.updated_by,
        "updated_at": rb.updated_at,
    }


def _clean_text(name: Any, description: Any) -> tuple[str, Optional[str]]:
    clean_name = name.strip() if isinstance(name, str) else ""
    if not clean_name or len(clean_name) > MAX_NAME_LENGTH or not clean_name.isprintable():
        raise ValueError(f"The name must be 1 to {MAX_NAME_LENGTH} printable characters.")
    if description is None:
        return clean_name, None
    if not isinstance(description, str) or len(description) > MAX_DESCRIPTION_LENGTH:
        raise ValueError(f"The description is at most {MAX_DESCRIPTION_LENGTH} characters.")
    return clean_name, description.strip() or None


def _owned(db: Session, runbook_id: str, user: UserDB) -> RunbookDB:
    rb = scoped_query(db, RunbookDB, user).filter(RunbookDB.id == runbook_id).first()
    if rb is None:
        raise HTTPException(status_code=404, detail=f"Runbook '{runbook_id}' not found.")
    return rb


def _audit(db: Session, user: UserDB, action: str, target: str, details: str, client_ip: Optional[str], result: str = "SUCCESS") -> None:
    record_audit_event(
        db,
        action=action,
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=target,
        result=result,
        ip_address=client_ip,
        details=details,
    )


def list_runbooks_service(db: Session, user: UserDB) -> dict[str, Any]:
    rows = scoped_query(db, RunbookDB, user).order_by(RunbookDB.name).all()
    return {
        "runbooks": [runbook_view(rb) for rb in rows],
        "min_agent_version": MIN_RUNBOOK_VERSION,
        # What the editor offers: every step type with its limits, and every error type a runbook can be linked to.
        "step_types": [
            {"type": kind, "params": [{"name": name, "required": required} for name, required in params]}
            for kind, params in STEP_TYPES.items()
        ],
        "trigger_kinds": [{"kind": kind, "label": label} for kind, label in TRIGGER_KINDS.items()],
        # What an admin can start from: nobody's runbook until it is saved.
        "ready_made": [{**rb, "step_texts": [step_text(s) for s in rb["steps"]]} for rb in READY_MADE_RUNBOOKS],
        "limits": {
            "max_steps": MAX_STEPS,
            "replicas": list(REPLICAS_RANGE),
            "wait_seconds": list(WAIT_RANGE),
            "max_total_wait_seconds": MAX_TOTAL_WAIT_SECONDS,
        },
    }


def get_runbook_service(db: Session, runbook_id: str, user: UserDB) -> dict[str, Any]:
    return runbook_view(_owned(db, runbook_id, user))


def _check_triggers_free(db: Session, user: UserDB, triggers: list[str], runbook_id: Optional[str]) -> None:
    """409 when another runbook of the organization already handles one of these error types.

    Checked, then saved: on PostgreSQL the organization's runbook links are locked until the caller's commit, so two
    admins linking the same error type at once can't both pass the check.
    """
    if not triggers:
        return
    advisory_xact_lock(db, f"zelqora:runbook-triggers:{user.org_id}")
    for other in scoped_query(db, RunbookDB, user).filter(RunbookDB.id != (runbook_id or "")).all():
        taken = sorted(set(parse_triggers(other.triggers_json)) & set(triggers))
        if taken:
            raise HTTPException(
                status_code=409,
                detail=f"Runbook '{other.name}' is already proposed for {', '.join(TRIGGER_KINDS[t] for t in taken)}: "
                "each error type has one runbook.",
            )


def _commit_or_conflict(db: Session, name: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"A runbook named '{name}' already exists.")


def create_runbook_service(
    db: Session,
    *,
    user: UserDB,
    name: Any,
    description: Any,
    steps: Any,
    triggers: Any = None,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    try:
        clean_name, clean_description = _clean_text(name, description)
        clean_steps = normalize_steps(steps)
        clean_triggers = normalize_triggers(triggers)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    _check_triggers_free(db, user, clean_triggers, None)
    rb = RunbookDB(
        org_id=user.org_id,
        name=clean_name,
        description=clean_description,
        steps_json=json.dumps(clean_steps),
        triggers_json=json.dumps(clean_triggers),
        version=1,
        created_by=user.email,
        updated_by=user.email,
    )
    db.add(rb)
    _commit_or_conflict(db, clean_name)
    _audit(
        db, user, "RUNBOOK_CREATE", rb.id,
        f"name={clean_name}, version=1, triggers={','.join(clean_triggers) or 'none'}, steps={steps_summary(clean_steps)}",
        client_ip,
    )
    return runbook_view(rb)


def update_runbook_service(
    db: Session,
    *,
    runbook_id: str,
    user: UserDB,
    name: Any,
    description: Any,
    steps: Any,
    triggers: Any = None,
    expected_version: Optional[int] = None,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    """Saves a new version. Runs already started keep the steps they were started with.

    `expected_version`, when given, is the version the editor loaded: an edit made over an older version than the
    current one gets 409 instead of replacing changes the editor never saw (QA-016, QA-020).
    """
    rb = _owned(db, runbook_id, user)
    if expected_version is not None and expected_version != rb.version:
        raise HTTPException(
            status_code=409,
            detail=f"Runbook '{rb.name}' was changed by someone else since you opened it (it is now version "
            f"{rb.version}): reload it and edit again.",
        )
    try:
        clean_name, clean_description = _clean_text(name, description)
        clean_steps = normalize_steps(steps)
        clean_triggers = normalize_triggers(triggers)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    _check_triggers_free(db, user, clean_triggers, rb.id)
    new_steps, new_triggers = json.dumps(clean_steps), json.dumps(clean_triggers)
    unchanged = (clean_name, clean_description, new_steps) == (rb.name, rb.description, rb.steps_json)
    if unchanged and clean_triggers == parse_triggers(rb.triggers_json):
        return runbook_view(rb)
    read_version, read_name = rb.version, rb.name
    values = {
        "name": clean_name,
        "description": clean_description,
        "steps_json": new_steps,
        "triggers_json": new_triggers,
        "version": (read_version or 1) + 1,
        "updated_by": user.email,
    }
    # Only over the version this edit read: of two edits saved at once, the second would otherwise replace the first
    # without a trace, both recorded as the same new version.
    try:
        changed = (
            db.query(RunbookDB)
            .filter(RunbookDB.id == rb.id, RunbookDB.version == read_version)
            .update(values, synchronize_session=False)
        )
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"A runbook named '{clean_name}' already exists.")
    if changed != 1:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"Runbook '{read_name}' was changed by someone else in the meantime: reload it and edit again.",
        )
    for key, value in values.items():
        set_committed_value(rb, key, value)
    _commit_or_conflict(db, clean_name)
    _audit(
        db, user, "RUNBOOK_UPDATE", rb.id,
        f"name={clean_name}, version={rb.version}, triggers={','.join(clean_triggers) or 'none'}, "
        f"steps={steps_summary(clean_steps)}",
        client_ip,
    )
    return runbook_view(rb)


def delete_runbook_service(db: Session, *, runbook_id: str, user: UserDB, client_ip: Optional[str] = None) -> dict[str, Any]:
    """Deletes the runbook. Runs already started keep their copy of the steps."""
    rb = _owned(db, runbook_id, user)
    details = f"name={rb.name}, version={rb.version}"
    db.delete(rb)
    db.commit()
    _audit(db, user, "RUNBOOK_DELETE", runbook_id, details, client_ip)
    return {"status": "DELETED", "id": runbook_id}


def run_runbook_service(
    db: Session,
    *,
    runbook_id: str,
    user: UserDB,
    cluster_id: str,
    pod_name: Any,
    namespace: Any,
    client_ip: Optional[str] = None,
) -> dict[str, Any]:
    """Starts a run of the runbook on a pod's workload, through the cluster's policy (it may wait for approval)."""
    from app.services.remediation_policy import evaluate_and_queue_remediation

    rb = _owned(db, runbook_id, user)
    cluster = get_scoped_cluster(db, cluster_id, user)
    try:
        pod = validate_k8s_name(pod_name if isinstance(pod_name, str) else None, "pod_name")
        ns = validate_k8s_name(namespace if isinstance(namespace, str) else None, "namespace")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    unavailable = runbook_unavailable_reason(cluster)
    if unavailable:
        raise HTTPException(status_code=409, detail=unavailable)
    steps = parse_steps(rb.steps_json)
    try:
        steps = normalize_steps(steps)
    except ValueError as exc:  # pragma: no cover - stored steps were checked when saved
        raise HTTPException(status_code=409, detail=f"The runbook's steps are no longer valid: {exc}")

    res = evaluate_and_queue_remediation(
        db,
        cluster.id,
        cluster.org_id,
        pod,
        ns,
        "runbook",
        reason=f"Runbook '{rb.name}' (version {rb.version}), started by {user.email}: {steps_summary(steps)}",
        respect_ai_toggle=False,
        initiated_by="human",
        runbook={"id": rb.id, "name": rb.name, "version": rb.version, "steps": steps},
    )
    queued = res.get("action_id") and not res.get("deduplicated")
    db.commit()
    _audit(
        db,
        user,
        "RUNBOOK_RUN",
        f"{cluster.id}/{ns}/{pod}",
        f"runbook={rb.id}, name={rb.name}, version={rb.version}, status={res.get('status')}, "
        f"action_id={res.get('action_id')}, reason={res.get('reason') or ''}",
        client_ip,
        result="SUCCESS" if queued else "BLOCKED",
    )
    if res.get("deduplicated"):
        raise HTTPException(
            status_code=409,
            detail=f"A fix for this workload is already open ({res.get('status')}, {res.get('action_id')}): wait for it first.",
        )
    if not queued:
        code = 429 if res.get("status") == "THROTTLED" else 409
        raise HTTPException(status_code=code, detail=res.get("reason") or "The cluster's policy didn't allow this run.")
    return {**res, "runbook": runbook_view(rb)}


def runbook_for_error(db: Session, org_id: str, plan_kind: Optional[str]) -> Optional[RunbookDB]:
    """The organization's runbook linked to this error type, or None."""
    if not plan_kind or plan_kind not in TRIGGER_KINDS:
        return None
    for rb in db.query(RunbookDB).filter(RunbookDB.org_id == org_id).order_by(RunbookDB.name).all():
        if plan_kind in parse_triggers(rb.triggers_json):
            return rb
    return None


def proposal_view(res: dict[str, Any]) -> dict[str, Any]:
    """What an issue shows about the runbook proposed for it: which one, and what the policy did with it."""
    return {
        **(res.get("runbook") or {}),
        "status": res.get("status") or ("PENDING_APPROVAL" if res.get("pending_approval") else None),
        "action_id": res.get("action_id"),
        "reason": res.get("reason"),
        **({"blocked_by": res["blocked_by"]} if res.get("blocked_by") else {}),
    }


def propose_runbook_for_issue(
    db: Session,
    *,
    cluster_id: str,
    org_id: str,
    pod_name: str,
    namespace: str,
    plan_kind: Optional[str],
    reason: str,
    agent_permissions: Optional[dict] = None,
    owner: Optional[Owner] = None,
    target_revision: Optional[str] = None,
    instead_of: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Proposes the runbook linked to this error, for approval, in place of the built-in fix (`instead_of`, if any).

    None (the built-in fix is used, as without runbooks) when no runbook is linked to the error type, when the
    cluster's agent can't run runbooks, or when the runbook's stored steps can't be read. Otherwise the result of
    queuing it through the cluster's policy, with "runbook": {"id", "name", "version"}: a proposal always waits for
    approval (app.services.remediation_policy), and one the policy refuses is reported, not replaced by the built-in
    fix, because the organization chose the runbook for this error.
    """
    from app.services.remediation_policy import evaluate_and_queue_remediation

    rb = runbook_for_error(db, org_id, plan_kind)
    if rb is None:
        return None
    cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id, ClusterDB.org_id == org_id).first()
    if runbook_unavailable_reason(cluster) is not None:
        return None
    try:
        steps = normalize_steps(parse_steps(rb.steps_json))
    except ValueError:
        return None
    res = evaluate_and_queue_remediation(
        db,
        cluster_id,
        org_id,
        pod_name,
        namespace,
        "runbook",
        reason=f"Runbook '{rb.name}' (version {rb.version}), linked to {TRIGGER_KINDS[plan_kind]}: {reason}",
        respect_ai_toggle=True,
        initiated_by="ai",
        agent_permissions=agent_permissions,
        target_revision=target_revision,
        owner=owner,
        runbook={"id": rb.id, "name": rb.name, "version": rb.version, "steps": steps},
        instead_of=instead_of,
    )
    return {**res, "runbook": {"id": rb.id, "name": rb.name, "version": rb.version}}
