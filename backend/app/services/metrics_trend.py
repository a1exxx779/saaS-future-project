"""24-hour CPU, memory and pod history from stored telemetry snapshots, and the retention purge."""

import logging
from datetime import timedelta
from typing import Any, Dict, Optional

from app.core.time_utils import format_utc_iso, parse_utc_datetime, utc_now
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB, TelemetrySnapshotDB

logger = logging.getLogger("metrics_trend")


def _pct(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(min(100.0, max(0.0, float(value))), 1)


def generate_24h_metrics_trend(cluster_id: str, db=None) -> Dict[str, Any]:
    """The last 24 hours of the cluster's telemetry snapshots (at most 96 points).

    CPU and memory are the share of requests the pods used, None for a snapshot whose usage wasn't measured (no
    metrics-server). Without snapshots there are no points (`source` "none"): no history is invented.
    """
    now = utc_now()
    cutoff_dt = now - timedelta(hours=24)
    empty = {"period": "24h", "cluster_id": cluster_id, "source": "none", "points": [], "data": []}
    if db is None:
        return empty
    try:
        snapshots = (
            db.query(TelemetrySnapshotDB)
            .filter(TelemetrySnapshotDB.cluster_id == cluster_id, TelemetrySnapshotDB.ts >= cutoff_dt)
            .order_by(TelemetrySnapshotDB.ts.asc())
            .all()
        )
    except Exception as exc:
        logger.warning("Failed loading TelemetrySnapshotDB for %s: %s", cluster_id, exc)
        return empty
    if not snapshots:
        return empty
    points = []
    for snap in snapshots[-96:]:
        try:
            dt = parse_utc_datetime(snap.ts)
            label = dt.strftime("%H:%M") if dt else str(snap.ts)[:16]
        except Exception:
            label = str(snap.ts)[:16]
        points.append(
            {
                "timestamp": label,
                "ts": format_utc_iso(snap.ts),
                "cpu_usage_pct": _pct(snap.cpu_used),
                "memory_usage_pct": _pct(snap.mem_used),
                "active_pods": int(snap.pods_total or 0),
                "issues_count": int(snap.issues_count or 0),
                "nodes": int(snap.nodes or 0),
            }
        )
    return {"period": "24h", "cluster_id": cluster_id, "source": "telemetry_snapshots", "points": points, "data": points}


def purge_expired_metrics(db, retention_days: int = 7, org_id: Optional[str] = None) -> int:
    """Purges expired telemetry snapshots, incident events, resolved incidents, and completed actions.

    When org_id is supplied (tenant-triggered manual purge), deletions are strictly scoped to
    that organization's records and owned clusters.
    """
    safe_days = max(1, min(int(retention_days), 3650))
    cutoff = utc_now() - timedelta(days=safe_days)
    logger.info(f"Purging telemetry snapshots, incident events, and logs older than {cutoff.isoformat()} (org_id={org_id or 'ALL'})")

    purged_total = 0
    try:
        if org_id:
            org_cluster_ids = [r[0] for r in db.query(ClusterDB.id).filter(ClusterDB.org_id == org_id).all()]
            snap_filter = (
                (TelemetrySnapshotDB.org_id == org_id) | (TelemetrySnapshotDB.cluster_id.in_(org_cluster_ids))
                if org_cluster_ids
                else (TelemetrySnapshotDB.org_id == org_id)
            )
            purged_snapshots = (
                db.query(TelemetrySnapshotDB)
                .filter(TelemetrySnapshotDB.ts < cutoff, snap_filter)
                .delete(synchronize_session=False)
            )

            org_inc_filter = (
                (IncidentDB.org_id == org_id) | (IncidentDB.cluster_id.in_(org_cluster_ids))
                if org_cluster_ids
                else (IncidentDB.org_id == org_id)
            )
            org_incident_ids = [r[0] for r in db.query(IncidentDB.id).filter(org_inc_filter).all()]
            expired_resolved_inc_ids = [
                r[0]
                for r in db.query(IncidentDB.id)
                .filter(IncidentDB.status == "RESOLVED", IncidentDB.resolved_at < cutoff, org_inc_filter)
                .all()
            ]
            ev_filter = (
                (IncidentEventDB.org_id == org_id) | (IncidentEventDB.incident_id.in_(org_incident_ids))
                if org_incident_ids
                else (IncidentEventDB.org_id == org_id)
            )
            purged_events = (
                db.query(IncidentEventDB)
                .filter(IncidentEventDB.ts < cutoff, ev_filter)
                .delete(synchronize_session=False)
            )
            if expired_resolved_inc_ids:
                purged_events += (
                    db.query(IncidentEventDB)
                    .filter(IncidentEventDB.incident_id.in_(expired_resolved_inc_ids))
                    .delete(synchronize_session=False)
                )
            purged_incidents = (
                db.query(IncidentDB)
                .filter(
                    IncidentDB.status == "RESOLVED",
                    IncidentDB.resolved_at < cutoff,
                    org_inc_filter,
                )
                .delete(synchronize_session=False)
            )
            act_filter = (
                (RemediationActionDB.org_id == org_id) | (RemediationActionDB.cluster_id.in_(org_cluster_ids))
                if org_cluster_ids
                else (RemediationActionDB.org_id == org_id)
            )
            purged_actions = (
                db.query(RemediationActionDB)
                .filter(
                    RemediationActionDB.status.in_(["COMPLETED", "FAILED", "REJECTED", "UNVERIFIED", "REGRESSED"]),
                    (RemediationActionDB.completed_at < cutoff) | (RemediationActionDB.queued_at < cutoff),
                    act_filter,
                )
                .delete(synchronize_session=False)
            )
        else:
            purged_snapshots = (
                db.query(TelemetrySnapshotDB)
                .filter(TelemetrySnapshotDB.ts < cutoff)
                .delete(synchronize_session=False)
            )
            expired_resolved_inc_ids = [
                r[0]
                for r in db.query(IncidentDB.id)
                .filter(IncidentDB.status == "RESOLVED", IncidentDB.resolved_at < cutoff)
                .all()
            ]
            purged_events = (
                db.query(IncidentEventDB)
                .filter(IncidentEventDB.ts < cutoff)
                .delete(synchronize_session=False)
            )
            if expired_resolved_inc_ids:
                purged_events += (
                    db.query(IncidentEventDB)
                    .filter(IncidentEventDB.incident_id.in_(expired_resolved_inc_ids))
                    .delete(synchronize_session=False)
                )
            purged_incidents = (
                db.query(IncidentDB)
                .filter(
                    IncidentDB.status == "RESOLVED",
                    IncidentDB.resolved_at < cutoff,
                )
                .delete(synchronize_session=False)
            )
            purged_actions = (
                db.query(RemediationActionDB)
                .filter(
                    RemediationActionDB.status.in_(["COMPLETED", "FAILED", "REJECTED", "UNVERIFIED", "REGRESSED"]),
                    (RemediationActionDB.completed_at < cutoff) | (RemediationActionDB.queued_at < cutoff),
                )
                .delete(synchronize_session=False)
            )
        db.commit()
        purged_total = (
            (purged_snapshots or 0)
            + (purged_events or 0)
            + (purged_incidents or 0)
            + (purged_actions or 0)
        )
    except Exception as e:
        logger.error(f"Error purging expired metrics from DB: {e}")
        db.rollback()

    return purged_total
