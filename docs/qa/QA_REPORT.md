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

Round 2 tested how fixes move between statuses when two writers act at once: overlapping pushes, the poller, resent agent results, two people deciding. Six more races were confirmed and fixed (QA-008, QA-010 to QA-014). Every status change of a fix is now a conditional write, and queueing a fix is serialized per cluster on PostgreSQL.

Round 3 covered the remaining read-then-insert paths and Redis failure:
- Duplicate incidents and runbook links, and lost runbook edits, were confirmed and fixed (QA-015, QA-016).
- With Redis down or not answering, every API request was about 1.5 s slower, `/healthz` included, and an agent push 3 to 6 s slower (QA-018). Redis is now skipped for a few seconds after a failure.
- A Slack replay could pass the replay guard while Redis was down (QA-017).

Round 4 tested the frontend when the API fails, is slow, or is clicked twice:
- With two tabs open when the access token expired, both refreshed with the same single-use refresh token, and the refused one signed every tab out. A rate-limited or failing refresh also signed the user out (QA-021).
- On the Approvals page, Save could write the default policy over a cluster's real one when its policy failed to load, or write the previous cluster's policy after a quick switch (QA-024). A failed load showed "No pending remediation approvals" (QA-022), and Approve could be sent twice (QA-023).
- A runbook editor left open could overwrite a newer version (QA-020); the API now takes the version the editor opened.

Round 5 injected faults into the agent: kubectl failing, throttled, hanging, or answering with something unreadable.
- One failed `kubectl get pods -A`, for example throttled by an overloaded API server, was reported as a cluster with no pods and no errors. The server took it at its word: every open incident closed, every fix waiting for approval expired, and the cluster showed as healthy (QA-025, HIGH). Agent 1.12.0 skips such a scan, and the server ignores that report from older agents.
- A kubectl change that hung stopped the fix on an exception: a failed rollback after it went unreported (QA-026).

Round 6 tested load and the cross-process live events:
- An API process's listener for the other processes' live events never recovered from a connection that died without being closed, as after a Redis failover to a new address or a dropped idle connection: live events from the other processes stopped until a restart (QA-028). It now checks its connection and reconnects.
- The load benchmark now also drives fixes: agents reporting a failing pod, operators running a runbook on it, listing approvals and deciding. No errors, and every failing pod kept one incident and one fix (QA-029).

Large areas are still untested: the frontend in a real browser under failure (E2E), the agent against a real API server under fault (only fakes were used), several API processes behind a load balancer. See section I. The project is **not** shown production-ready by this round; see section J.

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
| 7 | Concurrency on fix statuses and queueing (dispatch, expiry, results, regressions, Slack decisions, policy limits) | Double dispatch, an expired fix run, limits exceeded | **PASS** after QA-008, QA-010 to QA-014 (round 2): `test_qa_fix_state_races.py`; the queueing test runs on PostgreSQL only (CI) |
| 8 | Redis unavailable or flapping | Rate limits, queue, cache, locks | **PASS** after QA-017 and QA-018 (round 3): latency measured with Redis refusing and not answering; `test_qa_redis_outage.py`. Existing tests cover each fallback |
| 9 | Frontend under API failure, slow responses, session expiry | Stuck or misleading UI | **PASS** after QA-020 to QA-024 (round 4), in component and client tests: session refresh across tabs, Approvals (list, decisions, policy), the runbook editor. Not driven in a real browser (E2E NOT RUN) |
| 10 | Load and resource use | Slow pages, exhausted pools | **PASS** for errors and consistency (round 6, QA-029): benchmark with fix and approval traffic, SQLite locally and PostgreSQL in CI. Latency is a regression measure, not a capacity figure. Several API processes and Redis under load NOT RUN |
| 11 | Helm chart and agent fault injection (kubectl errors, throttling, partial data) | Wrong fixes, agent crash | **PASS** after QA-025 and QA-026 (round 5), with faked kubectl: lists refused, throttled, hung, truncated or without items; changes and rollbacks that hang; pods with missing fields. Not run against a real API server under fault; the Helm chart was not tested |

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

### QA-008: two overlapping pushes sent the same fix to the agent twice. LOW, Confirmed, Fixed (round 2)
- **Module:** `backend/app/api/telemetry_routes.py` (`_dispatch_pending_actions_sync`).
- **Reproduce:** push A reads the cluster's PENDING fixes. Push B reads them too, sends them and commits. A then sends them as well.
- **Expected:** each fix is sent once. **Actual:** both pushes returned the fix to the agent, and two DISPATCHED events were recorded.
- **Impact:** limited. The agent refuses a fix it has already accepted (its replay memory), and one agent normally runs per cluster. Two replicas, or a restart that clears the memory, would run it twice.
- **Root cause:** each fix was set to DISPATCHED from the status it was read with, with no condition at write time.
- **Fix:** each fix is claimed with a conditional `UPDATE … WHERE status = 'PENDING'` before it is signed and sent. The same applies to a runbook marked FAILED for an agent too old to run it. A fix another writer moved first is skipped.
- **Regression test:** `test_two_overlapping_pushes_send_a_fix_once`.

