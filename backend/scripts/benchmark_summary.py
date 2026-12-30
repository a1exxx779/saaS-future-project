"""Turns benchmark_load.py result files into a Markdown table (for the workflow summary and docs/benchmarks/).

Usage:
    python backend/scripts/benchmark_summary.py result-1.json result-2.json ...
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

COLUMNS = [
    "Database",
    "Agents",
    "Pushes",
    "Errors",
    "Throughput (ops/s)",
    "Push p50 / p95 / p99 (ms)",
    "Dashboard read p50 / p95 / p99 (ms)",
    "Failing push p50 / p95 / p99 (ms)",
    "Fix flow p50 / p95 / p99 (ms)",
    "Seeding (s)",
]


def _triple(stats: dict[str, Any] | None) -> str:
    """p50 / p95 / p99, or "-" for a measure the run didn't have (results from before QA round 6, --fix-share 0)."""
    if not stats or not stats.get("count", 1):
        return "-"
    return f"{stats['p50']:g} / {stats['p95']:g} / {stats['p99']:g}"


def row(result: dict[str, Any]) -> list[str]:
    env = result.get("environment", {})
    database = env.get("database", "?")
    version = env.get("database_version")
    return [
        f"{database} {version}" if version else database,
        str(result["agents"]),
        # Every push: healthy ones, and those reporting a failing pod (results from QA round 6 on).
        str(result["telemetry_push_ms"]["count"] + (result.get("failing_push_ms") or {}).get("count", 0)),
        str(result["errors"]),
        f"{result['throughput_ops_per_sec']:g}",
        _triple(result["telemetry_push_ms"]),
        _triple(result["dashboard_and_audit_verify_ms"]),
        _triple(result.get("failing_push_ms")),
        _triple(result.get("fix_flow_ms")),
        f"{result.get('seed_seconds', 0):g}",
    ]


def table(results: list[dict[str, Any]]) -> str:
    lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    lines += ["| " + " | ".join(row(r)) + " |" for r in results]
    return "\n".join(lines)


DETAIL_COLUMNS = [
    "Database",
    "Agents",
    "Cluster list p50 / p95 / p99 (ms)",
    "Audit check p50 / p95 / p99 (ms)",
    "Analyses",
    "Analysis p50 / p95 / p99 (ms)",
    "Analyses done after (s)",
]


def detail_table(results: list[dict[str, Any]]) -> str | None:
    """The two halves of a dashboard read, and the background analysis; None for results from before they were measured."""
    measured = [r for r in results if "analysis_ms" in r]
    if not measured:
        return None
    lines = ["| " + " | ".join(DETAIL_COLUMNS) + " |", "|" + "---|" * len(DETAIL_COLUMNS)]
    for r in measured:
        cells = [
            *row(r)[:2],
            _triple(r["cluster_list_ms"]),
            _triple(r["audit_verify_ms"]),
            str(r["analysis_ms"]["count"]),
            _triple(r["analysis_ms"]),
            f"{r['analysis_drain_seconds']:g}",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(paths: list[str]) -> None:
    results = [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
    print(table(results))
    details = detail_table(results)
    if details:
        print(f"\n{details}")
    for r in results:
        for problem in r.get("consistency_problems") or []:
            print(f"\n- {r.get('environment', {}).get('database', '?')}, {r['agents']} agents: {problem}")
    envs = {(r.get("environment", {}).get("platform"), r.get("environment", {}).get("cpu_count")) for r in results}
    for plat, cpus in sorted(envs, key=str):
        print(f"\nMachine: {plat}, {cpus} CPUs.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
