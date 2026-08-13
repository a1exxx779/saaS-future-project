from datetime import datetime, timedelta, timezone


def generate_24h_metrics_trend(cluster_id: str) -> dict:
    """Generates 24-hour historical CPU and memory trend metrics for timeseries charts."""

    now = datetime.now(timezone.utc)
    points = []

    for i in range(24, 0, -1):
        ts = (now - timedelta(hours=i)).strftime("%H:00")
        # Generate realistic trend values
        base_cpu = 1.2 + (i % 5) * 0.15
        base_ram = 3200 + (i % 7) * 180

        points.append({
            "timestamp": ts,
            "cpu_cores": round(base_cpu, 2),
            "memory_mb": round(base_ram, 1)
        })

    return {
        "cluster_id": cluster_id,
        "period": "24h",
        "points": points
    }
