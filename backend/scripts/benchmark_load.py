"""Reproducible concurrency & latency load benchmark for ZELQORA telemetry push, fleet reads, and audit verification.

Usage:
    python backend/scripts/benchmark_load.py --agents 25 --pushes 2 [--fix-share 0.1] [--output result.json]

The database is the one DATABASE_URL names (SQLite by default). The app runs in this process (FastAPI's
TestClient driven by a thread pool), so the numbers measure the API, its database work and the database, not a
network or a reverse proxy. `.github/workflows/benchmark.yml` runs it against PostgreSQL; the recorded baseline
is in docs/benchmarks/.

A share of the agents (`--fix-share`, 10% by default) report a failing pod in every push, and for each of their
clusters an operator runs a runbook on that pod, lists the approvals and approves or rejects the fix: incidents,
the per-cluster lock, approvals and the signing of approved fixes under load (QA round 6). Healthy pushes are
measured on their own, as before, so they stay comparable with the recorded baseline. The background analysis each
failing push asks for runs in this process too, and is timed on its own (without an AI provider: the built-in one).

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

# How long the analyses may take after the last request; one that hasn't run by then counts as an error.
ANALYSIS_TIMEOUT_SECONDS = 180.0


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


class _AnalysisJobs:
    """Times the analysis jobs the worker runs in this process while the benchmark lasts."""

    def __init__(self) -> None:
        self.latencies_ms: list[float] = []
        self.failed = 0

    def __enter__(self) -> _AnalysisJobs:
        from app.services import analysis_worker as module

        self._module, self._real = module, module.process_analysis_job

        async def timed(job: dict[str, Any], *args: Any, **kwargs: Any) -> dict[str, Any]:
            t0 = time.perf_counter()
            result: dict[str, Any] = {"error": "raised"}
            try:
                result = await self._real(job, *args, **kwargs)
                return result
            finally:
                self.failed += bool(result.get("error") or result.get("skipped"))
                self.latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        module.process_analysis_job = timed
        return self

    def __exit__(self, *_exc: Any) -> None:
        self._module.process_analysis_job = self._real

    def wait_for(self, count: int, timeout: float = ANALYSIS_TIMEOUT_SECONDS) -> float:
        """Until `count` jobs have run, or the timeout; returns how long that took (seconds)."""
        start = time.perf_counter()
        while len(self.latencies_ms) < count and time.perf_counter() - start < timeout:
            time.sleep(0.05)
        return time.perf_counter() - start


def _stats(values: list[float]) -> dict[str, Any]:
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "mean": round(statistics.mean(ordered), 2) if ordered else 0.0,
        "p50": _percentile(ordered, 50),
        "p95": _percentile(ordered, 95),
        "p99": _percentile(ordered, 99),
    }


def run_load_benchmark(
    num_agents: int = 20, pushes_per_agent: int = 2, purge_audit: bool = False, fix_share: float = 0.1
) -> dict[str, Any]:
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
        RunbookDB,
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
        with TestClient(app), _AnalysisJobs() as analyses:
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
            # The clusters whose agents report a failing pod, the runbook operators run on them, and a first push from
            # each so its incident is open and its agent version (runbooks need 1.11.0+) is known.
            failing = set(cid for cid, _tok in seeded_clusters[: round(len(seeded_clusters) * fix_share)])
            runbook_id = None
            if failing:
                made = setup_client.post(
                    "/api/v1/runbooks",
                    headers=auth_headers,
                    json={"name": f"bench-restart-{run}", "steps": [{"type": "restart"}, {"type": "check_healthy"}]},
                )
                if made.status_code != 200:
                    raise RuntimeError(f"Could not create the benchmark runbook: {made.status_code} {made.text}")
                runbook_id = made.json()["id"]
                for cid, tok in seeded_clusters:
                    if cid in failing:
                        # Fixes on these clusters wait for a person (new clusters start in auto mode).
                        policy = setup_client.put(
                            f"/api/v1/clusters/{cid}/policy",
                            headers=auth_headers,
                            json={"mode": "approve", "allowed_actions": ["restart"], "allowed_namespaces": ["*"],
                                  "max_actions_per_hour": 1000},
                        )
                        if policy.status_code != 200:
                            raise RuntimeError(f"Could not set the approval policy: {policy.status_code} {policy.text}")
                        seeded = setup_client.post(
                            "/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": tok}, json=_push_payload(cid, 0, True)
                        )
                        if seeded.status_code != 200:
                            raise RuntimeError(f"Could not seed a failing pod: {seeded.status_code} {seeded.text}")
            seed_sec = time.perf_counter() - seed_start
            setup_client.close()

            push_latencies_ms: list[float] = []
            failing_push_latencies_ms: list[float] = []
            fix_flow_latencies_ms: list[float] = []
            # What each fix flow came to, e.g. {"run PENDING_APPROVAL": 10, "approve 200": 5, "reject 200": 5}.
            fix_outcomes: dict[str, int] = {}
            read_latencies_ms: list[float] = []
            # The two halves of a dashboard read.
            list_latencies_ms: list[float] = []
            verify_latencies_ms: list[float] = []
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
                payload = _push_payload(cluster_id, seq, cluster_id in failing)
                t0 = time.perf_counter()
                resp = agent_clients[cluster_id].post(
                    "/api/v1/telemetry/push",
                    headers={"X-Zelqora-Agent-Token": agent_token},
                    json=payload,
                )
                dt_ms = (time.perf_counter() - t0) * 1000.0
                return dt_ms, [] if resp.status_code == 200 else [f"telemetry push {resp.status_code}"]

            # One operator per failing cluster, each from its own address: run the runbook on the failing pod, list the
            # approvals, then approve (even clusters) or reject (odd) the fix. Its latency is the sum of the three.
            operator_clients = {
                cid: TestClient(app, client=(_client_address(run, 3, i), 40000)) for i, cid in enumerate(sorted(failing), 1)
            }

            def _fix_flow_task(cluster_id: str, index: int) -> tuple[float, list[str]]:
                operator = operator_clients[cluster_id]
                outcomes: list[str] = []
                failed: list[str] = []
                t0 = time.perf_counter()
                started = operator.post(
                    f"/api/v1/runbooks/{runbook_id}/run",
                    headers=auth_headers,
                    json={"cluster_id": cluster_id, "pod_name": BENCH_POD, "namespace": BENCH_NAMESPACE},
                )
                if started.status_code != 200:
                    failed.append(f"POST /runbooks/run {started.status_code}")
                body = started.json() if started.status_code == 200 else {}
                outcomes.append(f"run {body.get('status', started.status_code)}")
                listed = operator.get("/api/v1/remediations/approvals", headers=auth_headers)
                if listed.status_code != 200:
                    failed.append(f"GET /remediations/approvals {listed.status_code}")
                action_id = body.get("action_id")
                if action_id and body.get("status") == "PENDING_APPROVAL":
                    decision = "approve" if index % 2 == 0 else "reject"
                    decided = operator.post(f"/api/v1/remediations/{action_id}/{decision}", headers=auth_headers)
                    outcomes.append(f"{decision} {decided.status_code}")
                    if decided.status_code != 200:
                        failed.append(f"POST /remediations/{decision} {decided.status_code}")
                dt_ms = (time.perf_counter() - t0) * 1000.0
                return dt_ms, failed, outcomes

            # Each dashboard read is a separate user session, from its own address.
            num_reads = max(4, num_agents // 2)
            reader_clients = [
                TestClient(app, client=(_client_address(run, 2, i), 40000)) for i in range(1, num_reads + 1)
            ]

            def _dashboard_read_task(reader: Any) -> tuple[float, list[str]]:
                t0 = time.perf_counter()
                # The dashboard's page size (it follows the pages), so a read covers the whole fleet up to 500.
                r1 = reader.get("/api/v1/clusters?limit=500", headers=auth_headers)
                t1 = time.perf_counter()
                r2 = reader.get("/api/v1/audit-logs/verify", headers=auth_headers)
                t2 = time.perf_counter()
                dt_ms = (t2 - t0) * 1000.0
                list_latencies_ms.append((t1 - t0) * 1000.0)
                verify_latencies_ms.append((t2 - t1) * 1000.0)
                failed = [f"GET /clusters {r1.status_code}"] if r1.status_code != 200 else []
                if r2.status_code != 200:
                    failed.append(f"GET /audit-logs/verify {r2.status_code}")
                return dt_ms, failed

            wall_start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=min(16, max(4, num_agents))) as pool:
                push_futures = [
                    (pool.submit(_agent_push_task, cid, tok, seq), cid in failing)
                    for seq in range(pushes_per_agent)
                    for cid, tok in seeded_clusters
                ]
                fix_futures = [pool.submit(_fix_flow_task, cid, i) for i, cid in enumerate(sorted(failing))]
                read_futures = [pool.submit(_dashboard_read_task, reader) for reader in reader_clients]

                def _record(fut, latencies):
                    nonlocal errors
                    lat, failed, *rest = fut.result()
                    latencies.append(lat)
                    if failed:
                        errors += 1
                    for key in failed:
                        failures[key] = failures.get(key, 0) + 1
                    for outcome in rest[0] if rest else []:
                        fix_outcomes[outcome] = fix_outcomes.get(outcome, 0) + 1

                for fut, is_failing in push_futures:
                    _record(fut, failing_push_latencies_ms if is_failing else push_latencies_ms)
                for fut in fix_futures:
                    _record(fut, fix_flow_latencies_ms)
                for fut in read_futures:
                    _record(fut, read_latencies_ms)

            wall_sec = max(0.001, time.perf_counter() - wall_start)

            # Every push of a failing pod that was accepted, the seeding ones included, queued one analysis.
            refused = sum(count for key, count in failures.items() if key.startswith("telemetry push"))
            expected_analyses = max(0, len(failing) * (1 + pushes_per_agent) - refused)
            drain_sec = analyses.wait_for(expected_analyses)

            # What the concurrent requests left behind: one active incident per failing pod, never two, and each fix
            # in the state its decision put it in. A difference counts as an error.
            consistency_problems: list[str] = []
            fix_statuses: dict[str, int] = {}
            with SessionLocal() as check:
                for cid in sorted(failing):
                    active = check.query(IncidentDB).filter(
                        IncidentDB.cluster_id == cid, IncidentDB.pod_name == BENCH_POD, IncidentDB.status == "ACTIVE"
                    ).count()
                    if active != 1:
                        consistency_problems.append(f"{cid}: {active} active incidents for {BENCH_POD}, expected 1")
                    fixes = check.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).all()
                    for fix in fixes:
                        fix_statuses[fix.status] = fix_statuses.get(fix.status, 0) + 1
                    if len(fixes) != 1:
                        consistency_problems.append(f"{cid}: {len(fixes)} fixes, expected the operator's 1")
            if len(analyses.latencies_ms) < expected_analyses:
                consistency_problems.append(f"{len(analyses.latencies_ms)} analyses ran, expected {expected_analyses}")
            if analyses.failed:
                consistency_problems.append(f"{analyses.failed} analyses failed or were dropped")
            errors += len(consistency_problems)
            for other_client in [*agent_clients.values(), *reader_clients, *operator_clients.values()]:
                other_client.close()
            total_ops = (
                len(push_latencies_ms) + len(failing_push_latencies_ms) + len(fix_flow_latencies_ms) + len(read_latencies_ms)
            )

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
                "fix_share": fix_share,
                # Healthy pushes only, as in the recorded baseline.
                "telemetry_push_ms": _stats(push_latencies_ms),
                # Pushes reporting a failing pod: its incident, the per-cluster lock, and approved fixes signed and sent.
                "failing_push_ms": _stats(failing_push_latencies_ms),
                # Run a runbook on the failing pod + list the approvals + approve or reject.
                "fix_flow_ms": _stats(fix_flow_latencies_ms),
                "fix_outcomes": dict(sorted(fix_outcomes.items())),
                # Approved fixes are PENDING until their cluster's next push, then DISPATCHED; rejected ones REJECTED.
                "fix_statuses": dict(sorted(fix_statuses.items())),
                "consistency_problems": consistency_problems,
                "dashboard_and_audit_verify_ms": _stats(read_latencies_ms),
                "cluster_list_ms": _stats(list_latencies_ms),
                "audit_verify_ms": _stats(verify_latencies_ms),
                # The background analysis of each push with a failing pod, and how long after the last request the
                # last one was done.
                "analysis_ms": _stats(analyses.latencies_ms),
                "analysis_drain_seconds": round(drain_sec, 3),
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
        db.query(RunbookDB).filter(RunbookDB.org_id == org_id).delete(synchronize_session=False)
        if purge_audit:
            _purge_benchmark_audit_rows(db, org_id)
        db.query(UserDB).filter(UserDB.id == user_id).delete(synchronize_session=False)
        if purge_audit:
            # Without the purge the run's audit rows stay, and they keep their organization.
            db.query(OrganizationDB).filter(OrganizationDB.id == org_id).delete(synchronize_session=False)
        db.commit()
        db.close()


BENCH_NAMESPACE = "shop"
BENCH_POD = "web-7d9f8b6c5d-abcde"


def _push_payload(cluster_id: str, seq: int, failing: bool) -> dict[str, Any]:
    """One agent push; a failing agent's reports BENCH_POD in a crash loop."""
    issues = (
        [{"pod_name": BENCH_POD, "namespace": BENCH_NAMESPACE, "status": "CrashLoopBackOff", "restart_count": 5 + seq,
          "message": "Back-off restarting failed container"}]
        if failing
        else []
    )
    return {
        "cluster_id": cluster_id,
        "cluster_name": f"bench-{cluster_id}",
        "agent_version": "1.12.0",
        "overall_status": "Warning" if failing else "Healthy",
        "total_nodes": 3,
        "ready_nodes": 3,
        "total_pods": 24,
        "problematic_pods_count": len(issues),
        "nodes": [{"name": f"node-{seq}", "status": "Ready", "cpu_usage_percent": 32, "memory_usage_percent": 48}],
        "issues": issues,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ZELQORA telemetry push & API load benchmark.")
    parser.add_argument("--agents", type=int, default=20, help="Number of simulated outbound cluster agents")
    parser.add_argument("--pushes", type=int, default=2, help="Telemetry pushes per agent")
    parser.add_argument(
        "--fix-share", type=float, default=0.1,
        help="Share of agents reporting a failing pod, each with an operator running and deciding a fix (0 for none)",
    )
    parser.add_argument("--output", type=Path, help="Also write the summary as JSON to this file")
    parser.add_argument(
        "--purge-audit",
        action="store_true",
        help="Delete this run's benchmark audit rows afterwards (development/test databases only)",
    )
    args = parser.parse_args()

    if not 0 <= args.fix_share <= 1:
        parser.error("--fix-share must be between 0 and 1")
    summary = run_load_benchmark(
        num_agents=args.agents, pushes_per_agent=args.pushes, purge_audit=args.purge_audit, fix_share=args.fix_share
    )
    print(json.dumps(summary, indent=2))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
