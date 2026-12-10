"""24-hour CPU, memory and pod history from stored telemetry snapshots, and the retention purge."""

import logging
import os
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from app.core.time_utils import format_utc_iso, parse_utc_datetime, utc_now
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB, TelemetrySnapshotDB
from app.db.snapshot_partitions import drop_expired_partitions

logger = logging.getLogger("metrics_trend")

# A cluster's history gets at most one snapshot this often (v4 item 17, part A). Agents push every 15 s; the cluster
# row keeps every push, the history needs far fewer rows. 0 records every push.
TELEMETRY_SNAPSHOT_INTERVAL_SECONDS = 60
# The 24h chart: 96 points of 15 minutes each.
TREND_POINTS = 96
TREND_BUCKET = timedelta(hours=24) / TREND_POINTS


def snapshot_interval_seconds() -> int:
    raw = os.getenv("TELEMETRY_SNAPSHOT_INTERVAL_SECONDS", "").strip()
    if not raw:
        return TELEMETRY_SNAPSHOT_INTERVAL_SECONDS
    try:
        value = int(raw)
    except ValueError:
        logger.warning("TELEMETRY_SNAPSHOT_INTERVAL_SECONDS=%r is not a whole number; using %d", raw, TELEMETRY_SNAPSHOT_INTERVAL_SECONDS)
        return TELEMETRY_SNAPSHOT_INTERVAL_SECONDS
    if value < 0:
        logger.warning("TELEMETRY_SNAPSHOT_INTERVAL_SECONDS=%r can't be negative; using %d", raw, TELEMETRY_SNAPSHOT_INTERVAL_SECONDS)
        return TELEMETRY_SNAPSHOT_INTERVAL_SECONDS
    return value


def snapshot_due(db, cluster_id: str, now: datetime) -> bool:
    """True when the cluster has no snapshot in the last TELEMETRY_SNAPSHOT_INTERVAL_SECONDS, so this push is recorded
    in its history."""
    interval = snapshot_interval_seconds()
    if interval == 0:
        return True
    since = now - timedelta(seconds=interval)
    recent = (
        db.query(TelemetrySnapshotDB.id)
        .filter(TelemetrySnapshotDB.cluster_id == cluster_id, TelemetrySnapshotDB.ts > since)
        .first()
    )
    return recent is None


def _average(values) -> Optional[float]:
    measured = [float(v) for v in values if v is not None]
    return sum(measured) / len(measured) if measured else None


def _pct(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(min(100.0, max(0.0, float(value))), 1)


def generate_24h_metrics_trend(cluster_id: str, db=None) -> Dict[str, Any]:
    """The last 24 hours of the cluster's telemetry snapshots, in at most 96 points of 15 minutes each.

    A point stands for the snapshots of its 15 minutes: CPU and memory are their average share of requests used (None
    when none of them was measured: no metrics-server), pods, issues and nodes those of the latest one, `ts` its time.
    A 15 minutes without snapshots has no point, and without snapshots there are no points (`source` "none"): no
    history is invented. (It used to keep the last 96 snapshots, which at one per push was the last 24 minutes.)
    """
    now = utc_now()
    cutoff_dt = now - timedelta(hours=24)
    empty = {"period": "24h", "cluster_id": cluster_id, "source": "none", "points": [], "data": []}
    if db is None:
        return empty
    try:
        snapshots = (
            db.query(
                TelemetrySnapshotDB.ts,
                TelemetrySnapshotDB.cpu_used,
                TelemetrySnapshotDB.mem_used,
                TelemetrySnapshotDB.pods_total,
                TelemetrySnapshotDB.issues_count,
                TelemetrySnapshotDB.nodes,
            )
            .filter(TelemetrySnapshotDB.cluster_id == cluster_id, TelemetrySnapshotDB.ts >= cutoff_dt)
            .order_by(TelemetrySnapshotDB.ts.asc())
            .all()
        )
    except Exception as exc:
        logger.warning("Failed loading TelemetrySnapshotDB for %s: %s", cluster_id, exc)
        return empty
    if not snapshots:
        return empty
    buckets: Dict[int, list] = {}
    for snap in snapshots:
        dt = parse_utc_datetime(snap.ts)
        if dt is None:
            continue
        index = min(TREND_POINTS - 1, max(0, int((dt - cutoff_dt) / TREND_BUCKET)))
        buckets.setdefault(index, []).append((dt, snap))
    points = []
    for index in sorted(buckets):
        group = buckets[index]
        dt, latest = group[-1]
        points.append(
            {
                "timestamp": dt.strftime("%H:%M"),
                "ts": format_utc_iso(dt),
                "cpu_usage_pct": _pct(_average(s.cpu_used for _, s in group)),
                "memory_usage_pct": _pct(_average(s.mem_used for _, s in group)),
                "active_pods": int(latest.pods_total or 0),
                "issues_count": int(latest.issues_count or 0),
                "nodes": int(latest.nodes or 0),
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
            # PostgreSQL: whole days are dropped, then committed at once so the table's lock isn't held while the
            # rest is purged. What is left older than the cutoff (part of a day, the default partition) is deleted.
            purged_partition_rows = drop_expired_partitions(db.connection(), cutoff)
            db.commit()
            purged_snapshots = purged_partition_rows + (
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
