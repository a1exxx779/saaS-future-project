"""24-hour timeseries telemetry trends (real snapshots with baseline fallback) and DB purge."""

import json
import logging
import math
from datetime import timedelta
from typing import Any, Dict, Optional

from app.core.time_utils import format_utc_iso, parse_utc_datetime, utc_now
from app.db.models import ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB, TelemetrySnapshotDB

logger = logging.getLogger("metrics_trend")


def generate_24h_metrics_trend(cluster_id: str, db=None) -> Dict[str, Any]:
    """Builds 24-hour timeseries CPU, Memory, and Pod trend points from stored TelemetrySnapshotDB history.

    Falls back to a deterministic diurnal baseline only when no DB session or snapshots exist yet.
    """
    now = utc_now()
    cutoff_dt = now - timedelta(hours=24)

    if db is not None:
        try:
            snapshots = (
                db.query(TelemetrySnapshotDB)
                .filter(TelemetrySnapshotDB.cluster_id == cluster_id, TelemetrySnapshotDB.ts >= cutoff_dt)
                .order_by(TelemetrySnapshotDB.ts.asc())
                .all()
            )
            if snapshots:
                points = []
                for snap in snapshots[-96:]:
                    try:
                        dt = parse_utc_datetime(snap.ts)
                        label = dt.strftime("%H:%M") if dt else str(snap.ts)[:16]
                    except Exception:
                        label = str(snap.ts)[:16]
                    cpu_pct = round(min(100.0, max(0.0, float(snap.cpu_used or 0.0))), 1)
                    mem_pct = round(min(100.0, max(0.0, float(snap.mem_used or 0.0))), 1)
                    points.append(
                        {
                            "timestamp": label,
                            "ts": format_utc_iso(snap.ts),
                            "cpu_usage_pct": cpu_pct,
                            "memory_usage_pct": mem_pct,
                            "cpu_cores": round(cpu_pct * 0.04, 2),
                            "memory_mb": round(mem_pct * 40.0, 1),
                            "active_pods": int(snap.pods_total or 0),
                            "issues_count": int(snap.issues_count or 0),
                            "nodes": int(snap.nodes or 0),
                        }
                    )
                return {
                    "period": "24h",
                    "cluster_id": cluster_id,
                    "source": "telemetry_snapshots",
                    "points": points,
                    "data": points,
                }
        except Exception as exc:
            logger.warning(f"Failed loading TelemetrySnapshotDB for {cluster_id}: {exc}")

    points = []
    base_cpu = 38.0
    base_ram = 52.0
    active_pods_base = 24

    if db is not None:
        try:
            cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
            if cluster and cluster.raw_telemetry_json:
                t = json.loads(cluster.raw_telemetry_json)
                nodes = (t.get("nodes") or [])
                if nodes and isinstance(nodes, list):
                    cpu_vals = [float(n.get("cpu_usage_percent", 35)) for n in nodes if "cpu_usage_percent" in n]
                    ram_vals = [float(n.get("memory_usage_percent", 50)) for n in nodes if "memory_usage_percent" in n]
                    if cpu_vals:
                        base_cpu = sum(cpu_vals) / len(cpu_vals)
                    if ram_vals:
                        base_ram = sum(ram_vals) / len(ram_vals)
                if cluster.total_pods:
                    active_pods_base = cluster.total_pods
        except Exception as exc:
            logger.warning("Failed to parse cluster telemetry for baseline metrics: %s", exc)

    for i in range(24, 0, -1):
        ts = now - timedelta(hours=i)
        diurnal_factor = math.sin((ts.hour - 8) * math.pi / 12)
        calc_cpu = base_cpu + (diurnal_factor * 12.0)
        calc_ram = base_ram + (diurnal_factor * 8.0)
        calc_pods = max(1, int(active_pods_base + (diurnal_factor * 3.0)))

        final_cpu = round(min(100.0, max(2.0, calc_cpu)), 1)
        final_ram = round(min(100.0, max(5.0, calc_ram)), 1)

        points.append(
            {
                "timestamp": ts.strftime("%H:00"),
                "cpu_usage_pct": final_cpu,
                "memory_usage_pct": final_ram,
                "cpu_cores": round(final_cpu * 0.04, 2),
                "memory_mb": round(final_ram * 40.0, 1),
                "active_pods": calc_pods,
            }
        )

    return {
        "period": "24h",
        "cluster_id": cluster_id,
        "source": "baseline_fallback",
        "points": points,
        "data": points,
    }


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
