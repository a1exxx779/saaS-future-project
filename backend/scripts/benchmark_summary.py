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
    "Seeding (s)",
]


def _triple(stats: dict[str, Any]) -> str:
    return f"{stats['p50']:g} / {stats['p95']:g} / {stats['p99']:g}"


def row(result: dict[str, Any]) -> list[str]:
    env = result.get("environment", {})
    database = env.get("database", "?")
    version = env.get("database_version")
    return [
        f"{database} {version}" if version else database,
        str(result["agents"]),
        str(result["telemetry_push_ms"]["count"]),
        str(result["errors"]),
        f"{result['throughput_ops_per_sec']:g}",
        _triple(result["telemetry_push_ms"]),
        _triple(result["dashboard_and_audit_verify_ms"]),
        f"{result.get('seed_seconds', 0):g}",
    ]


def table(results: list[dict[str, Any]]) -> str:
    lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    lines += ["| " + " | ".join(row(r)) + " |" for r in results]
    return "\n".join(lines)


def main(paths: list[str]) -> None:
    results = [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
    print(table(results))
    envs = {(r.get("environment", {}).get("platform"), r.get("environment", {}).get("cpu_count")) for r in results}
    for plat, cpus in sorted(envs, key=str):
        print(f"\nMachine: {plat}, {cpus} CPUs.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
