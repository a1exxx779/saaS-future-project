# Project Context

> This file is a maintained project reference, not a source of facts to guess from. Replace `Unknown` only after verifying the repository or receiving confirmation from the owner.

Last verified: 2026-12-09 against `main` at `9190da3`. Each entry is marked:
- **Verified**: read in the code, configuration or CI, or run.
- **Owner to confirm**: a statement from this file's original template that the code doesn't settle.
- **Unknown**: not determinable from the repository.

## Product
- Product name: **ZELQORA**, "Kubernetes Fleet Intelligence". Verified in `package.json` and `backend/app/config.py`. Several internal names still use the earlier name **k8s-pulse**: the Helm chart `k8s-pulse-agent`, the frontend package name, the DB file `k8s_pulse.db` and the compose container names.
- Product category: **Kubernetes operations / reliability SaaS.** The product monitors a fleet of clusters, diagnoses failing pods, proposes and applies fixes (self-heal), and adds GitOps drift, cost and security-posture views. Verified from the code.
  - Owner to confirm: the original template said "Cybersecurity SaaS". The code is mainly a reliability and operations product. Security features (posture checks, audit log, image scanning) are a part of it, not the core.
- Product stage: late-stage MVP. This is the owner's own assessment, in issue #75 and `docs/ZELQORA_AUDIT_REPORT.md`: "not yet production-ready for multi-tenant paying customers; a single-tenant pilot is realistic."
- Target customers and commercial model: Unknown. There is no billing code; billing is planned in issue #75, item 22.
- Hosting model: Unknown. Issue #75 lists it as an open question: hosted SaaS, customer-installed, or both.

## Platform and technology (verified)
- **Frontend.**
  - Stack: React 18, Vite 5, react-router-dom 7. The code is mostly JSX, with TypeScript for newer files (`tsc --noEmit` in CI). xterm.js is used for the terminal UI. No global state library.
  - Served in production by nginx (`frontend/nginx.conf`, unprivileged image). nginx sets a CSP, X-Frame-Options and other security headers, and proxies `/api/` to the backend.
- **Backend.**
  - Stack: Python 3.11 (Docker image) with FastAPI, SQLAlchemy 2 and Pydantic 2. Served by uvicorn.
  - Background work runs inside the API process, started by the FastAPI lifespan in `app/main.py`: a cluster poller (APScheduler, guarded by `core/leader_lock.py`), an analysis worker and a Redis broadcaster.
- **Database.**
  - Postgres 16 in compose and in CI's Postgres job; SQLite is the default for local development and tests (`DATABASE_URL` default `sqlite:///./k8s_pulse.db`).
  - SQLite connections turn on foreign-key checks (`enforce_sqlite_foreign_keys` in `app/db/database.py`), so a write Postgres rejects fails locally too. Test cleanup deletes children before their cluster with `tests/db_cleanup.purge_clusters`.
  - Timestamp columns are `timestamptz` on Postgres and ISO-8601 text on SQLite, which has no date type; `alembic/env.py` treats the two as equal on SQLite only.
  - Schema: Alembic, 17 migrations in `backend/alembic/versions`. The backend image runs `alembic upgrade head` before starting uvicorn.
  - In development (`ENVIRONMENT` = development/dev/local), `app/db/database.py` instead runs `create_all` plus hand-written `ALTER TABLE` statements.
- **Cache, queue and rate limiting:** Redis 7 (optional; `REDIS_URL`). Rate limiting and login lockout use Redis when it is configured and fall back to per-process memory. The response cache (`core/cache.py`) and the revoked-token cache are per-process memory; revoked tokens are also persisted in the `revoked_tokens` table.
- **Kubernetes access.** There are two connection modes:
  - **Agent push.** An agent runs in the customer's cluster and calls out to the SaaS: `agent/main.py`, with an identical copy at `backend/app/agent/push_agent.py` that a test keeps in sync. It shells out to `kubectl`. It's installed with the Helm chart `charts/k8s-pulse-agent`, which has `readonly` and `remediation` permission (RBAC) profiles.
  - **Direct.** The backend connects with an uploaded kubeconfig, using the `kubernetes` Python client (`app/k8s/collector.py`). Kubeconfigs are stored encrypted (`core/crypto.py`, `encrypt_secret`). A server URL is checked by `core/egress.validate_outbound_url` before connecting. The backend never runs fixes on direct-mode clusters; it returns the command for the user to run.