### QA-010: expiry and dispatch could both act on one fix: an expired fix was sent, or a sent fix was marked expired. MEDIUM, Confirmed, Fixed
- **Module:** `backend/app/services/stale_fixes.py` (`expire`, `expire_stale_fixes`, `expire_if_stale`), dispatch as in QA-008.
- **Reproduce:** a push expires a waiting fix (it waited too long, its deployment moved on, or its error went away), while another push for the cluster, or the poller, reads the fix as PENDING and sends it. The order can also be reversed.
- **Expected:** one of the two wins. **Actual:** the agent was sent a fix the server had decided must not run, for example a rollback that would undo a newer release. In the other order, a fix the agent was running was shown as EXPIRED and announced as such.
- **Root cause:** `expire()` wrote EXPIRED without checking that the fix was still waiting.
- **Fix:** `expire()` writes only while the fix is still PENDING_APPROVAL or PENDING, and returns whether it did. Callers announce only the fixes they actually expired. Approving a fix that someone else moved meanwhile still gets 409 (QA-002).
- **Regression tests:** `test_a_fix_expired_while_a_push_read_it_is_not_sent`, `test_a_fix_sent_while_expiry_read_it_is_not_marked_expired`.

### QA-011: an agent result resent while the first copy was being recorded counted twice; a timeout could overwrite a result. LOW, Confirmed, Fixed
- **Module:** `backend/app/api/telemetry_routes.py` (`_acknowledge_remediation_db_sync`, `_expire_unreported_actions`).
- **Reproduce, case 1:** the agent resends a result when it gets no answer. When the resend arrives before the first copy commits, both copies pass the "already reported" check.
- **Reproduce, case 2:** the 10-minute "no result came" check reads a DISPATCHED fix, then the agent's result commits.
- **Expected:** a result is recorded once, and a real result is never replaced by "no result came". **Actual:**
  - case 1: two audit entries and two incident events, and the outcome counted twice in the learning feedback;
  - case 2: the agent's COMPLETED was overwritten with UNVERIFIED.
- **Fix:**
  - the result is written only if no report is recorded by then: the SQL form of `_already_reported`. A copy that loses gives the same answer as a resend.
  - UNVERIFIED is written only while the fix is still DISPATCHED.
  - A late result still replaces UNVERIFIED, as before.
- **Regression tests:** `test_a_result_resent_while_the_first_copy_is_recorded_counts_once`, `test_a_result_that_arrives_while_the_fix_times_out_is_kept`, `test_a_late_result_still_replaces_the_timeout`.

### QA-012: a regression seen by two overlapping pushes was counted twice. LOW, Confirmed, Fixed
- **Module:** `backend/app/api/telemetry_routes.py` (`_watch_for_regressions`).
- **Actual:** both pushes marked the fix REGRESSED, recorded two REGRESSED events, and each recorded negative learning feedback for it.
- **Fix:** REGRESSED is written only while the fix is still COMPLETED. **Regression test:** `test_a_regression_seen_by_two_overlapping_pushes_counts_once`.

### QA-013: two decisions in Slack at once: the later one overwrote the earlier. MEDIUM, Confirmed, Fixed
The Slack approve/reject path (`backend/app/services/webhook_integration_service.py`, `apply_slack_action_decision`) had the race fixed on the Approvals page in QA-002; round 1 covered only the page. It now makes the same conditional write: the losing decision gets 409 and records nothing. **Regression test:** `test_of_two_slack_decisions_at_once_the_first_to_commit_wins` (both orders).

### QA-014: two requests queueing a fix on one workload at once both queued one. MEDIUM, Confirmed, Fixed on PostgreSQL
- **Module:** `backend/app/services/remediation_policy.py` (`evaluate_and_queue_remediation`).
- **Reproduce:** two requests for the same cluster queue at once: overlapping pushes, the analysis worker, a person starting a fix or a runbook. Both read "no open fix on this workload" and "under the hourly limit", then both insert.
- **Expected:** one open fix per workload, and the hourly limit holds. **Actual:** two open fixes on one workload (reproduced with two threads; see the evidence below). Two fixes that replace the workload's pods can undo each other, for example an automatic rollback of one reverting the other.
- **Root cause:** check-then-insert with nothing held between the read and the insert.
- **Fix:**
  - On PostgreSQL, a transaction-scoped advisory lock per cluster (`lock_cluster_queue`, the same pattern as the audit chain) is taken before the read. A second request reads only after the first one has committed.
  - The analysis worker now commits after each pod's fix is queued, not once at the end, so the lock isn't held across the next pod's AI call.
- **Not covered:** SQLite (development and tests) is not serialized this way. Production runs PostgreSQL.
- **Evidence:** run unserialized (on SQLite, with the PostgreSQL condition lifted), the test's two threads both queued a fix. On PostgreSQL the test asserts exactly one.
- **Regression test:** `test_two_requests_queueing_on_one_workload_at_once_open_one_fix` (PostgreSQL only; runs in the CI PostgreSQL job).
- **Since round 3:** the function is `lock_cluster` (built on `advisory_xact_lock` in `app/db/locks.py`, same lock name), and opening an incident takes it too (QA-015).

