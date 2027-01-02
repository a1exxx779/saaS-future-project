"""Apps that ask for much more CPU or memory than they use, and a lower request for them (Growth item 2).

The agent (1.29.0+) measures the most each container used and reports the request that would be enough (`cheaper_requests` in
its report). This module prices that, says what isn't known for which cluster, and lets an operator propose the change. The
numbers always come from the agent's last report, never from the browser.

Such a fix is a `lower_requests` like the one for a pod no node has room for, and runs, is checked and is undone the same way.
What differs is kept in `remediation_actions.cost_facts`: nothing is broken, so it always waits for approval, no incident
belongs to it, and it isn't run once the app has a problem.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.rbac import scoped_query
from app.core.time_utils import parse_utc_datetime
from app.db.models import ClusterDB, RemediationActionDB, UserDB
from app.services.audit import record_audit_event
from app.services.cloud_pricing_service import get_cached_org_provider_rates
from app.services.cost_radar import pricing_of
from app.services.direct_collection import is_direct_cluster
from app.services.fix_names import fix_name
from app.services.fix_planner import amounts_text, reported_amounts, time_text
from app.services.incident_story import NO_DATA_NOW
from app.services.incidents import namespace_of
from app.services.remediation_policy import agent_permission_block_reason, evaluate_and_queue_remediation, same_target
from app.services.stale_fixes import has_a_problem, stored_revisions, target_revision_for
from app.services.workload_owner import owner_of

ACTION = "lower_requests"
MIN_CHEAPER_VERSION = "1.29.0"
MAX_APPS = 50  # of one cluster, as the agent sends at most
# The website calls a cluster offline after this long without a report (app.services.cluster_overview).
SILENT_AFTER = timedelta(seconds=90)
# How long the page says how the last attempt ended.
REMEMBER_ENDED = timedelta(days=7)
_OPEN = ("PENDING_APPROVAL", "PENDING", "DISPATCHED", "PULL_REQUEST")
_ENDED = ("COMPLETED", "FAILED", "UNVERIFIED", "REGRESSED", "REJECTED", "EXPIRED")
_KINDS = ("Deployment", "StatefulSet")
_NAME = re.compile(r"[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?")
_CONTAINER = re.compile(r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?")
_LEFT_OUT = {
    "autoscaler": "its autoscaler counts copies in percent of the request",
    "vpa": "the Vertical Pod Autoscaler sets its request",
    "operator": "another program in the cluster manages it and would put the request back",
    "on_delete": "its pods only change when somebody deletes them",
    "paused": "its updates are paused",
}


@dataclass(frozen=True)
class CheaperApp:
    """One container of an app, as the agent reported it: CPU in cores, memory in MiB. `saves` is over all copies."""

    namespace: str
    kind: str
    name: str
    container: str
    pod_name: str
    copies: int
    measured_seconds: int
    asked: dict[str, float]
    used: dict[str, float]
    lower_to: dict[str, float]
    saves: dict[str, float]

    @property
    def numbers(self) -> str:
        """As kubectl takes them: "cpu=100m,memory=256Mi"."""
        return ",".join(f"{r}={round(v * 1000)}m" if r == "cpu" else f"{r}={round(v)}Mi" for r, v in self.lower_to.items())

    def saves_a_month(self, pricing: dict[str, Any]) -> float:
        return round(self.saves.get("cpu", 0) * pricing["cpu_core_usd"] + self.saves.get("memory", 0) / 1024 * pricing["mem_gb_usd"], 2)


def _whole(value: Any, low: int) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and low <= value < 10**9 else None


def _app(entry: Any) -> Optional[CheaperApp]:
    """An entry of the report, or None when it isn't one that makes sense: what it says ends up in a command."""
    if not isinstance(entry, dict):
        return None
    texts = {field: entry.get(field) for field in ("namespace", "kind", "name", "container", "pod_name")}
    if not all(isinstance(v, str) for v in texts.values()) or texts["kind"] not in _KINDS:
        return None
    if not all(_NAME.fullmatch(texts[f]) for f in ("namespace", "name", "pod_name")) or not _CONTAINER.fullmatch(texts["container"]):
        return None
    copies, measured = _whole(entry.get("copies"), 1), _whole(entry.get("measured_seconds"), 1)
    asked, used, lower, saves = (reported_amounts(entry, group) for group in ("asked", "used", "lower_to", "saves"))
    if copies is None or measured is None or not lower or not asked.keys() == used.keys() == lower.keys() == saves.keys():
        return None
    if not all(used[r] < lower[r] < asked[r] and saves[r] > 0 for r in lower) or round(lower.get("cpu", 1) * 1000) < 1 or round(lower.get("memory", 1)) < 1:
        return None
    return CheaperApp(**texts, copies=copies, measured_seconds=measured, asked=asked, used=used, lower_to=lower, saves=saves)


