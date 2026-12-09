"""Reproducible concurrency & latency load benchmark for ZELQORA telemetry push, fleet reads, and audit verification.

Usage:
    python backend/scripts/benchmark_load.py --agents 25 --pushes 2

The benchmark runs in its own throwaway org (`org-bench-*`). Audit rows it creates are kept by default,
because `audit_logs` is append-only at the database level. Pass `--purge-audit` to delete them through a
logged maintenance window; this is refused outside development/test environments.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return round(sorted_vals[idx], 2)


def _purge_benchmark_audit_rows(db: Any, org_id: str) -> None:
    """Deletes only this run's `org-bench-*` audit rows, and only in a development/test environment."""
    import os

    from app.db.audit_guard import purge_audit_logs_for_orgs

    env_name = os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).strip().lower()
    if env_name not in {"development", "dev", "local", "test"}:
        raise RuntimeError("--purge-audit is only allowed in development/test environments.")
    if not org_id.startswith("org-bench-"):
        raise RuntimeError(f"Refusing to purge audit rows for non-benchmark org '{org_id}'.")
    purge_audit_logs_for_orgs(db, [org_id], reason=f"benchmark cleanup for {org_id}")


def run_load_benchmark(num_agents: int = 20, pushes_per_agent: int = 2, purge_audit: bool = False) -> dict[str, Any]:
    """Executes concurrent agent telemetry pushes and authenticated dashboard reads against the FastAPI ASGI app."""
    from fastapi.testclient import TestClient

    from app.core.security import create_access_token, get_password_hash
    from app.db.database import SessionLocal, init_db
    from app.db.models import (
        ClusterDB,
        ClusterTokenDB,
        IncidentDB,
        IncidentEventDB,
        IncidentMemoryDB,
        OrganizationDB,
        RemediationActionDB,
        RemediationPolicyDB,
        TelemetrySnapshotDB,
        UserDB,
    )
    from app.main import app

    init_db()
    org_id = f"org-bench-{uuid.uuid4().hex[:6]}"
    user_id = f"usr-bench-{uuid.uuid4().hex[:6]}"
    email = f"{user_id}@zelqora.bench"

    db = SessionLocal()
    seeded_clusters: list[tuple[str, str]] = []
    prev_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        db.add(OrganizationDB(id=org_id, name="Load benchmark"))
        db.flush()
        db.add(
            UserDB(
                id=user_id,
                email=email,
                hashed_password=get_password_hash("BenchPass123!"),
                full_name="Benchmark Admin",
                org_id=org_id,
                role="admin",
            )
        )
        db.commit()

        admin_jwt = create_access_token({"sub": user_id, "email": email, "org_id": org_id, "role": "admin"})
        auth_headers = {"Authorization": f"Bearer {admin_jwt}"}

        with TestClient(app) as client:
            for i in range(num_agents):
                reg = client.post(
                    "/api/v1/clusters",
                    headers=auth_headers,
                    json={"name": f"bench-cluster-{i:03d}", "provider": "AWS EKS", "is_mock": True},
                )
                if reg.status_code == 200:
                    data = reg.json()
                    seeded_clusters.append((data["cluster_id"], data["agent_token"]))

            push_latencies_ms: list[float] = []
            read_latencies_ms: list[float] = []
            errors = 0

            def _agent_push_task(cluster_id: str, agent_token: str, seq: int) -> tuple[float, bool]:
                payload = {
                    "cluster_id": cluster_id,
                    "cluster_name": f"bench-{cluster_id}",
                    "overall_status": "Healthy",
                    "total_nodes": 3,
                    "ready_nodes": 3,
                    "total_pods": 24,
                    "problematic_pods_count": 0,
                    "nodes": [
                        {"name": f"node-{seq}", "status": "Ready", "cpu_usage_percent": 32, "memory_usage_percent": 48}
                    ],
                    "issues": [],
                }
                t0 = time.perf_counter()
                resp = client.post(
                    "/api/v1/telemetry/push",
                    headers={"X-Zelqora-Agent-Token": agent_token},
                    json=payload,
                )
                dt_ms = (time.perf_counter() - t0) * 1000.0
                return dt_ms, resp.status_code == 200

            def _dashboard_read_task() -> tuple[float, bool]:
                t0 = time.perf_counter()
                r1 = client.get("/api/v1/clusters", headers=auth_headers)
                r2 = client.get("/api/v1/audit-logs/verify", headers=auth_headers)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                return dt_ms, (r1.status_code == 200 and r2.status_code == 200)

            wall_start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=min(16, max(4, num_agents))) as pool:
                push_futures = [
                    pool.submit(_agent_push_task, cid, tok, seq)
                    for seq in range(pushes_per_agent)
                    for cid, tok in seeded_clusters
                ]
                read_futures = [pool.submit(_dashboard_read_task) for _ in range(max(4, num_agents // 2))]

                for fut in push_futures:
                    lat, ok = fut.result()
                    push_latencies_ms.append(lat)
                    if not ok:
                        errors += 1

                for fut in read_futures:
                    lat, ok = fut.result()
                    read_latencies_ms.append(lat)
                    if not ok:
                        errors += 1

            wall_sec = max(0.001, time.perf_counter() - wall_start)
            push_sorted = sorted(push_latencies_ms)
            read_sorted = sorted(read_latencies_ms)
            total_ops = len(push_sorted) + len(read_sorted)

            return {
                "agents": len(seeded_clusters),
                "pushes_per_agent": pushes_per_agent,
                "total_operations": total_ops,
                "errors": errors,
                "wall_time_seconds": round(wall_sec, 3),
                "throughput_ops_per_sec": round(total_ops / wall_sec, 2),
                "telemetry_push_ms": {
                    "count": len(push_sorted),
                    "mean": round(statistics.mean(push_sorted), 2) if push_sorted else 0.0,
                    "p50": _percentile(push_sorted, 50),
                    "p95": _percentile(push_sorted, 95),
                    "p99": _percentile(push_sorted, 99),
                },
                "dashboard_and_audit_verify_ms": {
                    "count": len(read_sorted),
                    "mean": round(statistics.mean(read_sorted), 2) if read_sorted else 0.0,
                    "p50": _percentile(read_sorted, 50),
                    "p95": _percentile(read_sorted, 95),
                    "p99": _percentile(read_sorted, 99),
                },
            }
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev_overrides)
        c_ids = [cid for cid, _ in seeded_clusters]
        if c_ids:
            db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id.in_(c_ids)).delete(synchronize_session=False)
            db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id.in_(c_ids)).delete(synchronize_session=False)
            db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id.in_(c_ids)).delete(synchronize_session=False)
            db.query(IncidentDB).filter(IncidentDB.cluster_id.in_(c_ids)).delete(synchronize_session=False)
            db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id.in_(c_ids)).delete(synchronize_session=False)
            db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id.in_(c_ids)).delete(synchronize_session=False)
            db.query(ClusterDB).filter(ClusterDB.id.in_(c_ids)).delete(synchronize_session=False)
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.org_id == org_id).delete(synchronize_session=False)
        if purge_audit:
            _purge_benchmark_audit_rows(db, org_id)
        db.query(UserDB).filter(UserDB.id == user_id).delete(synchronize_session=False)
        if purge_audit:
            # Without the purge the run's audit rows stay, and they keep their organization.
            db.query(OrganizationDB).filter(OrganizationDB.id == org_id).delete(synchronize_session=False)
        db.commit()
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ZELQORA telemetry push & API load benchmark.")
    parser.add_argument("--agents", type=int, default=20, help="Number of simulated outbound cluster agents")
    parser.add_argument("--pushes", type=int, default=2, help="Telemetry pushes per agent")
    parser.add_argument(
        "--purge-audit",
        action="store_true",
        help="Delete this run's benchmark audit rows afterwards (development/test databases only)",
    )
    args = parser.parse_args()

    summary = run_load_benchmark(num_agents=args.agents, pushes_per_agent=args.pushes, purge_audit=args.purge_audit)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