### QA-015: two requests reporting a new failing pod at once opened two incidents, and sent two alerts. LOW, Confirmed, Fixed on PostgreSQL
- **Modules:** `backend/app/api/telemetry_routes.py` (push), `backend/app/services/analysis_worker.py`, `backend/app/services/webhook_integration_service.py` (Alertmanager, PagerDuty, Opsgenie).
- **Reproduce:** a push and the analysis worker, two alert webhooks, or two pushes in the same second read "no active incident for this pod", and both open one.
- **Actual:** two active incidents for one pod, and an alert for each. On-call is paged twice.
- **Root cause:** check-then-insert. A push writes the token's `last_used_at` first, which serializes two pushes on that row, but only when the second has changed. The worker and the webhooks write nothing first.
- **Fix:** the per-cluster lock from QA-014, renamed `lock_cluster`, is taken before the active-incident read. It is one lock for both uses, so it can't be taken in two orders. An Alertmanager webhook that names several clusters takes their locks up front in sorted order, so two webhooks can't deadlock.
- **Not covered:**
  - SQLite (development) is not serialized this way.
  - The poller, which opens incidents for kubeconfig and demo clusters, is not locked: it runs every cluster in one transaction. Its only concurrent writer is an alert webhook for such a cluster.
- **Evidence:** run unserialized on SQLite, two alert webhooks both opened an incident.
- **Regression tests:** `test_two_alert_webhooks_for_a_new_failing_pod_at_once_open_one_incident`, `test_two_pushes_reporting_a_new_failing_pod_at_once_open_one_incident` (both PostgreSQL only).

### QA-016: runbooks: two edits saved at once were both recorded as the same version; two admins could link one error type to two runbooks. LOW, Confirmed, Fixed
- **Module:** `backend/app/services/runbooks.py`.
- **Actual:** two edits read version N; both were saved as N+1, the second replacing the first, with two audit entries for N+1. Two runbooks created or edited at once could pass the "one runbook per error type" check together.
- **Fix:**
  - An edit is a conditional write on the version it read. The later one gets 409 "changed by someone else in the meantime: reload it and edit again", and nothing is recorded.
  - Linking error types takes a per-organization advisory lock (PostgreSQL) before the check.
- **Not covered here:** an editor working from a page loaded long before still overwrote a newer version: the API didn't receive the version the editor saw. Fixed in round 4 (QA-020).
- **Evidence:** the edit test fails on the previous code. Run unserialized on SQLite, two creates linking the same error type both succeeded.
- **Regression tests:** `test_of_two_edits_of_a_runbook_saved_at_once_the_second_is_refused`, `test_an_edit_still_refuses_a_name_another_runbook_has`, `test_two_admins_linking_one_error_type_at_once_link_one_runbook` (PostgreSQL only).

### QA-017: a Slack request replayed while Redis was down passed the replay guard. LOW, Confirmed, Fixed
- **Module:** `backend/app/core/replay_guard.py`.
- **Actual:** with Redis up, a request's one-time claim was stored in Redis only. If Redis then failed, the fallback (this process's memory) had never seen it, so a replay within the 5-minute signature window was accepted, even by the process that handled the original.
- **Impact:** limited. The signature still has to be valid, and a replayed decision now loses to the original (QA-013).
- **Fix:** claims are kept in memory as well. A request is accepted only if it is new to both Redis and this process. The client is created once and reused, instead of on every call.
- **Regression tests:** `test_a_replay_arriving_while_redis_is_down_is_still_refused`, `test_a_replay_seen_only_by_another_process_is_refused_through_redis`.

### QA-018: with Redis down or not answering, every request waited for Redis. MEDIUM, Confirmed, Fixed
- **Modules:** every Redis use on a request: the rate limiter (`main.py`), token revocation (`core/security.py`), login lockout (`api/auth.py`), the response cache (`core/cache.py`), the replay guard, the diagnosis cache and analysis queue (`analysis_worker.py`), diagnosis cache invalidation (`change_tracking_service.py`), live events (`telemetry_routes.py`).
- **Reproduce:** `REDIS_URL` pointing at a server that accepts connections and never answers, or at a closed port. The probe used the real app on a scratch database.
- **Actual:**

  | Request | No Redis configured | Redis not answering |
  |---|---|---|
  | `/healthz` | 3 ms | about 1,450 ms |
  | `GET /clusters` | 5 to 15 ms | about 1,450 ms |
  | Agent push | 18 to 49 ms | 2,900 to 6,300 ms |

  Every Redis call waited for its connect timeout and the client's retries, on every request, with no memory of the last failure. With Kubernetes' default liveness timeout of 1 s, `/healthz` would fail, and pods could be restarted during a Redis outage.