def _telemetry(cluster: ClusterDB) -> dict[str, Any]:
    try:
        telemetry = json.loads(cluster.raw_telemetry_json or "{}")
    except ValueError:
        return {}
    return telemetry if isinstance(telemetry, dict) else {}


def _apps_in(reported: dict[str, Any]) -> list[CheaperApp]:
    listed = reported.get("apps")
    return [app for app in map(_app, listed[:MAX_APPS] if isinstance(listed, list) else []) if app]


def _why_unknown(cluster: ClusterDB, telemetry: dict[str, Any], now: datetime) -> Optional[str]:
    """Why no app of this cluster can be named now, or None."""
    if is_direct_cluster(cluster):
        return "It is connected with a kubeconfig. Only the agent measures what each app uses."
    pushed = parse_utc_datetime(cluster.last_telemetry_pushed_at)
    if pushed is None:
        return "It hasn't reported yet."
    if now - pushed >= SILENT_AFTER or cluster.overall_status in NO_DATA_NOW:
        return "It doesn't report now, so what its apps ask for may have changed."
    reported = telemetry.get("cheaper_requests")
    if not isinstance(reported, dict):
        return f"Its agent is {str(telemetry.get('agent_version') or 'an older version')[:32]}. From {MIN_CHEAPER_VERSION} on, the agent names the apps."
    return {
        "no_metrics": "Nothing in it measures what apps use. Install metrics-server there.",
        "not_allowed": "Its agent isn't allowed to read autoscalers, so lowering a request could start more copies. Upgrade the agent's "
        "Helm release to this version's chart, or let its service account list them.",
        "unreadable": "Its agent couldn't read the apps and their autoscalers. The agent's log says why.",
    }.get(str(reported.get("why") or ""))


def _measured(reported: dict[str, Any]) -> tuple[int, int]:
    """For how long the agent has measured, and for how long it must before it names an app."""
    return _whole(reported.get("longest_seconds"), 0) or 0, _whole(reported.get("needs_seconds"), 1) or 24 * 3600


def _still_open(reported: dict[str, Any]) -> list[str]:
    """What a report that names apps can't say yet, or leaves out."""
    notes = []
    longest, needs = _measured(reported)
    measuring = _whole(reported.get("measuring"), 0) or 0
    if longest < needs:
        so_far = f"Its agent has measured for {time_text(longest)} so far" if longest >= 60 else "Its agent has just begun to measure"
        notes.append(f"{so_far}. An app is named once it was measured for {time_text(needs)}.")
    elif measuring:
        notes.append(f"{measuring} more {'app looks' if measuring == 1 else 'apps look'} like it, but {'was' if measuring == 1 else 'were'} measured for less than {time_text(needs)}.")
    listed = reported.get("left_out")
    for why, text in _LEFT_OUT.items():
        apps = [
            f"{str(a.get('namespace'))[:63]}/{str(a.get('name'))[:253]}"
            for a in (listed[:20] if isinstance(listed, list) else []) if isinstance(a, dict) and a.get("why") == why
        ]
        if apps:
            notes.append(f"Left out, because {text}: {', '.join(apps)}.")
    return notes


