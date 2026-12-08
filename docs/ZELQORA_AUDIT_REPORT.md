# ZELQORA — Full-Stack Audit & Improvement Strategy

> [!IMPORTANT]
> **Historical Archive Notice (Point-in-Time Snapshot — PR #19 / `6215172`):**
> This report documents an early pre-hardening audit conducted on `2026-11-14` prior to the **P0, P1, P2, and Pre-P3 (Audit v4) Hardening Roadmaps** (#48, #63). Findings below (including multi-tenant RBAC, Fernet secret encryption, SSRF IP-pinned transports, sandboxed kubeconfig parsing, OIDC SSO with PKCE/JWKS, append-only v2 SHA-256 hash-chained audit logs, TypeScript/design-token foundation, and live closed-loop KinD/Postgres CI gates) have since been remediated on `main`. Keep this document solely as historical engineering provenance.

**Date:** 2026-11-14 · **Branch audited:** `feat/autonomous-ai-hardening-and-persistence` (PR #19, based on `main` @ `6215172`)
**Method:** read-only source inspection + `pytest --cov` (coverage file written to `%TEMP%`, no project files modified) + one web lookup for competitors. No browser/runtime/load testing and no exploit attempts were performed.

**Legend:** ✅ **Verified** = read directly in code/config or measured · ⚠️ **Potential** = plausible from code, needs runtime test · ❓ **Unknown** = could not be established from the repo.

> [!NOTE]
> The prompt refers to "AegisCore" and endpoint-security competitors (Wazuh, CrowdStrike…). The repository is **ZELQORA** (`k8s-pulse`), a **Kubernetes fleet observability / AI-SRE** product, not an endpoint-security product. I benchmarked it against Kubernetes AI-SRE tools instead. If AegisCore is a different project, this audit does not cover it.

---

## 1. Executive Summary

ZELQORA is a **demo-grade MVP with a genuinely good core idea** (outbound push agent → fleet dashboard → AI diagnosis → closed-loop remediation) wrapped in a lot of **presentation-layer features that are not backed by real data**, and with **no effective authentication or authorization on the privileged parts of the API**.

| Dimension | Honest state |
|---|---|
| Core telemetry path (agent → `/telemetry/push` → UI via SSE) | **Real and working** for agent-connected clusters |
| Closed-loop remediation (agent path) | **Real**, with verification ack, cooldown guard — but see §5 (REST path fabricates success) |
| Security | **Not deployable to the internet in current state.** Verified unauthenticated command execution surface, hard-coded credentials, plaintext kubeconfig/API-key storage |
| "Enterprise" reporting (SLA/FinOps/Security audit/GitOps drift/Trends) | **Largely mocked, heuristic, or random** — and labelled as ISO 27001/SOC2/CIS-style in places |
| Tests | **82 passed, 67 % line coverage (measured)** — but the lowest-coverage modules are the real Kubernetes paths (collector 35 %, poller 34 %, notifier 37 %) while fake modules show 100 % |
| Ops/DevOps | CI exists and is reasonable; deploy is ungated; Docker/Helm artifacts are **inconsistent with the code** |

**Maturity: early prototype / pre-alpha for production.** Strong demo, weak product trust.

> [!WARNING]
> **Disclosure — defects I introduced in my own earlier PRs** (found during this audit):
> 1. **PR #19 `poller.py`**: the new pull-cluster "auto-heal" calls `execute_self_healing()`, which **does not run `kubectl`** (it returns a canned `SUCCESS` dict). It then writes a `COMPLETED` `RemediationActionDB` row. This records remediation that never happened. **Should be reverted/fixed.**
> 2. **PR #19 settings persistence** stores the BYO-AI **API key in plaintext** in `system_settings`.
> 3. **PR #19 `agent/main.py`**: the Docker image (`python:3.11-slim`) has **no `kubectl`**, so the "unified agent" exits immediately in the container; the Helm chart also passes `SAAS_URL`/`CLUSTER_TOKEN`/`POLL_INTERVAL` while the agent reads `SERVER_URL`/`AGENT_TOKEN`/`SCAN_INTERVAL`. My PR description overstated Docker support.
> 4. **PR #19 workloads**: only `GET /clusters` returns `workloads`; `GET /clusters/{id}` (`get_cluster_detail`) does not.
> 5. **PR #18** closed-loop verification is undermined by pre-existing code that marks incidents `RESOLVED` immediately (§5, F-REM-2).

---

## 2. Technology Stack (verified)

| Layer | Tech | Notes |
|---|---|---|
| Backend | Python 3.11 (Docker) / 3.13 (local), FastAPI, Uvicorn, SQLAlchemy 2, Pydantic 2, APScheduler, httpx, PyJWT, bcrypt, `kubernetes` client | `backend/requirements.txt` uses unpinned `>=`; includes `pytest`, `ruff` in the runtime image; `passlib` unused |
| DB | SQLite (default, WAL) / PostgreSQL 16 (compose) | Alembic has only `001`, `002`; runtime uses `Base.metadata.create_all` + ad-hoc `ALTER TABLE` |
| Cache / pub-sub | In-process `InMemoryCache`; optional Redis pub/sub for SSE | |
| Frontend | React 18, Vite 5, plain **JavaScript** (no TS), `lucide-react`, `xterm.js` | No router, no state library, **no lint, no unit tests** |
| Agent | Zero-dep Python + `kubectl` CLI, 4 copies in repo | `agent.py`, `agent/main.py`, `backend/app/agent/push_agent.py`, `backend/agent.py` (14-line stub) |
| Infra | Docker, docker-compose, Helm chart `charts/k8s-pulse-agent`, GitHub Actions (CI, deploy to GHCR, release-please, Renovate) | |
| Tests | pytest (82), Playwright E2E, KinD live E2E job in CI | `test-results/` (failed Playwright run) is **committed to git** |

---

## 3. Feature Inventory & Implementation Status

| # | Feature | Status | Evidence / assessment |
|---|---|---|---|
| 1 | Outbound push agent telemetry (nodes, pods, issues, namespaces, logs, events, real CPU/RAM) | ✅ **Fully implemented** | `push_agent.py::collect_cluster_telemetry`; uses `kubectl top`. Redacts secrets from logs with regex (best-effort) |
| 2 | Per-cluster dynamic agent tokens (`zq_live_…`, SHA-256 hashed) | ⚠️ **Partially** | Good design, **defeated by legacy-token fallback** (F-SEC-4) |
| 3 | SSE live updates | ✅ Implemented, ❌ **unauthenticated** | `GET /stream/events` streams all clusters' data to anyone |
| 4 | Direct kubeconfig mode | ⚠️ **Partially / risky** | `collector.py` (35 % covered) **silently falls back to mock data** on any connection error (`is_mock = True`) → fake data shown as live |
| 5 | Demo / mock clusters | ✅ Works | Intentional; `MOCK_K8S_MODE` env is **defined but never read** |
| 6 | Built-in AI diagnosis (`ai_copilot.py`) | ⚠️ **Rules engine, not AI** | ~83 lines of keyword/status matching + regex over log tail. Useful, deterministic, honest value; marketed as "AI" |
| 7 | BYO-LLM diagnosis & chat (`ai_gateway.py`) | ✅ Implemented (52 % covered) | OpenAI-compatible endpoints; LLM called **inline in request path** (F-PERF-3) |
| 8 | Auto-heal on push (agent path) | ✅ Implemented | Queue → dispatch in push response → agent runs `kubectl` → verify → `/remediation-ack` → SSE; cooldown guard (2 / 10 min) |
| 9 | Manual self-heal REST (`POST /clusters/{id}/self-heal`) | ❌ **Fabricated result** | `execute_self_healing` never executes; incidents marked `RESOLVED` on fake success (F-REM-2) |
| 10 | Pull-cluster auto-heal in poller (PR #19) | ❌ **Broken (my defect)** | See disclosure |
| 11 | Web terminal (REST + WebSocket) | ⚠️ **Mixed real/fake + dangerous** | Executes real binaries on the **backend host** (F-SEC-2) and otherwise synthesizes `kubectl` output from DB plus **hard-coded fake pods** (`coredns-7c65d6cfc9-w82la`, `postgres-db-primary-0`, `payment-api … OOM Risk`) |
| 12 | `self-heal` / `diagnose-cluster` terminal builtins | ⚠️ `diagnose-cluster` real telemetry (PR #18); `self-heal` **fake** (resolves all incidents, prints "SUCCESS") | `terminal_routes.py` |
| 13 | Security Audit (`security_audit.py`) | ❌ **UI-only / misleading** | Relabels crashing pods as "findings"; no image scanning, no CIS, no securityContext/RBAC checks; `critical_vulnerabilities: 0` hard-coded |
| 14 | Cost Radar | ⚠️ **Heuristic** | `(requested − used) × 24.0` "USD"; constant is not sourced from any pricing API; docstring promises orphaned PVs/storage — **not implemented** |
| 15 | 24h metric trends | ❌ **Mocked** | `metrics_trend.py` uses `random.uniform` — no time-series storage exists |
| 16 | Metrics purge | ❌ **Fake** | `purge_expired_metrics` returns `random.randint(0, 50)`; there are no metrics tables |
| 17 | GitOps drift | ❌ **Mocked** | Compares nothing with Git; flags every failing pod as "drift". `git_commit_head` is the *backend host's* local `HEAD`. Repo/branch config (`git ls-remote`) is real, but only for branch discovery |
| 18 | Executive report / SLA | ⚠️ **Partially real** | MTTR/uptime from `IncidentDB` (PR #18). But availability tiers `100/99.98/99.92/98.40`, `mttd = 3.8`, `crashes_prevented = 4` (mock), FinOps "waste prevented" = `nodes×350 + pods×15`, `security_compliance = 96.8`, and Markdown header "**ISO 27001 / SOC2 Type II**" are **constants/labels with no basis** |
| 19 | Alerts (Slack/webhooks, personas) | ⚠️ Partially (notifier 37 % covered) | `POST /alerts/test` returns "success" in simulation mode for `example.com` URLs; Slack URL stored in browser `localStorage` |
| 20 | Auth (register/login/me, JWT) | ⚠️ **Partially** | Works; **optional everywhere**, no RBAC/roles, no org/tenant model |
| 21 | Prometheus `/metrics` | ⚠️ Minimal | 3 gauges, unauthenticated |
| 22 | Helm agent chart | ❌ **Broken / inconsistent** | Env var names mismatch; image has no `kubectl`; RBAC is read-only so remediation cannot work; default `clusterToken: secret-token-change-me` is accepted as a **legacy token for any cluster** |
| 23 | 3D "Fleet Universe", orbit HUD, audio FX, splash, landing/demo | UI extras | ~1,550 lines (`FleetUniverse3D`, `FleetUniverseOrbit`, `InUniverseClusterHUD`, `audioFx`) with no operational value; adds bundle weight and maintenance |
| 24 | Dead code | — | `backend/app/api/ingest.py` (insecure duplicate `/telemetry/push`, **not mounted**), `backend/agent.py`, `settings.MOCK_K8S_MODE`, `settings.CORS_ORIGINS` |

**Redundant/duplicated:** 4 agent copies maintained by hand (`agent.py` hash ≠ `push_agent.py` hash — may be line-endings only; ❓ needs diff); two duplicate remediation entry points (REST heal vs auto-heal); `get_cluster_detail` and `list_clusters` duplicate ~60 lines of overview-building code.

---

## 4. Strengths (what is genuinely good)

1. **Outbound-only agent architecture** (no inbound firewall holes, works for private VNets) — the right model, and it's already implemented end-to-end.
2. **Closed-loop verification design**: action → ack → incident resolution → SSE, with cooldown/escalation, idempotent dedup of pending actions.
3. **Real telemetry depth**: logs tail, events, `kubectl top`, namespace request-vs-usage; secret redaction.
4. **Token model** (hashed, prefix-only display, rotation) — correct pattern, just bypassed.
5. **Reasonable engineering hygiene**: router split, Alembic scaffold, ruff in CI, pytest CI, KinD live E2E job, release-please, Renovate, WAL-mode SQLite, Postgres pooling config.
6. **Redis-backed SSE fan-out** option (horizontal readiness for events).
7. **Fast deterministic fallback** when no LLM is configured (works offline, predictable).

---

## 5. Weaknesses

### Functional / honesty
- **F-REM-2 ✅** `ops_routes.trigger_self_healing` marks matching incidents `RESOLVED` right after the *fabricated* `SUCCESS`, **before** any agent has acted. For live agent clusters this makes the dashboard say "healed" while the pod is still crashing.
- **F-TRUST ✅** Reports contain constants presented as measurements, and compliance labels (ISO 27001/SOC2) with no controls behind them. For a product sold on trust, this is a liability.
- **F-MOCK ✅** Silent mock fallback for direct-mode clusters.
- **F-REM-3 ✅** The built-in remediation vocabulary is fixed (`restart`, `scale_memory` → hard-coded `1024Mi/512Mi`) — it does not look at current limits, so it can **lower** a limit that was already higher.

### Architecture
- No tenant model: `owner_id` is nullable; anonymous callers get **all** clusters; ops routes ignore ownership.
- Business logic lives in route files (`ops_routes.py` 697 lines, `telemetry_routes.py` 644, `terminal_routes.py` 624). `telemetry_routes.push` does auth, LLM calls, incident creation, remediation queueing, persistence, SSE broadcast and dispatch in one function.
- Telemetry stored as one `raw_telemetry_json` TEXT blob per cluster, overwritten each push → **no history**, so trends/MTTR-by-pod/regressions cannot be real.
- Schema management is split: `create_all` + ad-hoc `ALTER TABLE` + Alembic (which lacks `system_settings` — verified: only `001`, `002` exist).
- Singleton in-process state (`_AI_CONFIG`, `_GITOPS_CONFIG`, `response_cache`, rate limiter, `_AI_DIAG_CACHE`) breaks under >1 replica; APScheduler poller would run N times.

### Frontend
- JavaScript only; `ClusterDetailModal.jsx` **1,175 lines**, `FaqPage.jsx` 844, `AiChatWindow.jsx` 648, `SettingsPage.jsx` 624, `App.jsx` 530 (tab state, no router → no deep links/back button).
- `Authorization` header is attached **only** in `hooks/useClusters.js`; every other `fetch` (settings, heal, terminal, reports) is unauthenticated even when logged in.
- Hard-coded fallback workload list (`baseHealthyWorkloads`) still shown for non-agent clusters.
- Mixed inline-style everywhere; no design tokens beyond `index.css`; no lint, no component tests.

### DevOps
- `deploy.yml` triggers on every push to `main` and pushes `:latest` **without depending on CI success**.
- Containers run as root; no HEALTHCHECK; single uvicorn worker.
- `docker-compose.yml`: Postgres `postgres_secret` on public port 5432, Redis (no auth) on 6379, no `JWT_SECRET_KEY` (→ public default secret), `MOCK_K8S_MODE=true`.
- `frontend/nginx.conf` has **no `/api` proxy**; only Vite dev/preview proxy `/api`. ✅ Verified from config ⇒ the compose frontend on `:3000` will receive `index.html` for API calls (⚠️ runtime confirmation recommended).
- A failed Playwright run is committed (`test-results/.last-run.json`: `status: failed`, 6 failed tests). ❓ Current CI status unknown.

---

## 6. Security Assessment

### 6.1 Verified findings

| ID | Severity | Finding | Evidence |
|---|---|---|---|
| **F-SEC-1** | **Critical** | **No authentication on privileged endpoints.** Grep of all routers: only `/auth/me` requires a user. Unauthenticated: `POST /terminal/exec`, `WS /terminal/ws`, `POST /clusters/{id}/self-heal`, `/ai-scan`, `POST /gitops/config`, `/gitops/repository/connect`, `POST /settings/ai-config`, `/system/purge-metrics`, `/k8s/events-webhook`, `POST /telemetry/remediation-ack`, `POST /alerts/test`, `GET /stream/events`, `GET /clusters/{id}` | `ops_routes.py`, `report_routes.py`, `terminal_routes.py`, `telemetry_routes.py` — no `Depends(require_current_user)` |
| **F-SEC-2** | **Critical** | **Host command execution via terminal.** `allowed_system_binaries` includes `python`, `curl`, `docker`, `git`, `kubectl`, `helm`; args are passed straight to `subprocess.run(shlex.split(cmd))`. `is_command_safe` is a small deny-list that does not block `python -c …` / `docker run -v /:/h …`. Combined with F-SEC-1 this is **unauthenticated code execution on the backend host** (and access to its kubeconfig/DB). *Not tested, by design.* | `terminal_routes.py` L22-61, L250-269 |
| **F-SEC-3** | **Critical** | **Argument injection in remediation.** Agent runs `["kubectl","delete","pod",pod,"-n",ns]` with `pod`/`ns` taken from the server task without validation. `pod_name=--all` is a valid kubectl flag → deletes all pods in the namespace. `pod_name` is attacker-controllable via unauthenticated `self-heal?pod_name=…` or via spoofed telemetry. *Not exercised.* | `push_agent.py::execute_and_verify_remediation`; `ops_routes.trigger_self_healing` |
| **F-SEC-4** | **Critical** | **Hard-coded agent credentials accepted for any cluster.** If no dynamic token matches, tokens `zelqora-agent-secret-token-v1`, or any starting with `secret-` / `test-`, are accepted for **any `cluster_id`**. The secret is in source and printed in the Settings page; the Helm default `secret-token-change-me` matches. Effects: spoof/overwrite any cluster, and **steal/dequeue its pending remediation tasks** (they are flipped to `DISPATCHED`). | `telemetry_routes.py` token block (~L247-295) |
| **F-SEC-5** | **High** | **JWT secret default** `k8s_pulse_super_secret_jwt_key_2026`; compose does not set `JWT_SECRET_KEY`. Anyone can forge tokens on a default deployment. 7-day tokens, no refresh/revocation. | `core/security.py` L7 |
| **F-SEC-6** | **High** | **Cluster credentials stored in plaintext.** `ClusterDB.kubeconfig_content` is a plain `Text` column holding full kubeconfigs; agent clusters store the literal `"agent-push"` as a mode flag (overloaded field). | `db/models.py`, `cluster_routes.register_cluster` |
| **F-SEC-7** | **High** | **AI key exfiltration/SSRF chain.** Unauthenticated `POST /settings/ai-config` can change `base_url` while keeping the stored `api_key` (`api_key=None` is ignored); subsequent AI calls send `Authorization: Bearer <stored key>` to the new URL. `POST /alerts/test` also performs server-side requests to arbitrary URLs. | `ai_gateway.update_ai_config`, `call_custom_ai_copilot` L263-266; `report_routes.send_test_alert` |
| **F-SEC-8** | **High** | **Tenant isolation absent.** Anonymous `GET /clusters` returns every cluster; `owner_id IS NULL` clusters visible to all users; ops routes never check ownership. | `cluster_routes.list_clusters` |
| **F-SEC-9** | **Medium** | **AI key persisted in plaintext** (introduced by my PR #19). | `models.save_persisted_setting` |
| **F-SEC-10** | **Medium** | **Rate limiter is bypassable/unsound**: in-memory per process, keyed by socket IP (behind a proxy all users share one bucket; no `X-Forwarded-For` handling), unbounded dict, and a production code branch granting `testclient`/`test` IPs 2000 req/min. | `main.py` L23-53 |
| **F-SEC-11** | **Medium** | **CORS `*` with `allow_credentials=True`**, hard-coded in `main.py` (`settings.CORS_ORIGINS` unused). Impact limited today because auth is a Bearer header, not a cookie. | `main.py` L112-118 |
| **F-SEC-12** | **Medium** | **Weak account security**: `UserRegister` has no email validation, no password policy, no lockout/MFA/email verification; token stored in `localStorage` (XSS-stealable). | `schemas.py`, `auth.py`, `AuthModal.jsx` |
| **F-SEC-13** | **Medium** | **No audit trail with actor.** `RemediationActionDB` and terminal usage record *what*, never *who*; no immutable audit log. | `models.py` |
| **F-SEC-14** | **Medium** | **Agent distribution integrity**: `GET /agent.py` served as plain text for `curl \| python3`; no signature/hash/version pinning; agent runs with whatever kubeconfig the host has (typically admin). | `main.py::download_agent_script` |
| **F-SEC-15** | **Low** | Unauthenticated `/metrics`, `/docs`, `/openapi.json`; `readyz` returns raw DB exception text (info disclosure). | `main.py` |

### 6.2 Potential risks (need runtime validation)
- ⚠️ **Stored XSS via LLM output**: `AiChatWindow.jsx` L364 renders model text with `dangerouslySetInnerHTML` after only a `**bold**` regex. Pod log tails are fed to the LLM, so a hostile container log can attempt prompt injection → HTML in an operator's browser → `localStorage` token theft. The sink is verified; exploitability depends on model behaviour.
- ⚠️ **Prompt injection → destructive action**: LLM `action_type` is normalised to a fixed enum (good), but pod/namespace strings are not validated (see F-SEC-3).
- ⚠️ **Unbounded SSE queues** (`asyncio.Queue()` without maxsize) → memory growth with slow clients.
- ⚠️ **Dependency vulnerabilities**: unpinned `>=` ranges, no lockfile for backend, no `pip-audit`/`npm audit` in CI. ❓ Not scanned (would require installing tooling).
- ⚠️ Compose-exposed Postgres/Redis with default credentials.

### 6.3 What I could not assess
TLS termination, secret management in actual deployments, SQL injection (SQLAlchemy ORM used throughout; no raw string SQL seen in files read — ❓ not exhaustively verified), CSRF (not cookie-based), file uploads (none seen), agent mTLS (not present).

---

## 7. Architecture Assessment

**Keep:** FastAPI + SQLAlchemy + Postgres; React + Vite; outbound agent model; SSE + Redis fan-out; token-hash scheme; Alembic.
**Change:**
1. **AuthN/Z as a middleware-level default** (deny-by-default router dependencies), roles (`viewer/operator/admin`), `org_id` on every table.
2. **Remediation as a first-class domain service** with a policy engine (allow-list of actions, namespace allow/deny, approval mode, max blast radius, cooldown), actor attribution, and a single execution path. Delete the fake REST/terminal "success" paths.
3. **Split `telemetry push`** into: authenticate → persist snapshot → enqueue analysis job (async worker) → return. **Never call an LLM in the agent's request path.**
4. **Time-series storage**: store per-push samples (Timescale/Postgres partitioned table) or integrate Prometheus; derive trends/SLA from stored data.
5. **Secrets**: encrypt kubeconfigs/API keys at rest (envelope encryption via KMS/Fernet key from env), remove plaintext copies.
6. **One agent codebase**, packaged as a proper image with `kubectl` (or the official Kubernetes client), signed releases, and a Helm chart with *separate* read-only and opt-in remediation RBAC.

**Do not do:** microservices, service mesh, or Kubernetes for the control plane — a single FastAPI service + worker + Postgres + Redis is sufficient for the foreseeable scale.

---

## 8. UI/UX Assessment

> Based on source inspection only; no visual/runtime/a11y testing was performed ❓.

- **Positive:** consistent dark theme variables, clear empty/healthy states (`Zero pod crashes…`), loading banners, ErrorBoundary exists, instant SSE feedback.
- **Trust problems:** data that looks real but is mocked (trends, GitOps drift, security grade, "ISO/SOC2", FinOps $). Replace with explicit **"No data yet / Demo data"** badges. Hard-coded healthy workloads for non-agent clusters should be labelled or removed.
- **Navigation:** state-based tabs without a router → no URLs per cluster/incident, no back button, no shareable incident links. Adopt `react-router`.
- **Information architecture:** `ClusterDetailModal` is a 1,175-line modal doing 5 jobs; move to a full **Cluster page** with tabs (Overview, Workloads, Incidents, Remediation history, Agent/Security).
- **Missing flows:** onboarding wizard (install agent → verify handshake → first data), incident detail page with timeline (detected → diagnosed → action → verified), remediation approval inbox, audit log page.
- **Noise:** 3D universe/orbit/audio effects compete with operational density; keep behind an optional "showcase" route.
- **Accessibility (⚠️ to test):** modals built from `div`s with inline styles — check focus trap, `role="dialog"`, keyboard nav, contrast of muted text on dark cards, motion preferences for animations/audio.

---

## 9. Performance & Scalability

### Measured
| Metric | Result |
|---|---|
| Backend tests | **82 passed in 47.5 s** (local, Windows, Python 3.13) |
| Line coverage | **67 %** (3,122 stmts / 1,019 missed): `collector.py` 35 %, `poller.py` 34 %, `notifier.py` 37 %, `push_agent.py` 43 %, `ai_gateway.py` 52 %, `cluster_routes.py` 59 % |
| Frontend production bundle | **822.78 kB JS (208.19 kB gzip)** single chunk, Vite warns >500 kB; no code-splitting |

### Verified by code, not benchmarked
- **F-PERF-1** `response_cache.clear()` runs on **every** telemetry push → with many agents (push every 15 s) the cache is effectively disabled; `list_clusters` re-parses every cluster's JSON blob each request.
- **F-PERF-2** `raw_telemetry_json` rewritten per push (growing with logs/events/workloads).
- **F-PERF-3** `get_cluster_detail` (a GET) and `telemetry/push` run **sequential LLM calls inline**; agent `urlopen` timeout is 10 s → slow LLM can time out agent pushes and block UI loads.
- **F-PERF-4** Rate limiter rebuilds a list per request (O(n) per IP); SSE queues unbounded.
- **F-PERF-5** SQLite default; fine for demo, not for concurrent writers.
- **F-PERF-6** Poller (60 s) loads all clusters and issues per-issue queries; for agent clusters now short-circuits (PR #19).

❓ **Not measured:** API p50/p95 latency, concurrent users, SSE fan-out limits, memory, agent CPU overhead (`kubectl` fork per pod for logs/events). Recommend `k6`/`locust` against a Postgres-backed instance and a 100-cluster synthetic agent.

---

## 10. Competitive Analysis

*(Web-sourced summaries, vendor/marketing-adjacent; treat as directional, not independently verified.)*

| | Komodor (Klaudia AI SRE) | Robusta + HolmesGPT | K8sGPT | **ZELQORA today** |
|---|---|---|---|---|
| Nature | Commercial SaaS | Open-source (CNCF Sandbox) alert-driven investigator + automation | Open-source scanner/explainer; operator auto-remediation is alpha | Early-stage SaaS prototype |
| Remediation | Autonomous or human-approved live patches/rollbacks | Playbooks + Slack approve/deny | Mutation CRDs, deny-by-default policy (experimental) | Agent-executed restart/scale/rollback/undo; **no approval workflow, no policy engine** |
| Context | Change timeline, multi-cluster topology, events/metrics | Prometheus alerts, logs, kubectl | K8s object inspection | Snapshot of pods/nodes/logs; **no change history** |
| Governance | RBAC, guardrails, audit | RBAC respect, explicit playbooks | Allowlists | **None effective** |

**What they do well:** change-correlation ("what changed before it broke"), approval/guardrail models, Slack-native workflows, topology/dependency context.
**Relevant to our market:** small/mid platform teams wanting an affordable "AI SRE" for private clusters.
**Where we fall short:** governance, history, integrations (Prometheus, ArgoCD/Flux, PagerDuty, Slack interactivity), trust of reports.
**Credible differentiators:** (1) **outbound-only private-cluster agent** with verified closed-loop healing; (2) **verification-first remediation** (prove the pod recovered, auto-rollback if not); (3) **BYO-LLM / air-gapped Ollama** option; (4) transparent, deterministic fallback.

---

## 11. Missing Features (essential)

1. RBAC + org/tenant model + API keys / SSO (OIDC).
2. Remediation policy engine + approval workflow (Slack/UI) + audit log with actor.
3. Time-series storage and real trends/SLOs.
4. Change tracking (Deployment/ReplicaSet revision, image, ConfigMap diffs) feeding AI context.
5. Real security posture scanning (Pod Security, RBAC risk, privileged/root, image CVEs via Trivy) — or remove the "Security Audit" claim.
6. Real GitOps drift (compare live manifests vs rendered Git/Argo diff) — or remove.
7. Integrations: Prometheus/Alertmanager ingest, PagerDuty/Opsgenie, Slack interactive, Argo CD/Flux.
8. Incident management: timeline, ownership, postmortem export.
9. Agent lifecycle: version reporting, auto-update with signature check, health page, least-privilege RBAC profiles.
10. Data export/backup/retention that actually purges.

---

## 12. Prioritized Roadmap

### P0 — Critical (do before any shared/internet exposure)
| # | Item | Why | Complexity | Order |
|---|---|---|---|---|
| P0-1 | **Deny-by-default auth** on all routers except `/auth/*`, `/healthz`, agent endpoints; require user on SSE | F-SEC-1/8 | Low–Med | 1 |
| P0-2 | **Remove or lock down terminal**: delete host-binary execution; if kept, admin-only, allow-list `kubectl get/describe/logs/top` with argument parsing, never `python/docker/curl` | F-SEC-2 | Low | 1 |
| P0-3 | **Validate remediation inputs** (K8s name regex, namespace allow-list, reject leading `-`, use `--` separator); server-side & agent-side | F-SEC-3 | Low | 1 |
| P0-4 | **Remove legacy/test/master agent tokens**; require per-cluster token; bind token↔cluster strictly; require auth on `remediation-ack` (token + action ownership) | F-SEC-4 | Low | 1 |
| P0-5 | **Fail startup without `JWT_SECRET_KEY`** (no default); fix compose/Helm defaults | F-SEC-5 | Low | 1 |
| P0-6 | **Encrypt kubeconfigs and AI keys at rest**; stop storing keys in `system_settings` plaintext; block `base_url` change without re-entering key / admin-only + URL allow-list (SSRF) | F-SEC-6/7/9 | Med | 2 |
| P0-7 | **Revert/fix my defects**: remove poller fake auto-heal; stop marking incidents `RESOLVED` on unverified REST heal; make `execute_self_healing` honest (dry-run/queue only) | Data integrity | Low | 1 |
| P0-8 | **Remove fabricated numbers and compliance labels** from reports (or mark `demo`) | F-TRUST | Low | 2 |

### P1 — High
| # | Item | Complexity | Dependencies |
|---|---|---|---|
| P1-1 | Roles (viewer/operator/admin) + `org_id` tenancy + ownership checks | Med–High | P0-1 |
| P1-2 | Audit log (actor, action, target, result) | Low–Med | P1-1 |
| P1-3 | Move LLM + analysis out of request path (background worker, cache by signature) | Med | — |
| P1-4 | Time-series snapshot table; real trends; real purge | Med | Postgres |
| P1-5 | Alembic as only schema source; migrations for `system_settings`; drop `create_all`/ad-hoc ALTERs | Low–Med | — |
| P1-6 | Fix agent packaging: one source, Docker image with `kubectl`, Helm env alignment, split RBAC (read-only vs remediation) | Med | — |
| P1-7 | Remove silent mock fallback in direct mode (show `Unreachable`) | Low | — |
| P1-8 | CI: gate deploy on CI, add `pip-audit`/`npm audit`, Trivy image scan, frontend lint + Vitest, non-root images, nginx `/api` proxy + security headers | Med | — |
| P1-9 | Frontend: central API client (auth header, errors), router, `dangerouslySetInnerHTML` → safe markdown renderer | Med | — |
| P1-10 | Rate limiting via Redis, proxy-aware, per-token for agents; remove `testclient` branch | Low–Med | Redis |

### P2 — Medium
Approval workflow + policy engine; Slack interactive; Prometheus/Alertmanager ingest; incident timeline & change tracking; onboarding wizard; real security posture (Trivy/kube-bench) — or drop; real GitOps drift (Argo/Flux API or `kubectl diff`); coverage target ≥80 % on collector/poller/notifier; split mega-components; TypeScript migration (incremental).

### P3 — Future
Remediation learning loop with success-rate-based confidence (already scaffolded in `ai_learning.py`); multi-cluster blast-radius simulation; SSO/SCIM; marketplace of runbooks; cost model from real cloud pricing APIs; signed agent auto-update; optional on-prem single-binary.

### Grouped plan
1. **Immediate (week 1):** P0-1…P0-5, P0-7, P0-8.
2. **Short term (weeks 2–4):** P0-6, P1-1, P1-2, P1-5, P1-6, P1-7, P1-8.
3. **Medium (1–3 months):** P1-3, P1-4, P1-9, P1-10, P2 workflow/integrations.
4. **Long term:** P3.

---

## 13. Recommended Target Architecture

```mermaid
flowchart LR
  subgraph Customer cluster
    A[Agent pod: read-only SA<br/>optional remediation SA]
  end
  A -- "HTTPS + per-cluster token (mTLS optional)" --> GW[FastAPI API<br/>authN/Z, org-scoped]
  U[React SPA + Router] -- "JWT/OIDC" --> GW
  GW --> PG[(Postgres<br/>+ snapshots table)]
  GW --> R[(Redis<br/>pubsub, rate-limit, jobs)]
  R --> W[Worker<br/>AI analysis, alert dispatch, SLA rollups]
  W --> LLM[(BYO LLM / Ollama)]
  GW -- "SSE (authenticated, org-filtered)" --> U
  W --> POL[Policy engine<br/>allow-list, approvals, cooldown]
  POL -- "signed action w/ validated args" --> GW
  GW --> AUD[(Audit log)]
```

- **One FastAPI service + one worker + Postgres + Redis.** No microservices.
- Agent = single codebase, signed image, `kubectl`-free option via the Kubernetes Python client; **verifies → reports → auto-rollback** on failed heal.
- Secrets encrypted with a key from KMS/env; JWT secret mandatory.

---

## 14. Final Verdict

- **How mature?** Early prototype. The core telemetry-and-heal loop is real; most "enterprise" surfaces are not.
- **Biggest strengths:** outbound agent architecture; verified closed-loop remediation; real telemetry depth; clean-ish modular backend; decent CI scaffolding.
- **Biggest weaknesses:** no effective auth/authz (incl. an unauthenticated host-command terminal); hard-coded credentials; plaintext secrets; fabricated metrics/compliance claims; no history store; inconsistent Docker/Helm artifacts.
- **What prevents production readiness:** F-SEC-1…F-SEC-8, mocked/fabricated outputs presented as real, no audit/tenancy, ungated deploys, and low coverage on the real Kubernetes paths (35 %).
- **Five most important improvements:**
  1. Deny-by-default auth + roles + tenancy (P0-1, P1-1).
  2. Kill/lock the terminal and validate all remediation inputs (P0-2, P0-3).
  3. Eliminate hard-coded tokens/secrets; encrypt kubeconfigs/keys (P0-4/5/6).
  4. Make every number/claim real or labelled demo; remove fake success paths (P0-7/8).
  5. Persisted snapshots + audit log + approval/policy engine to make remediation trustworthy (P1-2/4, P2).
- **What could make it competitive:** a *verification-first, outbound-only, BYO-LLM* AI-SRE for private clusters with enterprise-grade governance (approvals, audit, least-privilege RBAC). That niche is credible; the current governance and trust gaps are what block it.

---

### Appendix — Information gaps
- No runtime UI exercise, accessibility test, load test, or dependency vulnerability scan was run.
- Current CI status on GitHub for `main`/PR #19 not inspected (PR #19 checks were `pending` at last check).
- `backend/agent.py` (14-line stub) and root `agent.py` vs `push_agent.py` hash difference not diffed.
- LLM output quality/safety not evaluated.
- Whether production deployments set `JWT_SECRET_KEY`, TLS, or a reverse proxy is unknown.


---

# Appendix B — Ordered Upgrade Playbook (do these in this order)

Each step is sized to be **one PR**, has a concrete scope, and a **done-when** check. Earlier steps unblock later ones. Steps 1–8 are the minimum before anyone outside your machine can use the app.

## Phase 1 — Stop the bleeding (security & honesty) · ~1 week

### Step 1 — Lock the API (deny-by-default auth)
- **Do:** make `require_current_user` the default dependency on every router (`APIRouter(dependencies=[Depends(require_current_user)])`) in `ops_routes`, `report_routes`, `terminal_routes`, `cluster_routes`, and `GET /stream/events`. Explicitly exempt only: `/auth/login`, `/auth/register`, `/healthz`, `/readyz`, `/agent/handshake`, `/telemetry/push` and `/telemetry/remediation-ack` (these two use agent-token auth, Step 4).
- **Frontend:** add one `apiFetch()` helper that always attaches `Authorization`; replace raw `fetch` calls (only `useClusters.js` sends the header today). For SSE use a short-lived stream token in the query string (EventSource cannot set headers).
- **Done when:** every non-exempt endpoint returns 401 without a token (add a test that iterates `app.routes`).

### Step 2 — Remove the host-command terminal
- **Do:** delete the `allowed_system_binaries` execution path in `terminal_routes.py`. Keep only a strict allow-list: `kubectl get|describe|logs|top` with parsed args, admin role only, no `python/docker/curl/git/helm`. Delete the fake `_generate_kubectl_from_db` hard-coded pods and the fake `self-heal` builtin.
- **Done when:** `python -c "print(1)"` and `docker ps` are rejected by tests; terminal output never contains hard-coded pod names.

### Step 3 — Validate every remediation input
- **Do:** one shared validator: names must match `^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$` (≤253), reject leading `-`, namespace allow-list per cluster, and always pass `--` before positional args in `push_agent.py`/`agent.py`/`agent/main.py`. Validate on **server and agent**.
- **Done when:** tests prove `pod_name="--all"`, `"a;b"`, `"-n"` are rejected on both sides.

### Step 4 — Real agent authentication
- **Do:** delete the legacy branch (`zelqora-agent-secret-token-v1`, `secret-*`, `test-*`) in `telemetry_routes.py`; require a token whose hash matches **that** `cluster_id`. Add the same token check to `POST /telemetry/remediation-ack` and verify the `action_id` belongs to that cluster. Remove the master token from `SettingsPage.jsx`, the Helm default, and docs; update tests to mint real tokens.
- **Done when:** a push with any non-issued token returns 401/403 and cannot dequeue another cluster's actions.

### Step 5 — Secrets & config hardening
- **Do:** fail startup if `JWT_SECRET_KEY` is unset (no default); add it to `docker-compose.yml`/Helm via env/secret; drive CORS from env (`CORS_ORIGINS`, no `*` + credentials); don't publish Postgres/Redis ports in compose; use non-default DB password from env; remove the `testclient` branch from the rate limiter and make it proxy-aware.
- **Done when:** app refuses to boot without the secret; `docker compose config` shows no published 5432/6379.

### Step 6 — Encrypt secrets at rest
- **Do:** add a small `crypto.py` (Fernet, key from env `ZELQORA_ENC_KEY`); encrypt `ClusterDB.kubeconfig_content` and the AI `api_key` before storing (stop writing the key into `system_settings` in plaintext); store agent-mode in a new `connection_mode` column instead of overloading `kubeconfig_content="agent-push"`. Require admin + re-entry of the key (or an allow-listed host) to change AI `base_url`.
- **Done when:** DB dump contains no readable kubeconfig/API key; changing `base_url` alone no longer reuses the old key.

### Step 7 — Make remediation honest (fix my earlier defects)
- **Do:** remove the auto-heal block I added to `services/poller.py`; change `execute_self_healing` to **plan only** (`DRY_RUN`/`QUEUED`) — never return `SUCCESS` for something not executed; stop marking incidents `RESOLVED` in `trigger_self_healing`; resolve incidents **only** from `remediation-ack` (verified) or from a later healthy telemetry push.
- **Done when:** a manual heal on a live agent cluster shows `QUEUED_FOR_AGENT` until the agent acks.

### Step 8 — Remove fabricated numbers & claims
- **Do:** delete `random` usage in `metrics_trend.py` and the fake purge; remove hard-coded availability tiers, `mttd=3.8`, `crashes_prevented=4`, FinOps `nodes*350+pods*15`, `security_compliance=96.8`, and the ISO 27001/SOC2 header in `report_routes.py`. Show "No data yet" or a visible **DEMO** badge. Rename "Security Audit" / "GitOps Drift" in the UI to what they truly are (or hide until real).
- **Done when:** no `random.` in `backend/app`; every report number has a documented source.

## Phase 2 — Make it a real product · ~2–4 weeks

### Step 9 — Roles & tenancy
- Add `org_id` to users/clusters/incidents/actions; roles `viewer | operator | admin`; enforce ownership in every query (central `scoped_query(db, user)` helper). Viewer = read, operator = approve/run remediation, admin = settings/tokens/terminal.

### Step 10 — Audit log
- New `audit_log` table (`actor_id, action, target, result, ip, ts`). Write on login, token rotate, settings change, remediation request/approve/ack, terminal use. Add an Audit page (read-only, admin).

### Step 11 — One schema source (Alembic)
- Generate migrations for `system_settings`, `connection_mode`, `audit_log`, `org_id`; remove `create_all` and the ad-hoc `ALTER TABLE` in `init_db`; run `alembic upgrade head` on start (compose/Helm init step).

### Step 12 — Fix agent packaging (single source of truth)
- Keep **one** agent file (`agent/agent.py`); build `backend/app/agent` and root `agent.py` copies from it in CI (or serve it from the same path). Dockerfile: install `kubectl` (pinned version + checksum) or switch to the Kubernetes Python client. Align env names with Helm (`SAAS_URL`, `CLUSTER_TOKEN`, `POLL_INTERVAL`) — pick one set and use it everywhere.
- Helm: two RBAC profiles — `readonly` (default) and `remediation` (opt-in `patch deployments`, `delete pods`). Delete `backend/agent.py` stub and unmounted `api/ingest.py`.

### Step 13 — Move AI & analysis off the request path
- `POST /telemetry/push` should: authenticate → store snapshot → enqueue analysis → return. Worker (Redis queue, e.g. `arq`/RQ) calls the LLM, caches diagnosis by `(cluster, pod, status, restart_bucket)`, then queues remediation per policy. `GET /clusters/{id}` reads stored diagnoses (no LLM calls in GETs).

### Step 14 — Store history
- `telemetry_snapshots(cluster_id, ts, nodes, pods_total, issues_count, cpu_used, mem_used)` + `incident_events` timeline. Build real trends, MTTR per pod/namespace, and a real purge job from this data. Stop clearing the **entire** response cache on every push (invalidate per cluster).

### Step 15 — Remediation policy engine + approvals
- Per-cluster policy: allowed actions, namespaces, max actions/hour (generalize the existing 2/10min guard), `mode = auto | approve | off`. In `approve` mode, create `PENDING_APPROVAL` actions and show them in an Approvals inbox (UI first, Slack buttons later). Scale-memory should compute `new_limit = max(current*1.5, current+256Mi)` instead of the fixed 1024Mi.
- Agent: after executing, verify with `kubectl rollout status` and **auto-rollback** (`rollout undo`) if the new pod is not Ready within a timeout; report in the ack.

### Step 16 — CI/CD gates
- `deploy.yml`: run only after CI success (`workflow_run` or `needs`), push immutable SHA tags, drop `:latest` for prod. Add `pip-audit`, `npm audit --omit=dev`, Trivy image scan, `ruff` already present, ESLint + Vitest for frontend, non-root `USER` in Dockerfiles, `HEALTHCHECK`, nginx `/api` proxy + security headers (CSP, X-Frame-Options), pin Python deps (`pip-compile`). Delete committed `test-results/` and add to `.gitignore`.

## Phase 3 — Quality & UX · ~1–2 months

### Step 17 — Frontend foundation
- Add `react-router` (URLs per cluster/incident), replace `dangerouslySetInnerHTML` in `AiChatWindow.jsx` with a sanitizing markdown renderer, split `ClusterDetailModal.jsx` (1,175 lines) into a Cluster page with tabs, adopt TypeScript incrementally (start with API types), add React Query for fetch/caching, and move inline styles to CSS modules/tokens.

### Step 18 — Real direct-mode behavior
- In `collector.py` stop silently falling back to mock on errors; return an explicit `Unreachable` state with the error. Raise coverage on `collector.py`, `poller.py`, `notifier.py` to ≥80% (they are 35/34/37% today).

### Step 19 — Onboarding & incident UX
- Wizard: create cluster → copy install command → live "waiting for first heartbeat" → success. Incident detail page with timeline (detected → diagnosed → action → verified), shareable URL, and postmortem export (Markdown).

### Step 20 — Integrations (in value order)
1. Slack interactive approvals · 2. Prometheus/Alertmanager webhook ingest · 3. PagerDuty/Opsgenie · 4. Argo CD / Flux status · 5. Change tracking (image/ConfigMap/revision diffs) fed into AI context.

## Phase 4 — Differentiators (after the above)

- **Verification-first healing as the brand:** every action shows *before/after* evidence (pod status, restarts, readiness) and automatic rollback.
- **BYO-LLM / air-gapped (Ollama)** as a first-class, documented deployment mode.
- **Real security posture** (Trivy + kube-bench/Pod Security checks) and **real FinOps** (cloud pricing API) — only after the foundations; until then keep them labelled experimental.
- **Learning loop**: use `ai_learning.py` success/fail counts to rank remediation options and surface confidence honestly.

---

## Quick-start checklist (copy into your issue tracker)

- [x] 1 Auth deny-by-default + `apiFetch`
- [x] 2 Remove host terminal; strict kubectl allow-list
- [x] 3 Remediation input validation (server + agent)
- [x] 4 Per-cluster agent tokens only; auth on `remediation-ack`
- [x] 5 Mandatory `JWT_SECRET_KEY`, env CORS, close DB/Redis ports
- [x] 6 Encrypt kubeconfigs + AI key; `connection_mode` column
- [x] 7 Honest remediation (revert poller auto-heal; no fake SUCCESS)
- [x] 8 Remove fabricated metrics & compliance labels
- [x] 9 Roles + tenancy
- [x] 10 Audit log
- [x] 11 Alembic only
- [x] 12 Single agent source, working Docker/Helm
- [x] 13 Async AI worker
- [x] 14 Snapshot history + real trends
- [x] 15 Policy engine + approvals + auto-rollback
- [x] 16 CI gates & image hardening
- [x] 17 Router, TS, safe markdown, component split
- [x] 18 Real direct-mode + coverage ≥80%
- [x] 19 Onboarding + incident timeline
- [x] 20 Integrations

> **Tip:** do Steps 1–8 as eight small PRs (or one PR per step group 1–4, 5–6, 7–8). Each is independently testable and removes a verified finding from the audit.