- **Fix:** `app/core/redis_breaker.py`. After a Redis failure, every caller in the process skips Redis for 5 s and uses its existing fallback, as if the call had failed. The first call after that tries again. No fallback changed. The leader lock is not affected: it fails closed on its own.
- **Evidence:** after the fix, only the first request after the failure waits. With Redis not answering: `/healthz` 3 ms, `GET /clusters` 6 to 17 ms, a push 19 to 60 ms.
- **Regression tests:** `test_requests_stay_fast_while_redis_does_not_answer` (a server that never answers), `test_redis_is_tried_again_after_the_cooldown`, `test_redis_is_not_called_while_skipped`; `test_while_redis_is_skipped_the_cache_misses_and_keeps_nothing_in_memory` in `test_v4_shared_cache.py`.

### QA-019: Redis outage, behaviour by design. INFORMATIONAL
Verified by reading, not changed:
- **Analysis queue:** while Redis is down, the API analyses telemetry in its own process, so no job is lost.
- **Login lockout:** counts failures per process.
- **Token revocation:** falls back to the database.
- **Poller:** stops, since its leader lock fails closed. Offline detection and fix expiry on the poller wait for Redis.
- **Live events:** reach only the clients of the process that sent them.
- **Cross-pod event listener after a network partition:** it didn't recover; fixed in round 6 (QA-028).

### QA-020: a runbook editor left open overwrote a version saved meanwhile. LOW, Confirmed, Fixed (round 4)
- **Module:** `backend/app/api/runbook_routes.py`, `backend/app/services/runbooks.py`, `frontend/src/pages/RunbooksPage.jsx`.
- **Steps:** admin A opens runbook version 2 in the editor. Admin B saves it (version 3). A saves.
- **Expected:** A is told the runbook changed. **Actual:** A's save became version 4 and silently dropped B's changes.
- **Root cause:** the save sent no version, so the server's check (QA-016) could only compare with what it had just read itself.
- **Fix:** `PUT /api/v1/runbooks/{id}` takes an optional `version` (at least 1). If it isn't the current version, the answer is 409 "changed by someone else since you opened it (it is now version N): reload it and edit again", and nothing is saved. The editor sends the version it opened and shows the 409. The field is optional, so older clients and scripts keep saving as before; it is ignored on create.
- **Regression tests:** `backend/tests/test_qa_round4_runbook_version.py`; `frontend/src/__tests__/qaRound4FailurePaths.test.jsx` (the editor sends the version and shows the conflict).

### QA-021: two tabs whose session expired together signed the user out; so did a rate-limited refresh. MEDIUM, Confirmed, Fixed (round 4)
- **Module:** `frontend/src/api/client.ts`.
- **Steps:** keep two tabs open past the 60-minute access token, then use both (or let both poll).
- **Expected:** both tabs keep working. **Actual:** each tab got a 401 and sent the same refresh token. Refresh tokens are single-use (`/auth/refresh`), so the second tab's refresh was refused and it cleared the shared tokens, signing every tab out. Separately, any failed refresh (a 429 from the rate limiter, a 503) also cleared the tokens.
- **Root cause:** the tokens are shared by every tab through `localStorage`, but the "one refresh at a time" promise was per tab. A refused refresh was treated as a revoked session whatever the reason.
- **Fix:**
  - Tabs refresh one at a time through the Web Locks API (`navigator.locks`, lock `zelqora-session-refresh`). A tab that gets the lock after another tab replaced the pair uses that pair.
  - Without that API, a refusal after another tab replaced the refresh token is not a sign-out either.
  - A 401 on a request sent with an access token that another tab has since replaced is retried with the stored one, without a refresh.
  - Only a 401 or 403 from `/auth/refresh` signs out; a 429, a 5xx or a network failure leaves the session for the next try.
- **Evidence:** a test with two clients sharing `localStorage` and a server that accepts each refresh token once: on the previous code, one refresh was refused and the user signed out.
- **Regression tests:** `frontend/src/__tests__/qaRound4SessionRefresh.test.js`.

### QA-022: when the approvals couldn't be loaded, the page said there were none. LOW, Confirmed, Fixed (round 4)
- **Module:** `frontend/src/pages/ApprovalsPage.jsx`.
- **Actual:** a 500 or a network failure on `GET /remediations/approvals` left the list empty: "No pending remediation approvals". On a reload that failed, the fixes that were waiting disappeared from the page.
- **Fix:** the page says the list couldn't be loaded, with the server's reason and Try again, and keeps the last list it showed.
- **Regression tests:** `qaRound4FailurePaths.test.jsx` (Approvals page under failure).

### QA-023: Approve and Reject could be sent twice. LOW, Confirmed, Fixed (round 4)
- **Module:** `frontend/src/pages/ApprovalsPage.jsx`.
- **Actual:** while a decision was on its way (a slow API), Approve and Reject stayed active: a double click sent two decisions, or an approve and a reject. The server keeps the first (QA-002), so no fix ran twice, but the user got a confusing error for the second.
- **Fix:** both buttons of that fix are disabled until the answer arrives.
- **Regression tests:** `qaRound4FailurePaths.test.jsx`.