def _fixes_of(db: Session, cluster_ids: Iterable[str], now: datetime) -> list[RemediationActionDB]:
    """The open fixes of these clusters, and the cost fixes that ended lately; the newest first."""
    rows = (
        db.query(RemediationActionDB)
        .filter(RemediationActionDB.cluster_id.in_(list(cluster_ids)), RemediationActionDB.status.in_(_OPEN + _ENDED), RemediationActionDB.queued_at >= now - timedelta(days=30))
        .order_by(RemediationActionDB.queued_at.desc())
    )
    since = now - REMEMBER_ENDED
    return [
        a for a in rows
        if a.status in _OPEN or (a.cost_facts and (ended := parse_utc_datetime(a.completed_at)) is not None and ended >= since)
    ]


def _fix_for(app: CheaperApp, cluster_id: str, fixes: list[RemediationActionDB]) -> Optional[RemediationActionDB]:
    """The app's open fix, of whatever kind, else its last cost fix."""
    its = [
        a for a in fixes
        if a.cluster_id == cluster_id and namespace_of(a.namespace) == app.namespace
        and same_target(ACTION, a.pod_name, app.pod_name, owner_of(a), (app.kind, app.name))
        # A fix of another container of the pod says nothing about this one once it ended.
        and (a.status in _OPEN or str(a.target_size or "").split(":")[0] == app.container)
    ]
    return next((a for a in its if a.status in _OPEN), its[0] if its else None)


