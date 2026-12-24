# Load-test baseline: PostgreSQL 16 (issue #75, item 12)

Recorded 2026-12-10 from the `Load benchmark (PostgreSQL)` workflow run on PR #109 (run 48447280852, merge commit `aac5cf6`). The raw results are in [`results/`](results/), one JSON file per run.

## Results

| Database | Agents | Pushes | Errors | Throughput (ops/s) | Push p50 / p95 / p99 (ms) | Dashboard read p50 / p95 / p99 (ms) | Seeding (s) |
|---|---|---|---|---|---|---|---|
| postgresql 16.16 | 100 | 200 | 0 | 44.9 | 246.94 / 473.04 / 539.31 | 375.9 / 1507.97 / 1572.19 | 2.37 |
| postgresql 16.16 | 500 | 1000 | 0 | 34.76 | 248.18 / 343.67 / 488.71 | 652.22 / 5552.51 / 5719.8 | 10.481 |
| sqlite 3.46.1 | 100 | 200 | 0 | 51.94 | 102.27 / 784.33 / 1919.71 | 378.78 / 1333.43 / 1426.58 | 1.19 |
| sqlite 3.46.1 | 500 | 1000 | 0 | 44.59 | 107.49 / 827.61 / 2049.03 | 621.51 / 4817.71 / 5049.15 | 7.363 |

Machine: GitHub-hosted `ubuntu-latest` runner, Linux-7.0.0-1020-azure-x86_64-with-glibc2.43, 2 CPUs, Python 3.11.18, no Redis. PostgreSQL ran as a service container on the same runner. SQLite is included for comparison only; production runs on PostgreSQL.

## What one run does

`backend/scripts/benchmark_load.py` creates a throwaway org with an admin user, then:

1. **Seeding** (timed separately): registers one cluster per agent through `POST /api/v1/clusters`.
2. **Load**, from a pool of 16 threads:
   - every agent sends `--pushes` telemetry pushes (`POST /api/v1/telemetry/push`) with its own cluster token;
   - `max(4, agents / 2)` dashboard reads run at the same time. One read is `GET /api/v1/clusters?limit=500` followed by `GET /api/v1/audit-logs/verify`, and its latency is the sum of both.
   - **From QA round 6:** a share of the agents (`--fix-share`, 10% by default) report a failing pod in every push. Their clusters are set to `approve` mode, and for each one an operator runs a runbook on the pod (`POST /runbooks/{id}/run`), lists the approvals and approves or rejects the fix. Its latency is the sum of the three (**Fix flow**). Pushes reporting the failing pod are measured as **Failing push**. **Push** stays healthy pushes only, so it compares with the baseline above; with fewer healthy pushes running alongside, expect it a little lower.
   - Afterwards the run checks what the concurrent requests left: one active incident and one fix per failing pod. Any difference counts as an error and is listed (`consistency_problems`).
3. Removes the org's data. With `--purge-audit` it also deletes the org's audit rows, through the logged maintenance path that is refused outside development and test environments.

Each agent, reader and the setup client send from their own client address, so the rate limits measure nothing here. Any non-2xx response is counted under **Errors** and listed by request and status in the JSON (`failed_responses`).

## How to read the numbers

- **The app runs in-process.** FastAPI's `TestClient` calls the app directly, so there is no network, reverse proxy or uvicorn worker pool. The numbers cover the API code, its database work and the database. All of it, PostgreSQL included, shares the runner's 2 vCPUs.
- **This is a regression baseline, not a capacity figure.** Shared runners vary from run to run; compare a new run with this one on the same kind of runner, and treat differences of a few tens of percent as noise.
- **Throughput counts both pushes and reads.** The pushes are sent back to back, so throughput is what one Python process managed, not what the agents demand.
- **PostgreSQL versus SQLite.** SQLite has the lower median push latency here (no network round trip, even a local one), but its tail is about four times worse at p99, because SQLite allows one writer at a time. PostgreSQL's push latency stays flat from 100 to 500 agents (p95 473 ms, then 344 ms).
- **Reads slow down as the fleet grows.** Read p95 goes from 1.5 s at 100 agents to 5.6 s at 500. Two things drive it:
  - the cluster list returns every cluster's overview (500 at 500 agents). Each page is cached for 5 seconds, so the cost is paid once per 5 seconds per page, not per reader (since these runs the list returns a summary per cluster instead: issue #163, item 4. The numbers here are from before that);
  - `GET /audit-logs/verify` loads and re-hashes the org's whole audit chain on every call (`verify_org_audit_chain`, `.all()`), and the chain grows with every registration and action. Incremental verification from the last anchor is issue #75, item 17.

## Findings

1. **At about 500 agents, one API process of this size is at its limit.** Agents push every 15 seconds by default (`--interval`, `POLL_INTERVAL`), so 500 agents send about 33 pushes per second. In the 500-agent PostgreSQL run, one process on 2 vCPUs completed about 28 pushes per second (1000 in 36 s) while also serving the reads. This is an estimate from an in-process run, not a measured production limit. Above a few hundred agents, run several API processes behind a load balancer; they need Redis to share the cache and the rate limits.
2. **The per-IP push limit caps agents behind one NAT address at about 30.** `POST /api/v1/telemetry/push` is limited to 120 requests per minute per client IP (`RATE_LIMITS["push"]` in `backend/app/main.py`). An agent pushing every 15 seconds uses 4 of them, so a customer with more than about 30 clusters leaving through one NAT gateway gets 429 responses. Before per-actor addresses were added to the benchmark, it hit exactly this. **Fixed after this baseline** (issue #75, item 26 part A): pushes are now limited per agent token, with a ceiling of 6000 a minute per address.
3. **Audit verification is the slowest read.** See item 17 above; this baseline is the number that item should improve.

## Running it again

- **In CI:** Actions › *Load benchmark (PostgreSQL)* › *Run workflow*. Inputs: `agents` (agent counts separated by spaces, default `100 500`) and `pushes` (pushes per agent, default `2`). The table appears in the run's summary and the JSON files in the `load-benchmark-<run id>` artifact. Results recorded before QA round 6 show `-` for Failing push and Fix flow. The workflow also runs on pull requests that change the benchmark scripts or the workflow.
- **Locally**, against any database `DATABASE_URL` names (SQLite by default):

  ```bash
  python backend/scripts/benchmark_load.py --agents 100 --pushes 2 --fix-share 0.1 --purge-audit --output result.json
  python backend/scripts/benchmark_summary.py result.json
  ```

To update this baseline, replace the files in `results/` with a new run's artifact, regenerate the table with `benchmark_summary.py`, and update the date, run and machine above.
