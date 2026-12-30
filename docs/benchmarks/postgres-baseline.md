# Load-test baseline: PostgreSQL 16

Recorded 2026-12-30 (issue #163, item 15) from the `Load benchmark (PostgreSQL)` workflow run on PR #228 (run 52725592701). It replaces the first baseline of 2026-12-10 (issue #75, item 12), which is in the comparison below. The raw results are in [`results/`](results/), one JSON file per run.

## Results

| Database | Agents | Pushes | Errors | Throughput (ops/s) | Push p50 / p95 / p99 (ms) | Dashboard read p50 / p95 / p99 (ms) | Failing push p50 / p95 / p99 (ms) | Fix flow p50 / p95 / p99 (ms) | Seeding (s) |
|---|---|---|---|---|---|---|---|---|---|
| postgresql 16.16 | 100 | 200 | 0 | 66.66 | 186.29 / 348.59 / 367.81 | 238.47 / 454.35 / 457.85 | 219.67 / 275.53 / 276.52 | 643.15 / 743.49 / 743.49 | 1.868 |
| postgresql 16.16 | 500 | 1000 | 0 | 52.6 | 201.92 / 381.24 / 429.73 | 517.36 / 718.79 / 786.58 | 227.18 / 286.6 / 302.84 | 987.19 / 1103.69 / 1117.86 | 9.279 |
| sqlite 3.46.1 | 100 | 200 | 0 | 58.8 | 70.18 / 775.59 / 1501.78 | 427.25 / 935.93 / 1022.59 | 164.4 / 1442.74 / 1621.58 | 827.53 / 1072.93 / 1072.93 | 1.302 |
| sqlite 3.46.1 | 500 | 1000 | 0 | 46.31 | 66.15 / 788.61 / 1492.74 | 589.38 / 2150.81 / 2703.01 | 73.06 / 888.23 / 1833.82 | 1724.66 / 2597.43 / 2636.89 | 5.745 |

**Push** is a healthy agent's report, **Failing push** one with a failing pod. A dashboard read is the cluster list and then the audit check, which are also timed one by one, as is the background analysis each failing push asks for:

| Database | Agents | Cluster list p50 / p95 / p99 (ms) | Audit check p50 / p95 / p99 (ms) | Analyses | Analysis p50 / p95 / p99 (ms) | Analyses done after (s) |
|---|---|---|---|---|---|---|
| postgresql 16.16 | 100 | 107.98 / 321.38 / 334.21 | 126.41 / 313.15 / 329.09 | 30 | 71.67 / 137.28 / 230.57 | 0 |
| postgresql 16.16 | 500 | 213.56 / 437.64 / 519 | 230.69 / 446.62 / 517.35 | 150 | 75.36 / 129.78 / 272.8 | 0 |
| sqlite 3.46.1 | 100 | 63.85 / 409.51 / 446.86 | 326.15 / 575.72 / 584.63 | 30 | 50.98 / 624.46 / 702.25 | 0 |
| sqlite 3.46.1 | 500 | 25.75 / 1315.07 / 1773.08 | 561.89 / 995.98 / 1174.31 | 150 | 66.25 / 687.9 / 988.23 | 0 |

"Analyses done after" is how long after the last request the last analysis was finished: 0 means that they kept up.

Machine: GitHub-hosted `ubuntu-latest` runner, Linux-7.0.0-1024-azure-x86_64-with-glibc2.43, 4 CPUs, Python 3.11.18, no Redis, no AI provider. PostgreSQL ran as a service container on the same runner. SQLite is included for comparison only; production runs on PostgreSQL.

## Compared with the first baseline

PostgreSQL. The first baseline ran on 2 CPUs and without failing pods, this one on 4 CPUs and with them, so this is not a like-for-like comparison.

| Agents | Measure | 2026-12-10 | 2026-12-30 |
|---|---|---|---|
| 100 | Throughput (ops/s) | 44.9 | 66.66 |
| 100 | Push p50 / p95 (ms) | 246.94 / 473.04 | 186.29 / 348.59 |
| 100 | Dashboard read p50 / p95 (ms) | 375.9 / 1507.97 | 238.47 / 454.35 |
| 500 | Throughput (ops/s) | 34.76 | 52.6 |
| 500 | Push p50 / p95 (ms) | 248.18 / 343.67 | 201.92 / 381.24 |
| 500 | Dashboard read p50 / p95 (ms) | 652.22 / 5552.51 | 517.36 / 718.79 |

- **Dashboard reads no longer get slow with the fleet.** At 500 agents their p95 fell from 5.6 s to 0.7 s. Pushes ran on the same machine and changed little, so the faster machine alone doesn't explain it. Since the first baseline the cluster list returns a summary per cluster (issue #163, item 4), and the audit check starts from a signed checkpoint instead of re-hashing the whole log (issue #75, item 17).
- **Pushes are about as fast as before.** The differences are within what two runs on shared runners can show.

## What one run does

`backend/scripts/benchmark_load.py` creates a throwaway org with an admin user, then:

1. **Seeding** (timed separately): registers one cluster per agent through `POST /api/v1/clusters`.
2. **Load**, from a pool of 16 threads:
   - every agent sends `--pushes` telemetry pushes (`POST /api/v1/telemetry/push`) with its own cluster token;
   - `max(4, agents / 2)` dashboard reads run at the same time. One read is `GET /api/v1/clusters?limit=500` followed by `GET /api/v1/audit-logs/verify`, and its latency is the sum of both.
   - **From QA round 6:** a share of the agents (`--fix-share`, 10% by default) report a failing pod in every push. Their clusters are set to `approve` mode, and for each one an operator runs a runbook on the pod (`POST /runbooks/{id}/run`), lists the approvals and approves or rejects the fix. Its latency is the sum of the three (**Fix flow**). Pushes reporting the failing pod are measured as **Failing push**. **Push** stays healthy pushes only, so it compares with the first baseline.
   - Each push with a failing pod queues a background analysis, as in production. The app's own worker runs them in the same process, with the built-in diagnosis. One that fails, is dropped or hasn't run 3 minutes after the last request counts as an error.
   - Afterwards the run checks what the concurrent requests left: one active incident and one fix per failing pod. Any difference counts as an error and is listed (`consistency_problems`).
3. Removes the org's data. With `--purge-audit` it also deletes the org's audit rows, through the logged maintenance path that is refused outside development and test environments.

Each agent, reader and the setup client send from their own client address, so the rate limits measure nothing here. Any non-2xx response is counted under **Errors** and listed by request and status in the JSON (`failed_responses`).

## How to read the numbers

- **The app runs in-process.** FastAPI's `TestClient` calls the app directly, so there is no network, reverse proxy or uvicorn worker pool. The numbers cover the API code, its database work and the database. All of it, PostgreSQL included, shares the runner's CPUs, and the app is one Python process.
- **This is a regression baseline, not a capacity figure.** Shared runners vary from run to run; compare a new run with this one on the same kind of runner, and treat differences of a few tens of percent as noise.
- **Throughput counts both pushes and reads.** The pushes are sent back to back, so throughput is what one Python process managed, not what the agents demand.
- **PostgreSQL versus SQLite.** SQLite has the lower median push latency here (no network round trip, even a local one), but its tail is about three to four times worse at p99, because SQLite allows one writer at a time. PostgreSQL's push latency stays flat from 100 to 500 agents (p95 349 ms, then 381 ms).
- **An analysis with an AI provider takes longer.** Here it is the built-in diagnosis. With a provider, the time its model needs is added, and a worker runs one analysis at a time. The traces of a real server show both (README, "Tracing").

## Findings

1. **500 agents are still about what one API process can take.** Agents push every 15 seconds by default (`--interval`, `POLL_INTERVAL`), so 500 agents send about 33 pushes per second. In the 500-agent PostgreSQL run, one process completed about 40 per second (1000 in 25 s; 28 in the first baseline) while also serving the reads, the fixes and the analyses. That leaves little to spare. This is an estimate from an in-process run, not a measured production limit. Above a few hundred agents, run several API processes behind a load balancer; they need Redis to share the cache and the rate limits.
2. **The per-IP push limit caps agents behind one NAT address at about 30.** `POST /api/v1/telemetry/push` is limited to 120 requests per minute per client IP (`RATE_LIMITS["push"]` in `backend/app/main.py`). An agent pushing every 15 seconds uses 4 of them, so a customer with more than about 30 clusters leaving through one NAT gateway gets 429 responses. Before per-actor addresses were added to the benchmark, it hit exactly this. **Fixed after the first baseline** (issue #75, item 26 part A): pushes are now limited per agent token, with a ceiling of 6000 a minute per address.
3. **The audit check was the slowest read.** It re-hashed the whole log on every call. **Fixed after the first baseline** (issue #75, item 17): it now takes about as long as the cluster list.
4. **The background analysis keeps up.** 150 analyses at 500 agents took 75 ms each (p50) and were done before the last request was.

## Running it again

- **In CI:** Actions › *Load benchmark (PostgreSQL)* › *Run workflow*. Inputs: `agents` (agent counts separated by spaces, default `100 500`) and `pushes` (pushes per agent, default `2`). The table appears in the run's summary and the JSON files in the `load-benchmark-<run id>` artifact. Results recorded before QA round 6 show `-` for Failing push and Fix flow, and those from before 2026-12-30 have no second table. The workflow also runs on pull requests that change the benchmark scripts or the workflow.
- **Locally**, against any database `DATABASE_URL` names (SQLite by default):

  ```bash
  python backend/scripts/benchmark_load.py --agents 100 --pushes 2 --fix-share 0.1 --purge-audit --output result.json
  python backend/scripts/benchmark_summary.py result.json
  ```

To update this baseline, replace the files in `results/` with a new run's artifact, regenerate the tables with `benchmark_summary.py`, and update the date, run and machine above.
