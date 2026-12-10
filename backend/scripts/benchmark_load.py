"""Reproducible concurrency & latency load benchmark for ZELQORA telemetry push, fleet reads, and audit verification.

Usage:
    python backend/scripts/benchmark_load.py --agents 25 --pushes 2 [--output result.json]

The database is the one DATABASE_URL names (SQLite by default). The app runs in this process (FastAPI's
TestClient driven by a thread pool), so the numbers measure the API, its database work and the database, not a
network or a reverse proxy. `.github/workflows/benchmark.yml` runs it against PostgreSQL; the recorded baseline
is in docs/benchmarks/.

The benchmark runs in its own throwaway org (`org-bench-*`). Audit rows it creates are kept by default,
because `audit_logs` is append-only at the database level. Pass `--purge-audit` to delete them through a
logged maintenance window; this is refused outside development/test environments.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import platform
import statistics
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


# Each run in a process gets its own block of client addresses: the API's in-memory rate limiter counts requests
# per address for a minute, so a second run reusing the first run's addresses would hit the first run's counts.
_RUN_NUMBERS = itertools.count(1)


def _client_address(run: int, kind: int, i: int) -> str:
    """The i-th simulated client of a kind (0 setup, 1 agent, 2 reader) in a run: 10.<run>.<kind><hi>.<lo>."""
    return f"10.{run % 250}.{kind * 64 + ((i >> 8) & 63)}.{i & 255}"


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return round(sorted_vals[idx], 2)


def _environment(db: Any) -> dict[str, Any]:
    """Where the numbers came from: they mean little without the database, its version and the machine."""
    from sqlalchemy import text

    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        server_version = db.execute(text("SHOW server_version")).scalar()
    elif dialect == "sqlite":
        server_version = db.execute(text("SELECT sqlite_version()")).scalar()
    else:
        server_version = None
    commit = os.getenv("GITHUB_SHA")
    if not commit:
        try:
            commit = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=BACKEND_DIR, capture_output=True, text=True, timeout=5, check=True
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            commit = None
    return {
        "database": dialect,
        "database_version": server_version,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "redis": bool((os.getenv("REDIS_URL") or "").strip()),
        "commit": commit,
        "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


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
    run = next(_RUN_NUMBERS)
    org_id = f"org-bench-{uuid.uuid4().hex[:6]}"
    user_id = f"usr-bench-{uuid.uuid4().hex[:6]}"
    email = f"{user_id}@zelqora.bench"

    db = SessionLocal()
    seeded_clusters: list[tuple[str, str]] = []
    prev_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        environment = _environment(db)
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

        # The context runs the app's startup and shutdown; requests go through the per-actor clients below.
        with TestClient(app):
            seed_start = time.perf_counter()
            # Setup, not measured: registered from its own address so it doesn't use up the readers' rate limit.
            setup_client = TestClient(app, client=(_client_address(run, 0, 1), 40000))
            for i in range(num_agents):
                reg = setup_client.post(
                    "/api/v1/clusters",
                    headers=auth_headers,
                    json={"name": f"bench-cluster-{i:03d}", "provider": "AWS EKS", "is_mock": True},
                )
                if reg.status_code == 200:
                    data = reg.json()
                    seeded_clusters.append((data["cluster_id"], data["agent_token"]))
            seed_sec = time.perf_counter() - seed_start
            setup_client.close()

            push_latencies_ms: list[float] = []
            read_latencies_ms: list[float] = []
            errors = 0
            # Failed responses by request and HTTP status, e.g. {"telemetry push 429": 12}.
            failures: dict[str, int] = {}

            # Each agent pushes from its own address, as separately deployed agents do: the API rate-limits pushes
            # per client IP, so agents sharing one address would mostly measure that limit.
            agent_clients = {
                cid: TestClient(app, client=(_client_address(run, 1, i), 40000))
                for i, (cid, _tok) in enumerate(seeded_clusters, start=1)
            }

            def _agent_push_task(cluster_id: str, agent_token: str, seq: int) -> tuple[float, list[str]]:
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
                resp = agent_clients[cluster_id].post(
                    "/api/v1/telemetry/push",
                    headers={"X-Zelqora-Agent-Token": agent_token},
                    json=payload,
                )
                dt_ms = (time.perf_counter() - t0) * 1000.0
                return dt_ms, [] if resp.status_code == 200 else [f"telemetry push {resp.status_code}"]

            # Each dashboard read is a separate user session, from its own address.
            num_reads = max(4, num_agents // 2)
            reader_clients = [
                TestClient(app, client=(_client_address(run, 2, i), 40000)) for i in range(1, num_reads + 1)
            ]

            def _dashboard_read_task(reader: Any) -> tuple[float, list[str]]:
                t0 = time.perf_counter()
                # The dashboard's page size (it follows the pages), so a read covers the whole fleet up to 500.
                r1 = reader.get("/api/v1/clusters?limit=500", headers=auth_headers)
                r2 = reader.get("/api/v1/audit-logs/verify", headers=auth_headers)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                failed = [f"GET /clusters {r1.status_code}"] if r1.status_code != 200 else []
                if r2.status_code != 200:
                    failed.append(f"GET /audit-logs/verify {r2.status_code}")
                return dt_ms, failed

            wall_start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=min(16, max(4, num_agents))) as pool:
                push_futures = [
                    pool.submit(_agent_push_task, cid, tok, seq)
                    for seq in range(pushes_per_agent)
                    for cid, tok in seeded_clusters
                ]
                read_futures = [pool.submit(_dashboard_read_task, reader) for reader in reader_clients]

                for futures, latencies in ((push_futures, push_latencies_ms), (read_futures, read_latencies_ms)):
                    for fut in futures:
                        lat, failed = fut.result()
                        latencies.append(lat)
                        if failed:
                            errors += 1
                        for key in failed:
                            failures[key] = failures.get(key, 0) + 1

            wall_sec = max(0.001, time.perf_counter() - wall_start)
            for other_client in [*agent_clients.values(), *reader_clients]:
                other_client.close()
            push_sorted = sorted(push_latencies_ms)
            read_sorted = sorted(read_latencies_ms)
            total_ops = len(push_sorted) + len(read_sorted)

            return {
                "environment": environment,
                "seed_seconds": round(seed_sec, 3),
                "agents": len(seeded_clusters),
                "pushes_per_agent": pushes_per_agent,
                "total_operations": total_ops,
                "errors": errors,
                "failed_responses": dict(sorted(failures.items())),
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
    parser.add_argument("--output", type=Path, help="Also write the summary as JSON to this file")
    parser.add_argument(
        "--purge-audit",
        action="store_true",
        help="Delete this run's benchmark audit rows afterwards (development/test databases only)",
    )
    args = parser.parse_args()

    summary = run_load_benchmark(num_agents=args.agents, pushes_per_agent=args.pushes, purge_audit=args.purge_audit)
    print(json.dumps(summary, indent=2))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