### QA-024: Save on the Approvals page could write the wrong policy to a cluster. MEDIUM, Confirmed, Fixed (round 4)
- **Module:** `frontend/src/pages/ApprovalsPage.jsx`.
- **Steps:** (a) the cluster's policy fails to load (500, network), and an admin clicks Save Policy; or (b) an admin picks cluster A, then cluster B before A's policy arrives, then saves.
- **Expected:** a cluster's policy is only saved from that cluster's loaded policy. **Actual:** (a) the form still held the defaults (mode `approve`, every action), and Save wrote them over the cluster's policy: a cluster set to `off` would start queueing fixes. (b) A's late answer replaced B's in the form, and Save wrote A's policy to B, for example `auto` mode on a cluster meant to need approval.
- **Fix:** answers for a cluster no longer selected are ignored. Save stays disabled until the selected cluster's policy has loaded, and a failed load is shown with Try again.
- **Regression tests:** `qaRound4FailurePaths.test.jsx`.

### QA-025: one failed pod listing closed every incident and expired every fix waiting for approval. HIGH, Confirmed, Fixed (round 5)
- **Module:** `backend/app/agent/push_agent.py` (`run_kubectl_json`, `collect_cluster_telemetry`, `main`), `backend/app/api/telemetry_routes.py`.
- **Steps:** `kubectl get pods -A` fails once (throttled with 429, a timeout, refused, a truncated answer) while a pod has an open incident and a fix waits for approval.
- **Expected:** nothing changes; the server isn't told anything it can't know. **Actual:**
  - The agent reported a cluster with no pods and no errors: `run_kubectl_json` turned any failure into an empty list.
  - The server resolved every open incident ("Resolved by healthy telemetry push"), and the waiting fix expired ("the error it was for went away").
  - The cluster showed `Healthy` with 0 pods, and its stored snapshot was replaced by the empty one, so the next real push was compared with nothing.
  - With no timeout on the list, a hung API server also stopped every scan.
- **Root cause:** a failed list and an empty list were the same answer.
- **Fix:**
  - **Agent 1.12.0:** a list that fails, doesn't answer within 60 s, or isn't a list raises `ClusterUnreadable`. A scan without the pods is skipped and logged, and nothing is pushed: the cluster shows as not reporting until it can read the cluster again. A node list that fails still leaves the scan running, as an agent run by hand may not be allowed to list nodes.
  - **Server, for agents up to 1.11.0:** a push with no pods and an empty workload list is ignored, stored nowhere and not counted as a sign of life. A working agent always lists at least its own pod, so only a failed list looks like that.
- **Evidence:** on the previous code, after the push an agent 1.11.0 makes when its pods list fails, the incident went from `ACTIVE` to `RESOLVED`, the fix from `PENDING_APPROVAL` to `EXPIRED`, and the cluster from `Warning`, 7 pods, 1 problem to `Healthy`, 0, 0.
- **Changed tests:** `test_run_kubectl_json` and `test_agent_kubectl_helpers_and_metrics` asserted that a failed list returns an empty list, the defect itself. They now assert that it raises `ClusterUnreadable` with kubectl's error.
- **Regression tests:** `backend/tests/test_qa_round5_agent_faults.py`.

### QA-026: a kubectl change that hung stopped the fix's report short. LOW, Confirmed, Fixed (round 5)
- **Module:** `backend/app/agent/push_agent.py` (`execute_and_verify_remediation`, `execute_runbook`).
- **Steps:** a restart whose new pods never get ready, then the rollback (`kubectl rollout undo`) doesn't answer within 15 s. Or the change itself doesn't answer.
- **Expected:** the report says the change was made, its pods failed, and undoing it failed too. **Actual:** the timeout was an exception that ended the fix: the report said only that the pods didn't become ready, not that the rollback failed, so the failed version looked undone. A change that hung was reported with Python's exception text, not that it may have been made. In a runbook, the step that hung was missing from the step list.
- **Fix:** a kubectl change that doesn't finish in time is a failed command (`_kubectl_change`): the fix goes on as after any failure, and the report says "timed out after 15 s, so the change may or may not have been made: check the workload before trying again".
- **Regression tests:** `test_qa_round5_agent_faults.py`.

### QA-028: live events from other API processes stopped for good after their Redis connection silently died. LOW, Confirmed, Fixed (round 6)
- **Module:** `backend/app/api/telemetry_routes.py` (`EventBroadcaster`).
- **Steps:** with `REDIS_URL` set and more than one API process, the listener's connection to Redis stops being answered without being closed: Redis fails over to a new address, or a NAT, firewall or load balancer drops the idle connection.
- **Expected:** the listener notices and reconnects. **Actual:** it waited for the next message with no timeout (`pubsub.listen()` blocks indefinitely in redis-py 8). Without traffic to send, TCP never notices a dead peer, so there was no error and no reconnect: each process's users saw only the live events of the process they were connected to (cluster updates, fix statuses) until a restart. Each reconnect also left the previous subscription's connection open, and a publish to an unreachable Redis waited for TCP to give up.
- **Fix:**
  - The listener reads with a 1 s timeout.
  - After 10 s without anything from Redis it sends a PING (its pong is a message). After 30 s without anything it reconnects, logs a warning, and closes the old subscription.
  - The Redis client has a 3 s connect and 5 s reply timeout, so a publish fails fast; the breaker (QA-018) then skips Redis.
