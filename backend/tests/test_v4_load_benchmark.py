"""Audit v4 item 12: the load benchmark records where its numbers came from and simulates separate agents."""

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from benchmark_load import run_load_benchmark  # noqa: E402
from benchmark_summary import table  # noqa: E402

from app import main  # noqa: E402


@pytest.fixture
def one_push_per_minute(monkeypatch):
    """Agents sharing one address would be refused after the first push."""
    monkeypatch.setitem(main.RATE_LIMITS, "push", 1)


def test_each_agent_pushes_from_its_own_address(one_push_per_minute):
    summary = run_load_benchmark(num_agents=4, pushes_per_agent=1)
    assert summary["errors"] == 0, summary["failed_responses"]
    assert summary["telemetry_push_ms"]["count"] == 4


def test_the_result_says_where_it_was_measured_and_what_failed():
    summary = run_load_benchmark(num_agents=2, pushes_per_agent=1)
    env = summary["environment"]
    assert env["database"] in {"sqlite", "postgresql"}
    assert env["database_version"]
    assert env["python"] and env["cpu_count"] and env["measured_at"].endswith("Z")
    assert summary["failed_responses"] == {}
    assert summary["seed_seconds"] >= 0


def test_failed_responses_are_counted_by_request_and_status(monkeypatch):
    monkeypatch.setitem(main.RATE_LIMITS, "push", 1)
    summary = run_load_benchmark(num_agents=2, pushes_per_agent=2)  # each agent's second push is refused
    assert summary["failed_responses"] == {"telemetry push 429": 2}
    assert summary["errors"] == 2


def test_summary_table():
    result = {
        "environment": {"database": "postgresql", "database_version": "16.4"},
        "agents": 100,
        "errors": 0,
        "throughput_ops_per_sec": 80.5,
        "seed_seconds": 1.5,
        "telemetry_push_ms": {"count": 200, "p50": 10.0, "p95": 20.5, "p99": 30.0},
        "dashboard_and_audit_verify_ms": {"count": 50, "p50": 5.0, "p95": 9.0, "p99": 12.0},
    }
    lines = table([result]).splitlines()
    assert lines[0].startswith("| Database | Agents | Pushes | Errors |")
    # A result from before QA round 6 has no failing pushes or fix flows: those columns show "-".
    assert lines[2] == "| postgresql 16.4 | 100 | 200 | 0 | 80.5 | 10 / 20.5 / 30 | 5 / 9 / 12 | - | - | 1.5 |"