def apps_to_lower(db: Session, clusters: list[ClusterDB], rates: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """The apps of these clusters that ask for too much, the most expensive first, and what isn't known for which cluster.
    `checked` counts the clusters whose apps could be looked at."""
    now, rows, notes, checked = datetime.now(timezone.utc), [], [], 0
    fixes = _fixes_of(db, [c.id for c in clusters], now) if clusters else []
    for cluster in clusters:
        if cluster.is_mock and not cluster.last_telemetry_pushed_at:
            continue  # demo data has no agent that measures
        telemetry = _telemetry(cluster)
        where = {"cluster_id": cluster.id, "cluster_name": cluster.name}
        unknown = _why_unknown(cluster, telemetry, now)
        if unknown:
            notes.append({**where, "texts": [unknown]})
            continue
        reported = telemetry["cheaper_requests"]
        if texts := _still_open(reported):
            notes.append({**where, "texts": texts})
        apps = _apps_in(reported)
        # An agent that hasn't measured for long enough has checked nothing yet.
        longest, needs = _measured(reported)
        checked += bool(apps) or longest >= needs
        pricing, pushed = pricing_of(cluster, telemetry, rates), parse_utc_datetime(cluster.last_telemetry_pushed_at)
        for app in apps:
            fix = _fix_for(app, cluster.id, fixes)
            ended = parse_utc_datetime(fix.completed_at) if fix else None
            rows.append({
                "id": f"{cluster.id}/{app.namespace}/{app.kind}/{app.name}/{app.container}", **where,
                "namespace": app.namespace, "kind": app.kind, "name": app.name, "container": app.container, "copies": app.copies,
                "measured_seconds": app.measured_seconds, "asked": app.asked, "used": app.used, "lower_to": app.lower_to,
                "monthly_saving_usd": app.saves_a_month(pricing),
                "cannot": agent_permission_block_reason(telemetry.get("permissions"), [app.namespace]),
                "fix": fix and {
                    "action_id": fix.id, "action_type": fix.action_type, "status": fix.status, "for_costs": bool(fix.cost_facts),
                    "open": fix.status in _OPEN, "rolled_back": bool(fix.rolled_back), "details": fix.verification_details,
                    "completed_at": fix.completed_at,
                    # Done since the last report, which still has the old request.
                    "newer_than_report": bool(ended and pushed and ended >= pushed),
                },
            })
    rows.sort(key=lambda r: (-r["monthly_saving_usd"], r["id"]))
    return {"apps": rows, "apps_notes": notes, "apps_checked": checked}


def propose_lower_request(
    db: Session,
    *,
    user: UserDB,
    cluster_id: str,
    namespace: str,
    kind: str,
    name: str,
    container: str,
    client_ip: Optional[str] = None,
    broadcast_fn: Optional[Callable[[dict[str, Any]], None]] = None,
) -> dict[str, Any]:
    """Puts the request the agent measured as enough on the Approvals page. 409 and why when it can't be."""
    cluster = scoped_query(db, ClusterDB, user).filter(ClusterDB.id == cluster_id).first()
    if cluster is None:
        raise HTTPException(status_code=404, detail="Cluster not found.")
    telemetry = _telemetry(cluster)
    unknown = _why_unknown(cluster, telemetry, datetime.now(timezone.utc))
    if unknown:
        raise HTTPException(status_code=409, detail=f"Nothing was proposed for cluster {cluster.name}. {unknown}")
    wanted = (namespace, kind, name, container)
    app = next((a for a in _apps_in(telemetry["cheaper_requests"]) if (a.namespace, a.kind, a.name, a.container) == wanted), None)
    if app is None:
        raise HTTPException(status_code=409, detail="The cluster's last report doesn't say any more that this app asks for too much. Nothing was proposed.")
    owner = (app.kind, app.name)
    if has_a_problem(db, cluster.id, app.namespace, app.pod_name, owner):
        raise HTTPException(status_code=409, detail="This app has an open incident. Solve that first, then lower what it asks for.")

    rates, _source = get_cached_org_provider_rates(user.org_id)  # the page's prices, without asking a cloud provider again
    saving = app.saves_a_month(pricing_of(cluster, telemetry, rates))
    target = f"{app.container}:{app.numbers}"
    result = evaluate_and_queue_remediation(
        db=db,
        cluster_id=cluster.id,
        org_id=cluster.org_id,
        pod_name=app.pod_name,
        namespace=app.namespace,
        action_type=ACTION,
        reason=(
            f"To lower costs: in the {time_text(app.measured_seconds)} it was measured, container '{app.container}' used at most {amounts_text(app.used)} "
            f"of the {amounts_text(app.asked)} that each copy asks for. Estimated saving: ${saving:,.2f} a month, once the cluster needs fewer or smaller nodes."
        ),
        respect_ai_toggle=False,
        initiated_by="human",
        target_revision=target_revision_for(ACTION, app.namespace, app.pod_name, None, stored_revisions(cluster), owner_kind=app.kind, owner_name=app.name),
        owner=owner,
        target_size=target,
        planned_command=f"kubectl set resources {app.kind.lower()}/{app.name} -n {app.namespace} -c {app.container} --requests={app.numbers}",
        cost_facts={"asked": app.asked, "used": app.used, "lower_to": app.lower_to, "measured_seconds": app.measured_seconds, "monthly_saving_usd": saving},
    )
    status, action_id = result.get("status"), result.get("action_id")
    refused = result.get("reason") if action_id is None else None
    if result.get("deduplicated"):
        other = db.query(RemediationActionDB).filter(RemediationActionDB.id == action_id).first()
        if other is None or other.target_size != target or not other.cost_facts:
            refused = f"Another fix of this app isn't finished yet: {fix_name(other.action_type if other else None)}. See the Approvals page."
    db.commit()
    record_audit_event(
        db, action="REMEDIATION_REQUEST", org_id=user.org_id, actor_id=user.id, actor_email=user.email, target=f"{cluster.id}/{app.pod_name}",
        result="BLOCKED_BY_POLICY" if refused else status, ip_address=client_ip, details=f"action={ACTION}, from=costs, to={target}",
    )
    if refused:
        raise HTTPException(status_code=409, detail=refused)
    if broadcast_fn and not result.get("deduplicated"):
        broadcast_fn({
            "event": "REMEDIATION_PENDING_APPROVAL", "org_id": cluster.org_id, "cluster_id": cluster.id, "action_id": action_id,
            "pod_name": app.pod_name, "namespace": app.namespace, "action": ACTION, "timestamp": datetime.now(timezone.utc).isoformat(),
        })
    return {"action_id": action_id, "status": status}