- **Authentication.**
  - Local accounts: bcrypt passwords and HS256 JWTs (access, refresh and short-lived stream tokens, with `jti` revocation), plus optional TOTP MFA with recovery codes.
  - OIDC sign-in: `services/oidc_service.py`, `/auth/oidc/*`.
  - Production fails closed on a weak or missing `JWT_SECRET_KEY` and other secrets (`core/secret_policy.py`); "production" means any `ENVIRONMENT` other than development/dev/local.
  - The frontend keeps access and refresh tokens in `localStorage` (`frontend/src/api/client.ts`).
- **Authorization.** Three roles, viewer < operator < admin, enforced by `require_role` in `core/rbac.py`. Agents authenticate with a per-cluster token (stored as a SHA-256 hash) in `X-Zelqora-Agent-Token`. Remediation actions sent to agents are HMAC-signed with that token's hash.
- **Integrations.**
  - Alerting: inbound Slack (interactive actions and slash commands), Alertmanager, PagerDuty and Opsgenie webhooks, each with signature or token checks. Outbound alerts go to per-org destinations (`alert_destinations`, `services/alerting.py`, `api/alert_routes.py`): Slack, Teams, Discord, a signed JSON webhook, or email over the operator's SMTP server; senders in `services/notifier.py`. New incidents (agent push, analysis worker, poller) and offline agents are routed after their transaction commits.
  - LLM: an OpenAI-compatible API, configured per org (default Groq, `openai/gpt-oss-120b`; Ollama supported).
  - GitOps: Argo CD and Flux status, plus manifests fetched from GitHub.
  - Cloud pricing APIs: AWS, Azure, GCP.
  - Image scanning: Trivy, optional and run by the agent.
- **CI/CD** (`.github/workflows`):
  - `ci.yml` jobs:
    - backend: ruff, pip-audit, pytest with coverage (agent ≥75% gate);
    - frontend: ESLint, inline-style ratchet, tsc, `npm audit --omit=dev`, Vitest, build, bundle budget;
    - Playwright E2E;
    - Postgres job: `alembic upgrade head`, `alembic check` (models match migrations), then the full backend suite;
    - Docker build check;
    - KinD job: a real cluster, agent and self-heal.
  - `deploy.yml`: after CI passes on `main`, builds the backend, frontend and agent images, scans them with Trivy (fails on critical findings) and pushes them to GHCR. It signs them with cosign (keyless) and attaches an SBOM and SLSA provenance. **It does not deploy to any environment.**
  - `release-please.yml` handles versioning (currently 1.14.1).
  - Renovate (`renovate.json`) keeps image digests current.
- **Infrastructure as code:** none for hosting the SaaS. There are no Terraform or Kubernetes manifests for the backend and frontend; only `docker-compose.yml` and the agent's Helm chart exist.
- **Observability:**
  - `/healthz` and `/readyz` probes;
  - a Prometheus `/metrics` endpoint (needs `METRICS_BEARER_TOKEN` or an admin JWT);
  - request logging and metrics middleware (`core/observability.py`).
  - OpenTelemetry code exists but isn't wired up (issue #75, item 15).

## Module map (backend)
- `api/`: HTTP routers.
  - `auth` (accounts, MFA, OIDC), `cluster_routes` (clusters, tokens, fix plans) and `telemetry_routes` (agent push, remediation ack, SSE);
  - `ops_routes` (self-heal, policies, approvals), `report_routes` (reports, AI settings, copilot) and `integration_routes` (webhooks);
  - `gitops_routes`, `pricing_routes`, `terminal_routes`.
  - About `terminal_routes`: despite the name, it is a simulated, read-only console over stored telemetry. It doesn't open a real shell or run kubectl (verified in `terminal_routes.py`).
- `services/`: domain logic.
  - Remediation: `fix_planner` (single source of the fix for an error), `remediation_service`, `remediation_policy` (approve/auto/off, allowed actions, per-cluster hourly limit), `self_healing`, `restart_impact`.
  - AI: `ai_gateway`, `ai_copilot`, `analysis_worker`, `ai_learning`.
  - Data collection and alerting: `poller`, `alerting`, `notifier`.
  - Audit: `audit` plus `audit_anchor` (hash-chained, append-only audit log).
  - Other: `gitops_*`, `cost_radar`, `cloud_pricing_service`, `security_audit`, `scorecard_service`, `mfa_service`, `oidc_service`, `org_admin_service`, `backup_restore_service`.
- `core/`: security primitives:
  - `security` (JWT, bcrypt), `rbac`, `crypto` (Fernet field encryption), `egress` (outbound-URL guard);
  - request protections: `replay_guard`, `body_limit`, `secret_policy`, `password_policy`;
  - runtime support: `leader_lock`, `cache`, `observability`, `totp`.
