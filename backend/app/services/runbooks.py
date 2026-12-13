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
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.rbac import get_scoped_cluster, scoped_query
from app.core.security import validate_k8s_name
from app.db.models import ClusterDB, RunbookDB, UserDB
from app.services.agent_versions import MIN_RUNBOOK_VERSION, version_at_least
from app.services.audit import record_audit_event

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
        return "Roll the workload back to its previous revision"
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
    return {"runbooks": [runbook_view(rb) for rb in rows], "min_agent_version": MIN_RUNBOOK_VERSION}


def get_runbook_service(db: Session, runbook_id: str, user: UserDB) -> dict[str, Any]:
    return runbook_view(_owned(db, runbook_id, user))


def _commit_or_conflict(db: Session, name: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"A runbook named '{name}' already exists.")


def create_runbook_service(
    db: Session, *, user: UserDB, name: Any, description: Any, steps: Any, client_ip: Optional[str] = None
) -> dict[str, Any]:
    try:
        clean_name, clean_description = _clean_text(name, description)
        clean_steps = normalize_steps(steps)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    rb = RunbookDB(
        org_id=user.org_id,
        name=clean_name,
        description=clean_description,
        steps_json=json.dumps(clean_steps),
        version=1,
        created_by=user.email,
        updated_by=user.email,
    )
    db.add(rb)
    _commit_or_conflict(db, clean_name)
    _audit(db, user, "RUNBOOK_CREATE", rb.id, f"name={clean_name}, version=1, steps={steps_summary(clean_steps)}", client_ip)
    return runbook_view(rb)


def update_runbook_service(
    db: Session, *, runbook_id: str, user: UserDB, name: Any, description: Any, steps: Any, client_ip: Optional[str] = None
) -> dict[str, Any]:
    """Saves a new version. Runs already started keep the steps they were started with."""
    rb = _owned(db, runbook_id, user)
    try:
        clean_name, clean_description = _clean_text(name, description)
        clean_steps = normalize_steps(steps)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    new_steps = json.dumps(clean_steps)
    if (clean_name, clean_description, new_steps) == (rb.name, rb.description, rb.steps_json):
        return runbook_view(rb)
    rb.name, rb.description, rb.steps_json = clean_name, clean_description, new_steps
    rb.version = (rb.version or 1) + 1
    rb.updated_by = user.email
    _commit_or_conflict(db, clean_name)
    _audit(db, user, "RUNBOOK_UPDATE", rb.id, f"name={clean_name}, version={rb.version}, steps={steps_summary(clean_steps)}", client_ip)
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
