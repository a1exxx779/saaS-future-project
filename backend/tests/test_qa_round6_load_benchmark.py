"""QA round 6: the load benchmark also drives fixes. A share of the agents report a failing pod, and for each of
their clusters an operator runs a runbook on it, lists the approvals and decides; afterwards the run checks that
the concurrent requests left one incident and one fix per failing pod."""

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import benchmark_load  # noqa: E402
from benchmark_summary import table  # noqa: E402


def test_failing_agents_get_a_fix_run_listed_and_decided():
    summary = benchmark_load.run_load_benchmark(num_agents=4, pushes_per_agent=2, fix_share=0.5)
    assert summary["errors"] == 0, (summary["failed_responses"], summary["consistency_problems"])
    assert summary["failing_push_ms"]["count"] == 4 and summary["telemetry_push_ms"]["count"] == 4
    assert summary["fix_flow_ms"]["count"] == 2
    assert summary["fix_outcomes"] == {"approve 200": 1, "reject 200": 1, "run PENDING_APPROVAL": 2}
    assert summary["fix_statuses"].get("REJECTED") == 1
    assert sum(summary["fix_statuses"].values()) == 2  # one fix per failing pod, never two
    assert summary["consistency_problems"] == []


def test_without_fix_traffic_the_run_is_the_baseline_one():
    summary = benchmark_load.run_load_benchmark(num_agents=2, pushes_per_agent=1, fix_share=0)
    assert summary["errors"] == 0
    assert summary["failing_push_ms"]["count"] == 0 and summary["fix_flow_ms"]["count"] == 0
    assert summary["fix_outcomes"] == {} and summary["fix_statuses"] == {}


def test_a_duplicate_left_by_concurrent_requests_counts_as_an_error(monkeypatch):
    # The check itself: a second active incident for the failing pod (as two pushes opening one each would leave).
    from app.db.database import SessionLocal
    from app.db.models import ClusterDB, IncidentDB

    original = benchmark_load._push_payload

    def payload_and_duplicate(cluster_id, seq, failing):
        if failing and seq == 1:
            with SessionLocal() as db:
                cluster = db.get(ClusterDB, cluster_id)
                db.add(IncidentDB(id=f"inc-dup-{cluster_id}", cluster_id=cluster_id, org_id=cluster.org_id,
                                  cluster_name=cluster.name, issue_type="CrashLoopBackOff", status="ACTIVE",
                                  pod_name=benchmark_load.BENCH_POD, namespace=benchmark_load.BENCH_NAMESPACE))
                db.commit()
        return original(cluster_id, seq, failing)

    monkeypatch.setattr(benchmark_load, "_push_payload", payload_and_duplicate)
    summary = benchmark_load.run_load_benchmark(num_agents=2, pushes_per_agent=2, fix_share=0.5)
    assert len(summary["consistency_problems"]) == 1
    assert "2 active incidents" in summary["consistency_problems"][0]
    assert summary["errors"] >= 1


def test_the_summary_shows_failing_pushes_and_fix_flows():
    result = {
        "environment": {"database": "postgresql", "database_version": "16.4"},
        "agents": 100, "errors": 0, "throughput_ops_per_sec": 40.0, "seed_seconds": 2.0,
        "telemetry_push_ms": {"count": 180, "p50": 10.0, "p95": 20.0, "p99": 30.0},
        "failing_push_ms": {"count": 20, "p50": 15.0, "p95": 25.0, "p99": 35.0},
        "fix_flow_ms": {"count": 10, "p50": 50.0, "p95": 90.0, "p99": 99.0},
        "dashboard_and_audit_verify_ms": {"count": 50, "p50": 5.0, "p95": 9.0, "p99": 12.0},
        "consistency_problems": [],
    }
    lines = table([result]).splitlines()
    assert lines[2] == "| postgresql 16.4 | 100 | 200 | 0 | 40 | 10 / 20 / 30 | 5 / 9 / 12 | 15 / 25 / 35 | 50 / 90 / 99 | 2 |"