- `db/`: models and session (`database.py`), plus `audit_guard`. `k8s/collector.py` handles direct-mode collection.
- **Flow (agent mode):**
  1. The agent pushes telemetry.
  2. The push handler stores it, opens or resolves incidents, may queue AI auto-heal (subject to the remediation policy) and returns signed pending actions.
  3. The agent runs them and posts a remediation ack.
  4. The ack handler classifies the outcome (`fix_planner.classify_agent_result`).

## Product capabilities
| Capability | Status | Evidence | Known limitations |
|---|---|---|---|
| Fleet overview / cluster telemetry (agent push) | Implemented | `telemetry_routes.py`, `agent/main.py`, KinD CI job | Telemetry history kept by rewriting `raw_telemetry_json` (issue #75, item 17) |
| Direct (kubeconfig) clusters | Implemented, read-only | `k8s/collector.py`, `remediation_service.py` (`MANUAL_REQUIRED`) | Collected inline on `GET /clusters` (issue #75, item 10) |
| Fix plan per error and self-heal | Implemented (part A merged); agent part B in open PR #84 | `services/fix_planner.py`, `tests/test_v4_fix_planner.py` | On `main`, the agent still guesses the Deployment from the pod name and can fall back to deleting the pod |
| Remediation policy, approvals, HMAC-signed actions | Implemented | `remediation_policy.py`, `ops_routes.py`, `telemetry_routes.sign_remediation_action` | Duplicate fixes are blocked per pod name, not per workload |
| AI diagnosis / copilot | Implemented; needs an LLM key per org | `ai_gateway.py`, `ai_copilot.py` | Not checked against a set of known incidents (issue #75, item 14) |
| Accounts, MFA, OIDC, org invites, RBAC | Implemented | `api/auth.py`, `core/rbac.py`, `org_admin_service.py` | No SAML or SCIM (issue #75, item 22) |
| Hash-chained audit log, external anchoring | Implemented | `services/audit*.py`, migration `011_audit_append_only_triggers` | Full-chain verification loads every row (issue #75, item 17) |
| GitOps drift, Argo/Flux status | Implemented | `gitops_service.py` | Default repo URL hard-coded to this repository (`gitops_service.py:49`) |
| Cost radar, cloud pricing | Implemented | `cost_radar.py`, `cloud_pricing_service.py` | — |
| Security posture checks | Partial | `security_audit.py`, agent checks | 6 checks labelled "CIS" without a framework mapping (issue #75, item 13) |
| Outbound alert routing per org | Implemented | `services/alerting.py`, `api/alert_routes.py`, migration `016_alert_destinations`, `frontend/src/components/AlertDestinationsCard.jsx` | Destinations are managed on the Alerts page. The browser-only Slack URL and the free-URL `POST /alerts/test` endpoint are removed. Inbound Alertmanager, PagerDuty and Kubernetes-event incidents are not forwarded to destinations |
| Hard tenant isolation (organizations table, FKs) | Implemented | `organizations` table, migration `014_organizations`, `services/organizations.py` | — |
| Billing / plan limits, SAML, SCIM, SIEM export | Planned | issue #75, item 22 | — |
| OpenTelemetry tracing | Planned (code present, not wired) | `core/observability.py`, issue #75, item 15 | — |

## Tenant isolation (verified)
- Tenancy is an `org_id` string column on 12 tables. Each is `NOT NULL` with a foreign key to `organizations.id` (migration `014_organizations`). Org IDs never change: they are in audit-chain hashes and JWTs.
- Migration 014 gave rows without an org their parent's org (a cluster takes its owner's, cluster children take the cluster's). Rows with no such parent went to `org-unassigned`, which has no members; the migration logs the counts. Failed sign-ins for unknown emails are audited under `org-unknown` (no members; created by migration 015).
- Reads go through `scoped_query` / `get_scoped_cluster` (`core/rbac.py`), which return 404 for another org's cluster.
- `scoped_query` matches `org_id` exactly; the old NULL-row fallback for `org-default` is gone. Self-registration creates an organization with id `org-<uuid4>` (`services/organizations.py`); invited users join the inviter's org; OIDC sign-in creates its operator-configured org if missing.
- `org_id` columns have no default, and code doesn't fall back to `org-default`: a missing org raises (`require_org_id`), and `scoped_query` refuses a user without one (403).
- `org-default` is still the operator's own org on purpose: it gets the env-configured AI and GitOps settings (`ai_gateway`, `gitops_service`), it is the default `OIDC_DEFAULT_ORG_ID`, and the login page shows its SSO when no org is named.
- AI settings are per org, with a global fallback for `org-default` (`ai_gateway._resolve_ai_config`).
- Agent tokens are bound to one cluster. A push naming another cluster is rejected (403), and so is a token for a deleted cluster: I probed this against a throwaway database.
- Cross-tenant tests exist (`tests/test_pre_p3_pr_a_security_and_tenancy.py` and others). Whether they cover every tenant-scoped endpoint is Unknown.

## Development commands (verified)
| Purpose | Command | Status on `main` (2026-12-09) |
|---|---|---|
| Install backend | `pip install -r backend/requirements.txt` | — |
| Install frontend | `npm ci --prefix frontend`; Playwright from root `npm ci` | — |
| Run backend (dev) | `cd backend && ENVIRONMENT=development PYTHONPATH=. python -m uvicorn app.main:app --port 8000` | — |
| Run frontend (dev) | `cd frontend && npx vite --port 3000` | — |
| Full stack | `docker compose up` (requires `JWT_SECRET_KEY`, `ZELQORA_ENC_KEY`) | NOT RUN |
| Backend lint | `python -m ruff check backend/` | PASS |
| Backend tests | `python -m pytest backend/tests` (SQLite by default; `TEST_DATABASE_URL` for Postgres) | PASS, 426 tests |
| Frontend lint | `npm run --prefix frontend lint` | PASS |
| Type check | `npm run --prefix frontend typecheck` | PASS |
| Frontend tests | `npm run --prefix frontend test` (Vitest) | PASS, 79 tests |
| Frontend build | `npm run build:frontend`; budgets: `check:bundle`, `check:styles` | NOT RUN in this audit |
| E2E | `npx playwright test --config=e2e/playwright.config.js` (needs backend :8000 and Vite :3000 running) | NOT RUN in this audit (passed 21/21 on 2026-12-09 on the PR #84 branch) |
| Security checks | `pip-audit -r backend/requirements.txt`; `npm audit --omit=dev --prefix frontend` | npm audit PASS (0 findings); pip-audit NOT RUN locally (runs in CI) |
| All checks | `npm run verify` (root) | NOT RUN as one command |
| Live cluster (local) | `npm run k8s:live` (KinD), `npm run agent:live` | NOT RUN |

## Architectural decisions (evidenced by the implementation or the owner's issue #75)
- **Outbound-only agent.** Customer clusters need no inbound access; actions are pulled with the push response and HMAC-signed. Evidence: `telemetry_routes.py`, the agent.
- **One function decides the fix** (`fix_planner.plan_fix`). UI, copilot, auto-heal and API all use it, and an LLM never chooses the action. Recorded as issue #75, item 23 (2026-12).
- **AI actions wait for approval by default**; a person's own request runs directly when no policy is saved (`remediation_policy.py`).
- **Not planned:** microservices, a server-side operator, a service mesh or an event bus (issue #75, "Explicitly not planned").

## Technical debt and inconsistencies (verified)
- The agent exists twice (`agent/main.py` and `backend/app/agent/push_agent.py`); only a test keeps them identical (issue #75, item 18).
- `requirements.txt` has only lower bounds (`>=`) and no lock file. The production image installs dev tools (pytest, ruff), and the unused `passlib` is still listed (issue #75, item 7).
- `config.Settings.CORS_ORIGINS = ["*"]` is dead. The real CORS list comes from the `CORS_ORIGINS` env var in `main.py`, with `allow_credentials=True`.
- The API and background workers share one process, and every container start runs the migrations (issue #75, item 9).
- `GET /clusters` isn't paginated (issue #75, item 10).
- Mixed naming: ZELQORA versus k8s-pulse (see Product).

## Important constraints
- Never invent the technology stack, architecture, product features, compliance status, certifications, or security guarantees.
- Distinguish roadmap items from shipped functionality.
- Do not claim compliance with SOC 2, ISO 27001, GDPR, PCI DSS, or any other framework without evidence and owner confirmation. None is evidenced in the repository.
- Do not assume that enterprise requirements are implemented merely because enterprise customers are a target market.
- Remediation changes must keep `agent/main.py` identical to `backend/app/agent/push_agent.py`.

## Unknowns
- Production hosting, environments (staging/production), secret management and backups in practice. `docs/BACKUP_AND_DR_RUNBOOK.md` describes the procedure; whether it is followed is Unknown.
- Whether any production deployment or paying customer exists.
- Data retention policy for telemetry, logs and audit records.
- The external penetration-test or security-review history; none is recorded in the repository.
