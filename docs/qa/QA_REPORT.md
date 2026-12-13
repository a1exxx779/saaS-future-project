# ZELQORA QA report

A living record of adversarial QA on ZELQORA: what was tested, how, what broke, what was fixed and what is still untested. Add each QA round as a new section under **Rounds**, and keep **Findings** and **Regression inventory** current.

- Started: 2026-12-14, against `main` at `58eec08` (after v4 item 20).
- Method: run the app's code. Findings are labelled **Confirmed** (reproduced by a test or script, with the evidence) or **Potential risk** (read in the code, not reproduced). "PASS" means executed and passed; nothing here is claimed from reading alone.

## A. Summary

The API's access control held up under a sweep of every route. Without credentials, every one of the 100 non-public routes refuses the request. Every role-gated route refuses a lower role, and an admin of one organization reaches nothing of another's by ID. That admin also gets the same answer for another organization's real IDs as for IDs that don't exist.

Three defects were confirmed and fixed:
- a crash on malformed numbers (QA-001);
- a race between two people deciding on the same fix (QA-002);
- one route reporting "not found" with a success code (QA-003).

Large areas are still untested: the frontend under failure, Redis and PostgreSQL concurrency, agent fault injection, load. See section I. The project is **not** shown production-ready by this round; see section J.

## B. Architecture and feature map (verified)

| Area | Where | Notes for testing |
|---|---|---|
| API | FastAPI, 129 routes (`app.routes`), `backend/app/api/*` | Auth: bearer JWT (`get_current_user`), roles viewer < operator < admin from the user's row (`core/rbac.py`), org scoping by `scoped_query` |
| Agent channel | `/telemetry/push`, `/remediation-ack`, `/dry-run-result`, `/agent/handshake`; agent `app/agent/push_agent.py` | Per-cluster token (SHA-256 stored); fixes Ed25519-signed; push payload partly untyped (`List[Any]`) |
| Remediation | `fix_planner`, `remediation_policy`, `remediation_service`, `stale_fixes`, `runbooks` | State machine PENDING_APPROVAL → PENDING → DISPATCHED → COMPLETED/FAILED; REJECTED; EXPIRED |
| Background | `analysis_worker`, poller, scheduled jobs (`app/runtime.py`) | Roles `api`/`worker`/`all`; Redis for the queue, cache, locks and rate limits when set |
| Data | SQLAlchemy 2, Alembic (23 migrations), SQLite in dev/tests, PostgreSQL 16 in CI/compose | `org_id` NOT NULL + FK on tenant tables |
| Integrations | Slack, Alertmanager, PagerDuty, Opsgenie webhooks; outbound alerts; LLM providers; GitOps; cloud pricing | Outbound URLs go through `core/egress.py` |
| Frontend | React 18 + Vite, 17 pages, `frontend/src` | 393 Vitest tests; Playwright E2E incl. axe on every page |

Existing tests: 98 backend test files (about 1,180 tests), 46 frontend test files (393 tests), 4 Playwright specs, the KinD self-heal scenario in CI.

One thing to know about them: `tests/conftest.py` signs **every** backend test in as an admin through a dependency override (`default_auth_override`). A test that doesn't clear it never exercises real authentication. The QA harness clears it, and a sweep there would fail if a route lost its authentication.

## C. Highest-risk areas and test plan

Ordered by impact if broken, and by how little they were covered before.

| # | Area | Risk | This round |
|---|---|---|---|
| 1 | Authentication on every route | Unauthenticated access | **PASS**: sweep of all routes (`test_qa_api_surface.py`) |
| 2 | Roles on every route | Privilege escalation | **PASS**: every `require_role` route vs. each lower role; org admin routes vs. viewer and operator; viewer-writable routes are a reviewed list |
| 3 | Tenant isolation by ID | IDOR across organizations | **PASS** after QA-003: every route with an ID in its path, plus list endpoints |
| 4 | Malformed and hostile input | Crashes, leaked internals | **PASS** after QA-001: 4,945 requests over every POST/PUT/PATCH route |
| 5 | Remediation state machine under concurrency | A fix run against a person's decision | **PASS** after QA-002: approve/reject races |
| 6 | Agent channel: forged, replayed, hostile pushes | Bad data stored, fixes misrouted | Partly: non-finite numbers (QA-007). Existing suites cover tokens, signatures, replay |
| 7 | Concurrency on PostgreSQL (dispatch, policy limits, runbook runs) | Double dispatch, limits exceeded | NOT RUN (QA-008) |
| 8 | Redis unavailable or flapping | Rate limits, queue, cache, locks | NOT RUN in this round (existing tests cover fallbacks) |
| 9 | Frontend under API failure, slow responses, session expiry | Stuck or misleading UI | NOT RUN |
| 10 | Load and resource use | Slow pages, exhausted pools | NOT RUN in this round (baseline: `docs/benchmarks/postgres-baseline.md`) |
| 11 | Helm chart and agent fault injection (kubectl errors, throttling, partial data) | Wrong fixes, agent crash | NOT RUN in this round (`tests/agent_fakes.py`, KinD in CI) |

