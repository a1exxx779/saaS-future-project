"""A cluster's overview from its stored telemetry: what GET /clusters returns and what each push sends to open
dashboards, so that both show the same."""

from datetime import datetime, timezone
from typing import Any, Optional

from app.core.time_utils import format_utc_display
from app.db.models import ClusterDB
from app.models.schemas import ClusterOverview, NamespaceUsage, NodeStatus, PodIssue, WorkloadSummary


def overview_from_telemetry(c: ClusterDB, telemetry: dict[str, Any], token_pfx: Optional[str]) -> ClusterOverview:
    """Builds a ClusterOverview response DTO from stored JSON telemetry without dropping agent metadata."""
    return ClusterOverview(
        cluster_id=c.id,
        name=c.name,
        provider=c.provider,
        overall_status=c.overall_status,
        total_nodes=c.total_nodes,
        ready_nodes=c.ready_nodes,
        total_pods=c.total_pods,
        problematic_pods_count=c.problematic_pods_count,
        nodes=[NodeStatus(**n) for n in (telemetry.get("nodes") or []) if isinstance(n, dict)],
        issues=[PodIssue(**i) for i in (telemetry.get("issues") or []) if isinstance(i, dict)],
        namespaces=[NamespaceUsage(**ns) for ns in (telemetry.get("namespaces") or []) if isinstance(ns, dict)],
        workloads=[WorkloadSummary(**w) for w in (telemetry.get("workloads") or []) if isinstance(w, dict)],
        deployments=[d for d in (telemetry.get("deployments") or []) if isinstance(d, dict)],
        configmaps=[cm for cm in (telemetry.get("configmaps") or []) if isinstance(cm, dict)],
        security_findings=[sf for sf in (telemetry.get("security_findings") or []) if isinstance(sf, dict)],
        pvcs=[p for p in (telemetry.get("pvcs") or []) if isinstance(p, dict)],
        last_checked_at=format_utc_display(c.last_telemetry_pushed_at) or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        agent_version=telemetry.get("agent_version"),
        token_prefix=token_pfx,
        is_mock=c.is_mock,
        connection_mode=c.connection_mode,
    )
