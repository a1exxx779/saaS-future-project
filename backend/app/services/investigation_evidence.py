"""What the AI investigation reads in a live cluster (v4 item 21): its stored telemetry, change history, incidents and
fixes, and the organization's Loki and Prometheus. Read-only, and always filtered by the organization and cluster the
server chose, never by the model."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.agent.push_agent import infer_deployment_name
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB
from app.services.ai_gateway import is_investigation_enabled
from app.services.ai_investigation import Change, Lookups, PastFix, PastIncident, UsageTrend, is_pod_of
from app.services.incidents import namespace_of
from app.services.observability_context_service import connected_observability, pod_usage_trend, search_pod_logs

logger = logging.getLogger("ai_investigation")

HISTORY_DAYS = 30
_MAX_CHANGES = 100
_MAX_HISTORY = 200

# One push or scan can report many failing pods, and they are diagnosed one after another: these keep the customer's AI
# cost, and the wait for other clusters' jobs, bounded. The pods over the budget get the one-shot diagnosis.
MAX_INVESTIGATIONS_PER_RUN = 3
MAX_SECONDS_PER_RUN = 60.0


class ClusterEvidence:
    """`ai_investigation.EvidenceSource` over the database and the organization's log and metrics stores."""

    def __init__(self, db: Session, *, org_id: str, cluster: ClusterDB):
        self._db = db
        self._org_id = org_id
        self._cluster_id = str(cluster.id)
        self.telemetry: dict[str, Any] = _telemetry_of(cluster)
        connected = connected_observability(org_id)
        self.has_logs = connected["loki"]
        self.has_usage = connected["prometheus"]

    def changes(self, hours: int) -> list[Change]:
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        rows = (
            self._db.query(IncidentEventDB)
            .filter(
                IncidentEventDB.org_id == self._org_id,
                IncidentEventDB.cluster_id == self._cluster_id,
                IncidentEventDB.event_type == "CHANGE_TRACKED",
                IncidentEventDB.ts >= since,
            )
            .order_by(IncidentEventDB.ts.desc())
            .limit(_MAX_CHANGES)
            .all()
        )
        return [Change(r.ts, namespace_of(r.namespace), r.pod_name or "", r.details or "") for r in rows]

    def incidents(self, namespace: str, workload: str) -> list[PastIncident]:
        rows = (
            self._db.query(IncidentDB)
            .filter(
                IncidentDB.org_id == self._org_id,
                IncidentDB.cluster_id == self._cluster_id,
                IncidentDB.pod_name.startswith(workload, autoescape=True),
                IncidentDB.created_at >= datetime.now(timezone.utc) - timedelta(days=HISTORY_DAYS),
            )
            .order_by(IncidentDB.created_at.desc())
            .limit(_MAX_HISTORY)
            .all()
        )
        return [
            PastIncident(r.created_at, r.issue_type or "", r.message or "", r.resolved_at)
            for r in rows
            if namespace_of(r.namespace) == namespace and is_pod_of(r.pod_name, workload)
        ]

    def fixes(self, namespace: str, workload: str) -> list[PastFix]:
        rows = (
            self._db.query(RemediationActionDB)
            .filter(
                RemediationActionDB.org_id == self._org_id,
                RemediationActionDB.cluster_id == self._cluster_id,
                RemediationActionDB.pod_name.startswith(workload, autoescape=True),
                RemediationActionDB.queued_at >= datetime.now(timezone.utc) - timedelta(days=HISTORY_DAYS),
            )
            .order_by(RemediationActionDB.queued_at.desc())
            .limit(_MAX_HISTORY)
            .all()
        )
        return [
            PastFix(r.queued_at, r.runbook_name or r.action_type, r.status or "", r.verification_details or "")
            for r in rows
            if namespace_of(r.namespace) == namespace and is_pod_of(r.pod_name, workload)
        ]

    async def logs(self, namespace: str, pod_name: str, minutes: int, contains: str) -> Optional[list[str]]:
        return await search_pod_logs(
            org_id=self._org_id, namespace=namespace, pod_name=pod_name, minutes=minutes, contains=contains
        )

    async def usage(self, namespace: str, pod_name: str, minutes: int) -> Optional[UsageTrend]:
        trend = await pod_usage_trend(org_id=self._org_id, namespace=namespace, pod_name=pod_name, minutes=minutes)
        if trend is None:
            return None
        limits = trend.get("memory_limit_mib") or []
        return UsageTrend(trend.get("memory_mib") or [], trend.get("cpu_cores") or [], limits[-1] if limits else None)


def _telemetry_of(cluster: ClusterDB) -> dict[str, Any]:
    try:
        telemetry = json.loads(cluster.raw_telemetry_json or "{}")
    except (ValueError, TypeError):
        return {}
    return telemetry if isinstance(telemetry, dict) else {}


class InvestigationBudget:
    """How much one analysis job or on-demand scan may investigate: a few failing workloads, once each."""

    def __init__(self, max_investigations: int = MAX_INVESTIGATIONS_PER_RUN, max_seconds: float = MAX_SECONDS_PER_RUN):
        self._max_investigations = max_investigations
        self._max_seconds = max_seconds
        self._started: dict[tuple[str, str], Lookups] = {}

    def lookups_for(
        self, db: Session, *, org_id: str, cluster: Optional[ClusterDB], namespace: str, pod_name: str
    ) -> Optional[Lookups]:
        """The lookups to diagnose this pod with, or None for a one-shot diagnosis: the organization didn't turn the
        investigation on, the budget is used up, or this pod's workload was investigated already."""
        if cluster is None or not is_investigation_enabled(org_id=org_id):
            return None
        workload = (namespace, infer_deployment_name(pod_name))
        if workload in self._started or len(self._started) >= self._max_investigations:
            return None
        if sum(done.seconds for done in self._started.values()) >= self._max_seconds:
            return None
        lookups = Lookups(ClusterEvidence(db, org_id=org_id, cluster=cluster), namespace, pod_name)
        self._started[workload] = lookups
        return lookups