## D. Findings

### QA-001: a body with NaN, Infinity or a huge number turned a 422 into a 500. MEDIUM, Confirmed, Fixed
- **Module:** request validation (all routes); `backend/app/main.py`.
- **Reproduce:** `POST /api/v1/auth/login` (no sign-in needed) with the body `1e9999`, `NaN` or `{"email": NaN}`.
- **Expected:** 422. **Actual:** 500, `ValueError: Out of range float values are not JSON compliant: inf`.
- **Root cause:** Python's JSON parser reads `NaN`, `Infinity` and overflowing numbers as non-finite floats. FastAPI's default 422 echoes the input, and Starlette's `JSONResponse` refuses to write non-finite floats.
- **Impact:** anyone could make 13 routes answer 500 at will, including sign-in, sign-up, token refresh and the agent push. That means error-log and error-rate noise, and possible alert fatigue. No data was affected.
- **Fix:** a `RequestValidationError` handler giving FastAPI's own 422 body, with non-finite floats written as text. Every other 422 is unchanged.
- **Regression test:** `test_adversarial_bodies_never_break_the_server_or_show_its_internals` (raw bodies `1e9999`, `NaN`, `{"x": -Infinity}`).

### QA-002: two decisions on one fix at once: the later one overwrote the earlier. MEDIUM, Confirmed, Fixed
- **Module:** `backend/app/services/remediation_service.py` (approve, reject).
- **Reproduce:** request R reads a fix waiting for approval. Request A approves it and commits, and the next agent push dispatches it. R then rejects (`tests/test_qa_approval_race.py` replays this exact order).
- **Expected:** the later decision is refused. **Actual:** both succeed, and the status ends as whatever was written last. A fix already sent to the agent was marked REJECTED while the agent ran it, and the audit log recorded both an approval and a rejection.
- **Root cause:** check-then-write. The status was read, checked, then written separately, with no condition at write time.
- **Fix:** the decision is one conditional `UPDATE … WHERE status = 'PENDING_APPROVAL'`. The loser gets 409 and records nothing (no audit entry, no incident event). A fix that was visibly decided already still gets the existing 400.
- **Evidence:** the 4 race tests fail on the original code and pass with the fix.
- **Regression test:** `tests/test_qa_approval_race.py`.

### QA-003: `POST /clusters/{id}/ai-scan` answered 200 for a cluster it couldn't find. LOW, Confirmed, Fixed
- **Module:** `remediation_service.run_autonomous_ai_cluster_scan_service`.
- **Actual:** `200 {"status": "NOT_FOUND", …}` for an unknown ID or another organization's cluster. It was the only ID route that did this, and it leaked nothing: both cases answered the same.
- **Fix:** 404 like every other cluster route. The only caller (`ClusterDetailModal.jsx`) already shows the server's `detail` for an error.
- **Regression test:** `test_another_organizations_admin_reaches_nothing_by_id`.

### QA-004: an unset `ENVIRONMENT` means development. INFORMATIONAL
Development mode turns on several things: open `/metrics` (when no `METRICS_BEARER_TOKEN` is set), the demo login, `create_all` schema creation, and kubeconfig clusters. The backend image and docker-compose both set `ENVIRONMENT=production`, so this only applies when running from source. Consider logging a warning at startup when `ENVIRONMENT` is unset.

### QA-005: `/agent/handshake` says whether any agent token is valid. INFORMATIONAL, Potential risk
The route is public and answers `token_valid` for whatever token it is sent. Agent tokens are random and long, so guessing isn't practical. The unverified point is whether this route falls under the push-denied rate limit. Consider dropping `token_valid` or rate-limiting the route like refused pushes.