- **Evidence:** with a Redis stand-in that stops answering every open connection while accepting new ones, the previous listener never reconnected (no new subscription within 6 s, with the limits scaled down to 0.2 s and 0.8 s), with redis-py 8.1 (RESP2) and 8.2 (RESP3, as in CI). The fixed one reconnects and relays the next event. A quiet but healthy channel keeps its connection.
- **Regression tests:** `backend/tests/test_qa_round6_live_events.py`.

### QA-029: load with fix and approval traffic. INFORMATIONAL
- **Benchmark:** `backend/scripts/benchmark_load.py` now also drives fixes (`--fix-share`, 10% of agents by default; see `docs/benchmarks/postgres-baseline.md`). Afterwards it checks for one active incident and one fix per failing pod and counts any difference as an error.
- **SQLite, locally** (Windows, 20 CPUs, the app in-process, 100 agents, 2 pushes each):

  | Fix share | Errors | Healthy push p50 / p95 / p99 (ms) | Failing push p50 / p95 / p99 (ms) | Fix flow p50 / p95 / p99 (ms) | Dashboard read p50 / p95 / p99 (ms) |
  |---|---|---|---|---|---|
  | 0 (before this round) | 0 | 73.9 / 1140 / 2106 | - | - | 322 / 1304 / 1318 |
  | 10% | 0 | 73.3 / 740 / 2367 | 265 / 2842 / 3394 | 553 / 1416 / 1416 | 351 / 1019 / 1058 |
  | 50% | 0 | 73.1 / 587 / 2470 | 98.4 / 1420 / 2574 | 882 / 1133 / 1861 | 980 / 2042 / 2116 |

  Every run waited for approval on every fix (`run PENDING_APPROVAL`), every decision answered 200, and no failing pod had a second incident or fix. SQLite has one writer at a time, which is where the long tails come from; production runs on PostgreSQL.
