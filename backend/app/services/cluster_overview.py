"""A cluster from its stored telemetry: the summary GET /clusters and the live events carry, and the full overview
GET /clusters/{id} returns when the cluster is opened."""

import logging
from collections.abc import Collection
from datetime import datetime, timezone
from typing import Any, Optional

from app.core.time_utils import format_utc_display, parse_utc_datetime
from app.db.models import ClusterDB
from app.models.schemas import (
    ClusterOverview,
    ClusterSummary,
    NamespaceUsage,
    NodeStatus,
    PodIssue,
    TopIssue,
    WorkloadSummary,
    WorstIssue,
)
from app.services.fix_planner import attach_fix_plan
from app.services.report_rhythm import usual_gap

logger = logging.getLogger(__name__)

# The lists in a report, and what each entry is read as (None: kept as sent).
_REPORT_LISTS: dict[str, Any] = {
    "nodes": NodeStatus,
    "issues": PodIssue,
    "namespaces": NamespaceUsage,
    "workloads": WorkloadSummary,
    "deployments": None,
    "configmaps": None,
    "security_findings": None,
    "pvcs": None,
}
# What a summary is made from: the failing pods, and the deployments that decide their fix.
SUMMARY_LISTS = ("issues", "deployments")

# The failures that make a pod's incident critical, and with it the cluster it runs in.
CRITICAL_STATUSES = ("CrashLoopBackOff", "OOMKilled")
# The pod shown for a cluster whose agent is silent.
SILENT_AGENT_POD = ("zelqora-agent", "outbound-daemon")
# Error text can be pages long, and the list repeats it for every cluster. The cluster's window shows it whole.
_TEXT_MAX = 400
_NOT_CHECKED_MAX = 10


def overview_from_telemetry(
    c: ClusterDB, telemetry: dict[str, Any], token_pfx: Optional[str], lists: Optional[Collection[str]] = None
) -> ClusterOverview:
    """The cluster's overview from its stored telemetry; with `lists`, only those lists of the report are read."""
    read = {
        name: [model(**entry) if model else entry for entry in (telemetry.get(name) or []) if isinstance(entry, dict)]
        for name, model in _REPORT_LISTS.items()
        if lists is None or name in lists
    }
    if lists is None:
        reasons = telemetry.get("not_checked")
        read["not_checked"] = [_short(r) for r in reasons if isinstance(r, str)][:_NOT_CHECKED_MAX] if isinstance(reasons, list) else []
    return with_critical_count(ClusterOverview(
        cluster_id=c.id,
        name=c.name,
        provider=c.provider,
        overall_status=c.overall_status,
        total_nodes=c.total_nodes,
        ready_nodes=c.ready_nodes,
        total_pods=c.total_pods,
        problematic_pods_count=c.problematic_pods_count,
        last_checked_at=format_utc_display(c.last_telemetry_pushed_at) or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        agent_version=telemetry.get("agent_version"),
        token_prefix=token_pfx,
        is_mock=c.is_mock,
        connection_mode=c.connection_mode,
        report_every_seconds=None if c.is_mock else usual_gap(telemetry),
        **read,
    ))


def with_critical_count(overview: ClusterOverview) -> ClusterOverview:
    """Counts the failing pods that are critical by themselves: a cluster is as bad as its worst problem."""
    overview.critical_pods_count = sum(1 for issue in overview.issues if issue.status in CRITICAL_STATUSES)
    return overview


def show_silent_agent(c: ClusterDB, overview: ClusterOverview) -> ClusterOverview:
    """Marks an agent cluster that hasn't reported for more than 45 s, and puts that before its failing pods.

    Shown in the response only: the poller stores the status (and alerts once it changes). Storing it here could
    replace a push that arrived while the page loaded, and would make the poller see no change, so the Offline alert
    was never sent."""
    if c.is_mock or not (c.connection_mode == "agent-push" or c.kubeconfig_content == "agent-push") or not c.last_telemetry_pushed_at:
        return overview
    try:
        pushed = parse_utc_datetime(c.last_telemetry_pushed_at)
        if pushed is None:
            raise ValueError("Empty last_telemetry_pushed_at")
        age_sec = (datetime.now(timezone.utc) - pushed).total_seconds()
        if age_sec > 45:
            offline = age_sec >= 90
            namespace, pod_name = SILENT_AGENT_POD
            overview.overall_status = "Offline" if offline else "Warning"
            overview.issues.insert(0, PodIssue(
                namespace=namespace,
                pod_name=pod_name,
                status="Offline" if offline else "HeartbeatLost",
                reason="Cluster Dormant" if offline else "Agent Disconnected",
                message=f"No telemetry received for {int(age_sec)}s. Environment is dormant or agent.py is stopped.",
                restart_count=0,
            ))
            if not offline:
                overview.problematic_pods_count = max(overview.problematic_pods_count, 1)
    except Exception as exc:
        logger.warning("Cluster overview enrichment failed: %s", exc)
    return overview


def _short(text: Any) -> Any:
    return text[: _TEXT_MAX - 1] + "…" if isinstance(text, str) and len(text) > _TEXT_MAX else text


def top_issue(overview: ClusterOverview) -> Optional[TopIssue]:
    """The failing pod a cluster's card shows and its Heal button acts on: the first one with an automatic fix, or the
    first one. A silent agent comes before both, since no fix reaches it."""
    if not overview.issues:
        return None
    shown = overview.issues[0]
    attach_fix_plan(shown, overview.deployments)
    if (shown.namespace, shown.pod_name) != SILENT_AGENT_POD and not shown.fix_plan["automatic"]:
        shown = next((i for i in overview.issues[1:] if attach_fix_plan(i, overview.deployments)["automatic"]), shown)
    return TopIssue(
        pod_name=shown.pod_name,
        namespace=shown.namespace,
        status=shown.status,
        restart_count=shown.restart_count,
        last_reason=_short(shown.last_reason),
        fix_plan={key: _short(value) for key, value in shown.fix_plan.items()},
        restart_impact=shown.restart_impact,
        runbook_proposal=shown.runbook_proposal,
    )


def worst_issue(overview: ClusterOverview, top: Optional[TopIssue]) -> Optional[WorstIssue]:
    """What makes a cluster critical, when `top` is a milder failure; None when `top` says it, or nothing is critical."""
    if not top or top.status in CRITICAL_STATUSES:
        return None
    worst = next((i for i in overview.issues if i.status in CRITICAL_STATUSES), None)
    return WorstIssue(pod_name=worst.pod_name, namespace=worst.namespace, status=worst.status) if worst else None


def summarize(overview: ClusterOverview) -> ClusterSummary:
    """What the cluster list shows of a cluster."""
    with_critical_count(overview)
    fields = {name: getattr(overview, name) for name in ClusterSummary.model_fields if name not in ("top_issue", "worst_issue")}
    top = top_issue(overview)
    return ClusterSummary(**fields, top_issue=top, worst_issue=worst_issue(overview, top))


def live_cluster_data(overview: ClusterOverview) -> dict[str, Any]:
    """The cluster in a live event: as GET /clusters lists it, so never with an agent token."""
    return summarize(overview).model_dump(mode="json")