### QA-006: test setup signs every test in as an admin. INFORMATIONAL, addressed in the harness
`conftest.default_auth_override` makes `require_current_user` return an admin for every test. Security tests must clear it, and a test that forgets proves nothing about authentication. The QA harness clears it; consider making the override opt-in.

### QA-007: the agent push accepts non-finite numbers. LOW, Potential risk (not reproduced as a failure)
`namespaces` and `nodes` are `List[Any]`, so `1e9999` or `NaN` in usage fields is accepted and stored. Seven pages that read the data back were checked and all answered 200: clusters, cluster detail, trends, fleet summary, cost radar, security audit, metrics. Any new reader of that JSON must tolerate non-finite values; validating the numbers on push would remove the risk.

### QA-008: dispatch reads PENDING fixes and marks them DISPATCHED without a conditional write. LOW, Potential risk
Two pushes from the same cluster at once could dispatch one fix twice. The agent refuses a fix it has already accepted (its replay memory), and one agent normally runs per cluster, so the effect is limited. Not tested on PostgreSQL.

### QA-009: verify routes resolve hostnames that users supply. INFORMATIONAL
With real DNS, fuzzed hostnames made the OIDC, AI and observability verify routes wait on DNS timeouts. The handlers are synchronous and admin-only, so the cost is worker threads held for seconds, not a security issue. The harness disables DNS.

## E. Security assessment (this round)
- **Verified:**
  - authentication on every route;
  - forged, expired, `alg:none`, refresh-type, deleted-user and deactivated-user tokens refused;
  - roles on every role-gated route and the org admin routes;
  - IDOR across organizations on every ID route and list;
  - `/metrics` closed outside development;
  - self-checked public routes (agent, webhooks, MFA, refresh) refuse without their credential;
  - no stack traces or internals in any response to 4,945 hostile bodies.
- **Not verified this round:** CSRF and XSS in the browser, SSRF beyond the existing egress tests, dependency audit (CI runs pip-audit and npm audit), session handling in the browser (tokens are in `localStorage`, a known trade-off).

## F. Performance
Not measured this round. Under hostile input every route answered within 3 s for its whole batch of requests (most under 1 s), with DNS disabled.

## G. Feature interactions
- Approvals × dispatch × decisions by two people: QA-002.
- Runbooks × the AI proposal × the policy's auto mode: covered by item 20's tests (a proposal always waits for approval).
- Not yet: Redis outage during dispatch, worker restart mid-analysis, a user demoted while approving.

## H. Fixes in this round
| Finding | Files | Tests |
|---|---|---|
| QA-001 | `backend/app/main.py` | `test_qa_api_surface.py` |
| QA-002 | `backend/app/services/remediation_service.py` | `test_qa_approval_race.py` |
| QA-003 | `backend/app/services/remediation_service.py` | `test_qa_api_surface.py` |

## I. Remaining work (next rounds)
1. PostgreSQL concurrency (QA-008, policy hourly limits, runbook runs, one open fix per workload), with real threads against the CI Postgres job.
2. Redis failure and recovery for the analysis queue, locks and rate limits.
3. Frontend journeys under failure: 401 mid-session, 500s, slow API, double submits on Approvals and Runbooks.
4. Agent fault injection with `agent_fakes` (kubectl errors, throttling, partial or malformed objects).
5. Load: rerun the benchmark and add approval and runbook traffic.

## J. Production readiness
Not established. The API's access control and input handling are strong under this round's tests. But hosting, backups, PostgreSQL concurrency, Redis failure modes and the frontend under failure are untested here, and the project context lists no production deployment.

## Regression inventory

| Test file | Protects |
|---|---|
| `backend/tests/test_qa_api_surface.py` | Every route: authentication (public list reviewed), roles, viewer-writable list, org admin roles, cross-tenant IDs and lists, hostile bodies (no 5xx, no internals, no slow routes) |
| `backend/tests/test_qa_approval_race.py` | Approve/reject races; a dispatched fix is never marked rejected |

New routes are covered automatically. A new public route must be added to `PUBLIC_ROUTES` with its reason, and a new route a viewer can change something through must be added to `VIEWER_MUTATIONS`.

## Rounds
- **Round 1 (2026-12-14):** discovery, route-wide harness, QA-001 to QA-009.
