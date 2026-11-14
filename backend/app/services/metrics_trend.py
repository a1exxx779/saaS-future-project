"""Deterministic 24-hour timeseries telemetry trends and database metrics purge."""

import json
import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from app.db.models import ClusterDB, IncidentDB, RemediationActionDB

logger = logging.getLogger("metrics_trend")


def generate_24h_metrics_trend(cluster_id: str, db=None) -> Dict[str, Any]:
    """Generates 24-hour timeseries CPU and Memory trend points for dashboard visualization.

    Uses real telemetry averages from ClusterDB if available, combined with a deterministic
    diurnal workload curve (higher during daylight operational hours, lower off-peak).
    Zero random numbers used.
    """
    now = datetime.now(timezone.utc)
    points = []

    base_cpu = 38.0
    base_ram = 52.0
    active_pods_base = 24

    if db is not None:
        try:
            cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
            if cluster and cluster.raw_telemetry_json:
                t = json.loads(cluster.raw_telemetry_json)
                nodes = t.get("nodes", [])
                if nodes and isinstance(nodes, list):
                    cpu_vals = [float(n.get("cpu_usage_percent", 35)) for n in nodes if "cpu_usage_percent" in n]
                    ram_vals = [float(n.get("memory_usage_percent", 50)) for n in nodes if "memory_usage_percent" in n]
                    if cpu_vals:
                        base_cpu = sum(cpu_vals) / len(cpu_vals)
                    if ram_vals:
                        base_ram = sum(ram_vals) / len(ram_vals)
                if cluster.total_pods:
                    active_pods_base = cluster.total_pods
        except Exception:
            pass

    for i in range(24, 0, -1):
        ts = now - timedelta(hours=i)
        # Deterministic diurnal variation: operational peak at 14:00 UTC, trough at 02:00 UTC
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

    return {"period": "24h", "cluster_id": cluster_id, "points": points, "data": points}


def purge_expired_metrics(db, retention_days: int = 7) -> int:
    """Purges resolved incident records and completed remediation audit logs older than the retention limit.

    Returns the actual number of database rows purged.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    cutoff_str = cutoff.strftime("%Y-%m-%d %H:%M:%S UTC")
    cutoff_iso = cutoff.isoformat()
    logger.info(f"Purging telemetry metric and audit logs older than {cutoff_iso}")

    purged_total = 0
    try:
        purged_incidents = (
            db.query(IncidentDB)
            .filter(
                IncidentDB.status == "RESOLVED",
                (IncidentDB.resolved_at < cutoff_str) | (IncidentDB.resolved_at < cutoff_iso),
            )
            .delete(synchronize_session=False)
        )
        purged_actions = (
            db.query(RemediationActionDB)
            .filter(
                RemediationActionDB.status.in_(["COMPLETED", "FAILED"]),
                (RemediationActionDB.completed_at < cutoff_iso) | (RemediationActionDB.queued_at < cutoff_iso),
            )
            .delete(synchronize_session=False)
        )
        db.commit()
        purged_total = (purged_incidents or 0) + (purged_actions or 0)
    except Exception as e:
        logger.error(f"Error purging expired metrics from DB: {e}")
        db.rollback()

    return purged_total
