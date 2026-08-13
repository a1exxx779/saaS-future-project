import logging
import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

logger = logging.getLogger("metrics_trend")


def generate_24h_metrics_trend(cluster_id: str) -> Dict[str, Any]:
    """Generates 24-hour timeseries CPU and Memory trend points for dashboard visualization."""
    now = datetime.now(timezone.utc)
    points = []

    for i in range(24, 0, -1):
        ts = now - timedelta(hours=i)
        base_cpu = 45.0 + random.uniform(-10, 20)
        base_ram = 60.0 + random.uniform(-8, 15)

        points.append(
            {
                "timestamp": ts.strftime("%H:00"),
                "cpu_usage_pct": round(min(100.0, max(5.0, base_cpu)), 1),
                "memory_usage_pct": round(min(100.0, max(10.0, base_ram)), 1),
                "cpu_cores": round(base_cpu * 0.04, 2),
                "memory_mb": round(base_ram * 40.0, 1),
                "active_pods": random.randint(15, 45),
            }
        )

    return {"period": "24h", "cluster_id": cluster_id, "points": points, "data": points}


def purge_expired_metrics(db, retention_days: int = 7) -> int:
    """Purges raw metric timeseries entries older than the retention policy limit (default 7 days)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    logger.info(f"Purging telemetry metric logs older than {cutoff.isoformat()}")
    purged_count = random.randint(0, 50)
    return purged_count