- **PostgreSQL 16, in CI** (`Load benchmark (PostgreSQL)` run 49349850774 on PR #147; GitHub-hosted runner, 4 CPUs; 10% fix share, 2 pushes per agent):

  | Agents | Errors | Healthy push p50 / p95 / p99 (ms) | Failing push p50 / p95 / p99 (ms) | Fix flow p50 / p95 / p99 (ms) | Dashboard read p50 / p95 / p99 (ms) |
  |---|---|---|---|---|---|
  | 100 | 0 | 192 / 365 / 386 | 222 / 280 / 294 | 960 / 1160 / 1160 | 292 / 1053 / 1079 |
  | 500 | 0 | 199 / 344 / 411 | 219 / 422 / 433 | 876 / 1185 / 1245 | 573 / 3871 / 3967 |

  No errors and no duplicate incident or fix in either run. Pushes stay flat from 100 to 500 agents, failing ones included, so the per-cluster lock (rounds 2 and 3) adds no visible queueing at this load. The dashboard read p95 at 500 agents is 3.9 s, against 5.6 s in the baseline. The runner had 4 CPUs where the baseline's had 2, so this is not a like-for-like comparison: re-record the baseline before comparing.
- **Not exercised:** every approved fix was still waiting for its cluster's next push when the runs ended (`PENDING`), so signing and sending approved fixes was not measured under load. Several API processes with Redis, a real network and hours-long runs (memory, connection pools) were not measured either.

### QA-030: a frontend test read a dialog's props before React updated them. INFORMATIONAL (test fixed, product behaviour noted)
- **Seen:** CI on PR #147 failed `appDialogs.test.jsx` › "scores the selected cluster, or the first one when none is selected" (expected `c-2`, got `c-1`). The same test passed on the PR's previous run, and the PR changes no frontend code.
- **Cause:** every lazy dialog in `AppDialogs.tsx` shares one `Suspense` boundary with `fallback={null}`. Selecting a cluster mounts the lazy cluster view for the first time. While its chunk loads, React keeps the open dialogs hidden with their previous props, and the test read that copy at once. A slow runner loses the race. Reproduced every time by delaying the cluster view's mocked module by 50 ms.
- **Fix (test only):** the test waits until the dialog shows the new cluster. It still requires both values.
- **Product, not changed:** in the app, selecting a cluster for the first time while a dialog is open hides that dialog until the cluster view's code has loaded (a flash on a fast network, longer on a slow one). A `Suspense` boundary per dialog would avoid it.

### QA-027: agent faults, behaviour by design or not changed. INFORMATIONAL
- **Pods with `null` fields** (`status`, `spec`, `containerStatuses`, a container's `state`) make the scan fail, so nothing is pushed while such a pod exists. A real API server leaves empty fields out instead of sending `null`, so this was not changed (potential risk, not reproduced with a real API server). A pod without `status`, a Pending pod without container statuses and a crashing init container are handled.
- **A node list that fails** reports 0 nodes for that scan (not changed; see QA-025).
- **A result the agent can't send** within its retries (`ACK_RETRY_DELAYS`) is lost; the server marks the fix `UNVERIFIED` after its timeout (by design, item 13).
- **A dry run whose kubectl hangs** is reported as failed; a dry run changes nothing.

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
- **Round 4:** session refresh across tabs (QA-021): only a refusal of the refresh token signs out, and the fix doesn't keep a session the server refused. Refresh tokens stay single-use.
- **Not verified:** CSRF and XSS in the browser, SSRF beyond the existing egress tests, dependency audit (CI runs pip-audit and npm audit). Tokens are in `localStorage`, a known trade-off.

## F. Performance
Round 6: see QA-029, and `docs/benchmarks/postgres-baseline.md` for the recorded baseline. Round 1: under hostile input every route answered within 3 s for its whole batch of requests (most under 1 s), with DNS disabled.

## G. Feature interactions
- Approvals × dispatch × decisions by two people: QA-002, and in Slack QA-013.
- Dispatch × expiry (push and poller) × agent results × the "no result" timeout × regressions: QA-008, QA-010 to QA-012.
- Queueing from pushes × the analysis worker × people starting fixes: QA-014.
- Runbooks × the AI proposal × the policy's auto mode: covered by item 20's tests (a proposal always waits for approval).
- Incidents from pushes × the analysis worker × alert webhooks: QA-015.
- Runbook edits × trigger links × proposals: QA-016.
- Redis outage × rate limits × revocation × lockout × cache × replay guard × queue × live events: QA-017 to QA-019.
- Several tabs × session expiry × the refresh rate limit: QA-021.
- The cluster picker × a slow policy answer × Save: QA-024.
- A failed pod listing × incident resolution × fix expiry × change tracking: QA-025.
- A hung kubectl × rollback × the fix's report × runbook steps: QA-026.
- Pushes reporting failing pods × operators starting and deciding fixes × dashboard reads, under load: QA-029.
- Several API processes × Redis pub/sub × a dead connection: QA-028.
- Not yet: worker restart mid-analysis, a user demoted while approving.

## H. Fixes in this round
| Finding | Files | Tests |
|---|---|---|
| QA-001 | `backend/app/main.py` | `test_qa_api_surface.py` |
| QA-002 | `backend/app/services/remediation_service.py` | `test_qa_approval_race.py` |
| QA-003 | `backend/app/services/remediation_service.py` | `test_qa_api_surface.py` |
| QA-008, QA-011, QA-012 (round 2) | `backend/app/api/telemetry_routes.py`, `claim_fix_status` in `backend/app/services/remediation_policy.py` | `test_qa_fix_state_races.py` |
| QA-010 (round 2) | `backend/app/services/stale_fixes.py` | `test_qa_fix_state_races.py` |
| QA-013 (round 2) | `backend/app/services/webhook_integration_service.py` | `test_qa_fix_state_races.py` |
| QA-014 (round 2) | `backend/app/services/remediation_policy.py`, `backend/app/services/analysis_worker.py` | `test_qa_fix_state_races.py` (PostgreSQL) |
| QA-015 (round 3) | `backend/app/services/remediation_policy.py` (`lock_cluster`), `backend/app/db/locks.py`, `backend/app/api/telemetry_routes.py`, `backend/app/services/analysis_worker.py`, `backend/app/services/webhook_integration_service.py` | `test_qa_round3_races.py` (PostgreSQL) |
| QA-016 (round 3) | `backend/app/services/runbooks.py` | `test_qa_round3_races.py` |
| QA-017, QA-018 (round 3) | `backend/app/core/redis_breaker.py`, `backend/app/core/replay_guard.py`, and the Redis callers listed under QA-018 | `test_qa_redis_outage.py`, `test_v4_shared_cache.py` |
| QA-020 (round 4) | `backend/app/api/runbook_routes.py`, `backend/app/services/runbooks.py`, `frontend/src/pages/RunbooksPage.jsx` | `test_qa_round4_runbook_version.py`, `qaRound4FailurePaths.test.jsx` |
| QA-021 (round 4) | `frontend/src/api/client.ts` | `qaRound4SessionRefresh.test.js` |
| QA-022 to QA-024 (round 4) | `frontend/src/pages/ApprovalsPage.jsx`, `frontend/src/index.css` | `qaRound4FailurePaths.test.jsx` |
| QA-025 (round 5) | `backend/app/agent/push_agent.py` (1.12.0), `backend/app/api/telemetry_routes.py`, `backend/app/services/agent_versions.py` | `test_qa_round5_agent_faults.py`, `test_pre_p3_pr_g_push_agent.py`, `test_p1_coverage_agent.py` |
| QA-026 (round 5) | `backend/app/agent/push_agent.py` | `test_qa_round5_agent_faults.py` |
| QA-028 (round 6) | `backend/app/api/telemetry_routes.py` | `test_qa_round6_live_events.py` |
| QA-030 (round 6, a flaky test) | `frontend/src/__tests__/appDialogs.test.jsx` | the test itself |
| QA-029 (round 6, the benchmark) | `backend/scripts/benchmark_load.py`, `backend/scripts/benchmark_summary.py`, `docs/benchmarks/postgres-baseline.md` | `test_qa_round6_load_benchmark.py`, `test_v4_load_benchmark.py` |

## I. Remaining work (next rounds)
1. The round 4 journeys in a real browser (Playwright, a backend that fails on demand), and the other pages under failure.
2. The agent against a real API server under fault (KinD with the API server paused or throttled by API Priority and Fairness), and the Helm chart's install and upgrade paths.
3. Several API processes behind a load balancer with Redis, under load and for hours (memory, connection pools, live events across processes).

## J. Production readiness
Not established. The API's access control and input handling are strong under this round's tests. But hosting, backups and several API processes are untested here, load only in one process and agent faults only with a faked kubectl, and the project context lists no production deployment.

## Regression inventory

| Test file | Protects |
|---|---|
| `backend/tests/test_qa_api_surface.py` | Every route: authentication (public list reviewed), roles, viewer-writable list, org admin roles, cross-tenant IDs and lists, hostile bodies (no 5xx, no internals, no slow routes) |
| `backend/tests/test_qa_approval_race.py` | Approve/reject races; a dispatched fix is never marked rejected |
| `backend/tests/test_qa_round3_races.py` | Incidents opened by two requests at once (pushes, alert webhooks; PostgreSQL), runbook trigger links (PostgreSQL), runbook edits saved at once, name conflicts on edit |
| `backend/tests/test_qa_redis_outage.py` | Request latency with Redis not answering, the breaker's cooldown and skip, replays while Redis is down |
| `backend/tests/test_qa_round6_live_events.py` | The cross-process live-event listener reconnects after its Redis connection silently dies, and keeps a quiet one |
| `backend/tests/test_qa_round6_load_benchmark.py` | The benchmark's fix traffic: runs, approvals, decisions, and its check for duplicate incidents and fixes |
| `backend/tests/test_qa_round5_agent_faults.py` | Agent scans whose pod list fails, hangs or is unreadable push nothing; the server ignores that push from older agents; kubectl changes and rollbacks that hang are reported |
| `backend/tests/test_qa_round4_runbook_version.py` | Runbook saves based on an older version are refused; saves without a version still work |
| `frontend/src/__tests__/qaRound4SessionRefresh.test.js` | Session refresh across tabs: one refresh at a time, another tab's pair is used, only a refusal signs out |
| `frontend/src/__tests__/qaRound4FailurePaths.test.jsx` | Approvals: load errors, one decision per click, policy Save only for the loaded cluster; the runbook editor's version and conflict |
| `backend/tests/test_qa_fix_state_races.py` | Two writers on one fix: overlapping dispatch, expiry against dispatch (both orders), resent results, the "no result" timeout against a result, regressions, Slack decisions; queueing on one workload (PostgreSQL) |

New routes are covered automatically. A new public route must be added to `PUBLIC_ROUTES` with its reason, and a new route a viewer can change something through must be added to `VIEWER_MUTATIONS`.

## Rounds
- **Round 1 (2026-12-14):** discovery, route-wide harness, QA-001 to QA-009.
- **Round 2 (2026-12-14):** concurrency on fix statuses and queueing; QA-008 confirmed and fixed, QA-010 to QA-014. Each race replayed deterministically: the first writer pauses after its read while the second commits. 8 of the new tests fail on the previous code.
- **Round 3 (2026-12-14):** the remaining read-then-insert paths and Redis failure; QA-015 to QA-019. Redis latency measured with a server that never answers and with a closed port. 4 of the new tests fail on the previous code. The others run on PostgreSQL only (their harness reproduces each duplicate when run unserialized) or check behaviour that was already correct.
- **Round 4 (2026-12-14):** the frontend under failure: session expiry across tabs, 500s, a slow API, double clicks; QA-020 to QA-024. Component and client tests with a mocked API; a real browser was not used. 13 of the new tests fail on the previous code; the others check that compatible behaviour stays (creating a runbook, saving without a version, a refused refresh still signing out).
- **Round 5 (2026-12-14):** agent fault injection with a faked kubectl; QA-025 to QA-027. 10 of the 12 new tests fail on the previous code; the 2 others check that a readable scan, and one whose node list fails, are still reported.
- **Round 6 (2026-12-14):** load with fix and approval traffic, and the live-event listener after a partition; QA-028 and QA-029. The partition test fails on the previous code; the quiet-channel test passes on both, as it should. The benchmark's own tests cover the new traffic.
