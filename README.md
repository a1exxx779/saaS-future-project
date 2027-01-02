# ZELQORA — Kubernetes Fleet Intelligence

> **Lightweight, real-time health monitoring, pod crash sentinel, and incident alerting for Kubernetes fleets (AKS, EKS, GKE, Bare-Metal, Private VNets).**

![ZELQORA Dashboard](https://img.shields.io/badge/Kubernetes-326CE5?style=for-the-badge&logo=kubernetes&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-61DAFB?style=for-the-badge&logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

```text
ZELQORA
Kubernetes Fleet Intelligence

🟢 18 Healthy
🟡 2 Warning
🔴 1 Critical

Incident detected → ZELQORA
```

---

## Key Features

- **Fleet Health "Traffic Light" Intelligence**: Instant visual status (Healthy / Warning / Critical) across all registered Kubernetes clusters.
- **GitOps Drift**: Compares running images and numbers of copies with the manifests in the connected Git repositories (any host; Kustomize overlays with their bases, Helm charts, plain YAML), each for the clusters it describes, and shows the state of Argo CD and Flux.
- **Fixes as pull requests**: Sends an approved rollback, or a change of a memory limit, a CPU or memory request or a volume's size, to the connected repository that declares the app, as a new branch with a pull request (plain YAML, Kustomize and Helm charts), so that Argo CD or Flux keeps it. The exact change is shown first; off until an admin switches it on for a repository; ZELQORA never merges.
- **Executive Fleet Reports**: Measured incident-free time (pod incidents, not an SLA), MTTR from recorded resolve times, remediation results, and idle-cost estimates.
- **Pod Crash Loop Inspector**: Auto-detects `CrashLoopBackOff`, `OOMKilled`, `ImagePullBackOff`, and `Error` states with exact container exit codes and error logs.
- **Node Status Tracker**: Real-time detection of `NotReady` nodes, kubelet versions, and CPU/RAM capacities.
- **Namespace Resource Gauges**: Track requested vs. used CPU cores and RAM (MB) per namespace.
- **Dual Connection Engine**:
  - *Direct Mode (Agentless)*: Connect via Kubeconfig / ServiceAccount RBAC for reachable API servers.
  - *Agent Mode (Private VNets)*: Deploy a tiny outbound agent with the signed Helm chart `zelqora-agent` (published to GHCR for every release; source in `charts/zelqora-agent/`) that pushes telemetry outbound over HTTPS.
- **Multi-Tenant JWT Authentication**: Secure user sign-up/login (Bcrypt + JWT) with user-isolated cluster fleets.
- **Incidents page**: open and past incidents, in plain words with the suggested fix, filtered by time, cluster, namespace, severity and owner; each has its own link, timeline and downloadable postmortem (`/api/v1/incidents`).
- **What changed, on one time line**: a cluster's History tab shows its last 24 hours of CPU and memory with the incidents, workload changes and fixes on the same axis, and in tables. Times without a report are left empty and named.
- **Links that keep your view**: the address says the page, search, filters, sorting and the open cluster with its tab, so a reload, Back and a link to a colleague show the same.
- **Alert routing per organization**: send new incidents and offline agents to Slack, Microsoft Teams, Discord, a signed JSON webhook, or email, filtered by severity and cluster (`/api/v1/alerts/destinations`).

---

## Architecture

```
┌────────────────────────────────────────────────────────────────────────┐
│                   Dashboard UI (React + Vite + Modern CSS)             │
│            - Cluster, Node and Pod Tables | 3D View                    │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ REST API (JWT Bearer)
┌───────────────────────────────────▼────────────────────────────────────┐
│                    Backend Telemetry Engine (FastAPI)                  │
│            - K8s API Collector | Health Status Evaluator               │
│            - Slack / Webhook Alert Dispatcher                          │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ K8s API (Inbound/Outbound Agent)
                        ┌───────────▼────────────────────┐
                        │ Target K8s / AKS Clusters      │
                        │ (Pods, Nodes, Metrics Server)  │
                        └────────────────────────────────┘
```

---

## Quick Start (Local Development)

### 1. Run via Docker Compose (Recommended)
```bash
cp .env.example .env
# Edit .env to set strong 64-character values for JWT_SECRET_KEY, ZELQORA_ENC_KEY, and DB_PASSWORD
# (e.g. `openssl rand -hex 32`). The backend refuses to start in production with placeholder or <32-char secrets.
docker compose up --build
```
#### Changing the database password
PostgreSQL takes `DB_PASSWORD` only when it first makes the database. To change it later, or if you started before it was required (it was `postgres_secret` then, which ZELQORA now refuses outside development):
1. Make a new one with `openssl rand -hex 32`, and set it as `DB_PASSWORD` in `.env`.
2. Set the same one in the database, which is still running: `docker compose exec postgres psql -U postgres -c "ALTER USER postgres PASSWORD '<new>'"`.
3. Restart ZELQORA with it: `docker compose up -d`.

`docker compose down -v` also resets it, but **deletes all data**.

#### Reaching it from other machines
Only the web server (port 3000) can be reached from other machines. The API's own port 8000 answers on this machine only, so agents on other machines use the web server's address. Before anybody else uses ZELQORA, put a proxy with HTTPS in front, set `WEB_PORT=127.0.0.1:3000`, and let it send `X-Forwarded-Proto: https`: ZELQORA then tells browsers to use only HTTPS for its address (HSTS) for a year.

The stack runs as production, where nobody can sign up until a mail server is set (see [Accounts and sign-up](#accounts-and-sign-up)). Create your first account yourself; the command asks for a password:
```bash
docker compose exec backend python -m app.manage_users create you@example.com
```

To put a demo online instead, see [docs/DEPLOY_RENDER.md](docs/DEPLOY_RENDER.md): Render's free plan, test data only.

- **Frontend Dashboard**: [http://localhost:3000](http://localhost:3000)
- **Backend API Docs**: [http://localhost:8000/docs](http://localhost:8000/docs) (development only; set `API_DOCS_ENABLED=true` to expose `/docs`, `/redoc` and `/openapi.json` in production)
- **Nightly backups and how to restore one**: [docs/BACKUP_AND_DR_RUNBOOK.md](docs/BACKUP_AND_DR_RUNBOOK.md)
- **The public API**, for your own scripts and dashboards: [docs/PUBLIC_API.md](docs/PUBLIC_API.md)
- **Tests by hand**, to try every part on a real cluster: [docs/MANUAL_TESTS.md](docs/MANUAL_TESTS.md)

> **Running the image directly:** the backend image defaults to `ENVIRONMENT=production`, so `docker run` without `JWT_SECRET_KEY` and `ZELQORA_ENC_KEY` fails on purpose. Pass `-e ENVIRONMENT=development` only for local experiments.

#### Processes: migrations, API and worker
The backend image runs three ways, chosen by command and `ZELQORA_ROLE`:

| Process | Command | `ZELQORA_ROLE` | Runs |
| --- | --- | --- | --- |
| Migrations | `alembic upgrade head` | — | Applies the database migrations, then exits. Run it before starting (or upgrading) the API and worker. |
| API | the image's default command (uvicorn) | `api` | HTTP only. Telemetry analysis is queued in Redis for a worker. |
| Worker | `python -m app.worker` | `worker` | Cluster polling, reading clusters connected with a kubeconfig (every `DIRECT_COLLECT_INTERVAL_SECONDS`, default 30), metrics retention, audit anchors and the queued telemetry analysis. Health check: `python -m app.worker --check-health`. |
| Single process | the image's default command | `all` (default) | API and worker in one process, as before. |
| Single service | `python -m app.single_service` | `all` | Migrations, the first admin (`FIRST_ADMIN_EMAIL` and `FIRST_ADMIN_PASSWORD`, only while there is no account), then the single process, which also serves the website built into `FRONTEND_DIST_DIR`. The image is `deploy/render/Dockerfile`. |

`docker compose up` runs them as the `migrate`, `backend` and `worker` services: `migrate` runs first, and the API and worker start once it has finished. `api` and `worker` share jobs, live events and locks through Redis, so both need `REDIS_URL`; you can run several workers (one polls at a time, and each queued job goes to one worker). Several API processes behind a load balancer share the response cache, login lockout and rate limits through Redis too. If Redis becomes unreachable, the API stops caching responses, and login lockout and rate limits are counted per process until it is back (reported in `zelqora_background_errors_total`).

Each agent push with failing pods queues one analysis job, which diagnoses them and proposes fixes. If the worker falls behind, it doesn't act on old telemetry: the queue keeps the newest `ANALYSIS_QUEUE_MAX` jobs (default 1000), a job older than `ANALYSIS_JOB_MAX_AGE_SECONDS` (default 300) is dropped, and a job acts only on pods the cluster still reports as failing. Newer pushes queue jobs for what still fails. Dropped jobs are counted in `zelqora_background_errors_total` (`analysis_queue_full`, `analysis_stale_job`).

**Telemetry history.** The cluster shows every push; its history (the 24h chart, 96 points of 15 minutes) keeps at most one snapshot per cluster every `TELEMETRY_SNAPSHOT_INTERVAL_SECONDS` (default 60; 0 keeps every push), and the worker deletes snapshots older than 7 days every 6 hours. On PostgreSQL the history table `telemetry_snapshots` is partitioned by UTC day (migration 019): the worker creates the partitions for today and the next 3 days at startup and every hour, and retention drops whole days instead of deleting their rows. Resolved incidents, incident timeline entries and finished fixes are kept for 30 days, the time the reports cover (`INCIDENT_RETENTION_DAYS` in `app/services/metrics_trend.py`). Rows no daily partition covers (the worker was stopped for days) go to `telemetry_snapshots_default` and are deleted row by row. Migration 019 rebuilds the table and copies its rows, so pushes wait while it runs; run it when a week of snapshots can be copied without hurry. `alembic check` leaves the partitions out.

**Connecting clusters.** ZELQORA is a hosted service: a real cluster connects through the agent, which only makes outbound calls, so ZELQORA never stores the cluster's credentials or needs access to its API server. Connecting a cluster with a kubeconfig is for demos, local development and self-hosted trials: it is on in development and off elsewhere unless `KUBECONFIG_CLUSTERS_ENABLED=true` (compose defaults it to `false`). While it is off, onboarding offers the agent and the demo sandbox only, the API refuses kubeconfig registration, the connection test and server-side discovery (403), and the worker no longer calls existing kubeconfig clusters: each shows *AgentRequired* with how to switch, and its open incidents stay open (nothing is known about its pods until the agent reports). To switch a cluster, an admin replaces its agent token on the cluster's *Agent and token* tab and runs the install commands shown there (Helm, or `agent.py` outside the cluster; both ask for the token at a hidden prompt); on the agent's first report the cluster switches to it and its stored kubeconfig is deleted (audit event `CLUSTER_KUBECONFIG_DELETED`). Give the API and the worker the same `KUBECONFIG_CLUSTERS_ENABLED`: the API decides what may be registered and the worker what it collects, so a mismatch leaves kubeconfig clusters accepted but never read, or read although onboarding refuses them.

Clusters connected with a kubeconfig are read by the worker, up to `DIRECT_COLLECT_CONCURRENCY` (default 8) at a time and each within `DIRECT_COLLECT_TIMEOUT_SECONDS` (default 25); the API shows the last collection and never calls a cluster while serving a page. A cluster that is unreachable shows as Unreachable with the reason. A collection that outlasts the timeout finishes in the background and is stored only if nothing newer was stored meanwhile; until it ends, later passes skip that cluster.

A cluster connected with a kubeconfig gets incidents and alerts, but ZELQORA proposes no fixes for it: nothing runs a fix there. The cluster view shows the fix and its `kubectl` command for you to run, and installing the agent lets ZELQORA run it. A fix that was waiting on such a cluster before this change becomes *Expired, not run* on the next poll. A pod that is only being created (`ContainerCreating`, as during every rollout) is not an issue; the reasons that are match the agent's. On a demo cluster without an agent, an approved fix is simulated.

`GET /api/v1/clusters` returns one page: `limit` (default 100, at most 500) and `offset`, oldest cluster first. The `X-Total-Count` header gives the number of clusters and, while there are more, `Link: <...>; rel="next"` the next page. A script that read the whole fleet from one call before must follow the `Link` header (or pass `limit=500` and page with `offset`).

Each cluster in that list is a summary: its status, counts, agent version, `top_issue`, the failing pod its card shows, and `report_every_seconds`, the usual time between its agent's reports, measured by the server (`null` until there were enough). Its pods, nodes, namespaces and deployments are in `GET /api/v1/clusters/{id}`. For the whole fleet, `GET /api/v1/fleet/failing-pods` (with `q`, `namespace` and `workload` to filter), `/api/v1/fleet/nodes` and `/api/v1/fleet/namespaces` (`q` to search, `sort=cpu` for the busiest first) return `{"total": …, "items": […]}`, at most 200 entries at a time (`limit`, `offset`). A script that read `issues`, `nodes`, `namespaces` or `workloads` from the cluster list must read them there instead.

**Upgrading:** the image no longer runs migrations when the API starts. Outside development, the API and the worker refuse to start on a database whose schema isn't at the current migrations, and say so. With compose, `docker compose up` runs the migrations first. If you run the image yourself, run `alembic upgrade head` with the same `DATABASE_URL` before starting the new version.

#### Tracing

ZELQORA can send OpenTelemetry traces of its API requests, its background jobs and their database queries to any OTLP/HTTP collector (Jaeger, Tempo, Honeycomb, Datadog, ...). Set `OTEL_EXPORTER_OTLP_ENDPOINT` to the collector's base URL (for example `http://otel-collector:4318`; `/v1/traces` is added), and `OTEL_EXPORTER_OTLP_HEADERS` if it needs authentication. `OTEL_SERVICE_NAME` names the service (`zelqora-backend`, and `zelqora-worker` for the worker; with Docker Compose, `OTEL_WORKER_SERVICE_NAME` names the worker), and `OTEL_TRACES_SAMPLER` / `OTEL_TRACES_SAMPLER_ARG` keep a share of the traces instead of all. Without an endpoint, or with `OTEL_SDK_DISABLED=true`, nothing is traced. Spans record paths, never query strings, and database statements with placeholders, never values; a query that fails also carries the database's error message, which can name a value. Health checks, `/metrics` and the event stream aren't traced. Log lines written during a traced request or job carry its `trace_id`.

The analysis of a failing pod continues the trace of the agent's report that asked for it: one trace shows the report, how long the analysis waited (`zelqora.waited_seconds`), the AI's answer and the queries. Each run of a scheduled job is a trace of its own, called `job` and its name, for example `job k8s_cluster_poller`. A run that failed is marked as failed with the name of what failed, and one that another worker had already taken carries `zelqora.skipped`.

#### Sign-in security
- Passwords need at least 12 characters (72 bytes at most, bcrypt's limit). Common, repetitive and email-based passwords are rejected.
- **Two-factor authentication (TOTP):** users turn it on under **Settings > Your account**. Admins can require it for the whole organization under **Settings > Sign-in** and reset a member's MFA under **Settings > People**. With the requirement on, members without MFA must enroll at their next sign-in, and older sessions can't be refreshed. SSO (OIDC) sign-ins rely on the identity provider's MFA.
- **Staying signed in:** the browser keeps a one-hour access token, and renews it with a refresh token (7 days, `REFRESH_TOKEN_EXPIRE_DAYS`) in a cookie that scripts can't read (`HttpOnly`, `SameSite=Strict`, sent only to the sign-in endpoints). Outside development the cookie is also `Secure`, so ZELQORA needs https: over plain http people are signed out after an hour, except on `localhost` (there too in Safari). Scripts that call the API and don't send `X-Zelqora-Session: cookie` get the refresh token in the JSON answer, and send it to `/api/v1/auth/refresh` in the body.
- Request bodies are capped at `MAX_REQUEST_BODY_BYTES` (default 6 MiB) inside the backend, chunked uploads included, not only by nginx.
- Each signed Slack webhook is accepted once. Set `REDIS_URL` so this holds across all workers.

#### Client addresses and rate limits
- Rate limits, login lockout and the audit log use the client's address. Behind a reverse proxy it comes from `X-Forwarded-For`, which is only read when the connection comes from an address in `TRUSTED_PROXY_IPS` (addresses and networks, comma-separated; default `127.0.0.1,::1`). The header is read from the right: the first address that isn't a trusted proxy is the client, so entries a client writes itself are ignored. `*` trusts any peer as one proxy and takes the address it reports; use it only when every request comes through that proxy.
- `docker compose` trusts private Docker addresses (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), where the frontend's nginx runs. Anyone who can reach the backend's port 8000 directly from a private address can therefore set their own address; in production, expose only the frontend, or set `TRUSTED_PROXY_IPS` to your proxy's address.
- Limits per minute: sign-in, registration, token refresh and SSO 30 per client address; other API requests 600 per client address. The public API 120 per API key, up to 600 from one address. Identity providers' SCIM requests are limited per SCIM token (1500), up to 6000 from one address. Agent telemetry pushes are limited per agent token (120; an agent pushes 4 times a minute), so many agents can share one NAT address, up to 6000 pushes a minute from one address. An address whose pushes are refused for a missing or invalid token 30 times in a minute gets 429 for every push until the minute is over.

#### Plans and limits
| Plan | Clusters | Nodes, in all clusters together | Users |
| --- | --- | --- | --- |
| Free | 1 | 10 | 3 |
| Pro | 10 | 50 | 25 |
| Enterprise | no limit | no limit | no limit |

- An organization created by signing up gets `SIGNUP_PLAN` (`free` by default). Organizations from before plans existed, and the ones named in the server's own settings, have no plan and no limits until you assign one. Self-hosting: set `SIGNUP_PLAN=enterprise`.
- Plans are set by the operator on the server, never through the API. Each change is in the organization's audit log (`ORG_PLAN_CHANGED`).

  ```bash
  docker compose exec backend python -m app.manage_plans list
  docker compose exec backend python -m app.manage_plans set <organization id> pro   # or free, enterprise, none
  ```
- A limit is checked when something is added: connecting a cluster, restoring a backup, inviting a user, joining with an invite, a first single sign-on, reactivating a suspended user. What doesn't fit is refused (HTTP 402) with the reason. Moving to a smaller plan never disconnects a cluster or a user.
- Nodes are never refused: a connected cluster can grow past the limit and keeps its monitoring and fixes. An organization that uses all its nodes can't connect another cluster. Nodes are counted as each cluster last reported them, so an agent that can't list nodes adds none.
- `manage_plans list` shows under `OVER` which limits an organization is over. Nothing else happens, so follow up with them yourself.
- Demo clusters don't count, unless an agent reports to one. Suspended users don't count. An open invite holds a place when another invite is created.
- Admins see their plan and what they use of it under **Settings > Plan**; the organization ID is under **Settings > Your account**, and every member can read it at `GET /api/v1/org/plan`. The limits themselves are in `backend/app/services/plans.py`.

#### Accounts and sign-up
- People who sign up with a password confirm their email address first: ZELQORA emails a link that works once, for 24 hours, and the account is created when they open it and enter the password they chose. Until then nothing holds the address, so its owner can still sign up. The answer to a sign-up doesn't tell whether the address already has an account; its owner gets an email that says so.
- Invites are emailed when the admin gives an address: opening that link and choosing a password is enough. The token shown under **Settings > People** works too, for an invite you'd rather pass on yourself, but its user confirms their address first. ZELQORA emails at most 50 invites a day for one organization, and 5 to one address.
- `SIGNUP_INVITE_ONLY=true` lets nobody sign up without an invite, so nobody starts an organization of their own (default `false`; `true` on Render). Existing accounts, and an organization's own single sign-on and SCIM, are unaffected, and the operator can still create accounts on the command line. A sign-up without an invite that was waiting for its confirmation is refused too.
- `OPERATOR_EMAILS` names who runs this server: the addresses of their accounts, separated by commas (default: nobody). While they are an admin of their own organization, they see **New customers** under **Settings > This server** and can invite somebody there to start an organization: that person becomes the admin of a new, empty one on the sign-up plan, also with `SIGNUP_INVITE_ONLY=true`. Neither sees the other's clusters or members. The right comes only from this setting, so no admin can give it to anybody in the app. An identity provider can't either: these addresses can't use single sign-on, SCIM can't create an account with one, and its groups never change their role, so an operator signs in with a password. Their organization can't be deleted while they are in it.
- **Access to chosen clusters:** an admin can limit a viewer or an operator to some clusters, under **Settings > People** or already in the invite (API: `all_clusters: false` with `cluster_ids` on `PATCH /api/v1/org/members/{id}` and `POST /api/v1/org/invites`). Every list, page, export, live update, chat answer, alert destination and repository then holds only those, and another cluster's ID answers as one that doesn't exist. It counts at once, also where the person is signed in. Who has no limit keeps what they have.
  - An admin always sees every cluster, so a limit doesn't go with that role. One that was set before counts again when they stop being an admin.
  - Somebody who is limited can't connect a cluster, doesn't see the Argo CD and Flux lists, and gets no logs or metrics from Prometheus or Loki, because those cover every cluster and can't be split by it.
  - Accounts that come from single sign-on or SCIM start without a limit, unless a group gives them one.
  - Going back to an older server version (migration 040's downgrade) suspends the limited members and deletes their unused invites, so nobody suddenly sees everything.
- **API keys:** an admin makes keys for the organization's own scripts under **Settings > Your data** (API: `/api/v1/org/api-keys`). A key only reads, only the addresses of the [public API](docs/PUBLIC_API.md), and only the clusters chosen for it. It ends after a year at most and can be withdrawn at any time. It is shown once and stored as a hash. Going back to an older server version (migration 042's downgrade) deletes the keys, so scripts that use one stop working.
- **Teams:** an admin gives several people the same role and clusters at once, under **Settings > People** (API: `/api/v1/org/teams`). A group of the identity provider can do the same: choose its role and clusters under **Settings > Sign-in** (API: `PUT /api/v1/org/groups/{id}/role`, with `all_clusters` and `cluster_ids`). Before anything is saved, ZELQORA says whose access changes (API: `preview: true`).
  - A role counts only for its own team's clusters. Somebody can be an operator of one team's clusters and only look at another's. A change to one of those others is refused.
  - While somebody is in a team, their role comes from it, and so do their clusters once one of their teams has chosen clusters. Neither is changed by hand then. A team for all clusters gives those the person may see anyway: a limit set by hand still holds.
  - Somebody who leaves their last team gets the default role of the single sign-on settings, or keeps a lower one. If a team had chosen clusters, they see none until an admin or a team gives them some.
  - Teams never change an address in `OPERATOR_EMAILS`, and an organization always keeps an active admin.
  - Going back to an older server version (migration 041's downgrade) deletes the teams and suspends the people whose teams had chosen clusters.
- **Forgot password?** on the sign-in screen emails a link that works once, for an hour, to choose a new password. That signs the account out everywhere, and a second factor is still needed to sign in. The answer doesn't tell whether the address has an account. An account that uses single sign-on gets no link while its organization's single sign-on is on, and a suspended one gets none; the email says so. At most 5 of these emails an hour go to one account.
- Accounts that existed before, and people who join through OIDC, SAML or SCIM, have nothing to confirm.
- This needs a mail server (`SMTP_HOST`, `SMTP_FROM` and the other settings under [Outbound alerts](#outbound-alerts)) and the service's public address (`SAML_SP_BASE_URL`), which the links open. Without a mail server, development creates accounts at once, and every other environment refuses to sign anybody up.
- A signed-in user changes their password under **Settings > Your account**, with the current one. This device stays signed in, every other one is signed out, and the user gets an email about it when a mail server is set. Five wrong passwords in five minutes lock it, and sign-in from that address, for a minute.
- The operator can create accounts and set passwords without email, on the command line. It asks for the password (or reads it with `--password-stdin`):
  ```bash
  docker compose exec backend python -m app.manage_users create you@example.com                                  # admin of a new organization
  docker compose exec backend python -m app.manage_users create you@example.com --org <organization id> --role viewer
  docker compose exec backend python -m app.manage_users set-password you@example.com                            # signs the account out everywhere
  ```

#### Outbound alerts
- Admins add alert destinations per organization on the **Alerts** page (or through `/api/v1/alerts/destinations`): Slack, Teams or Discord incoming webhooks, a generic JSON webhook, or email. Each picks a minimum severity, its clusters (all, or a list) and its events (new incident, agent offline). Operators can send a test message to a destination; viewers see the list and each destination's last delivery result.
- Webhook URLs and recipient lists are stored encrypted with `ZELQORA_ENC_KEY`; the API only shows a masked hint. URLs are checked against the outbound-request rules (https, no private addresses) when saved and again when sent.
- Generic webhooks are signed: `X-Zelqora-Signature: sha256=<hex>` is an HMAC-SHA256 of `<X-Zelqora-Timestamp>.<body>` with the secret shown once when the destination is created.
- Email needs an SMTP server from the operator: `SMTP_HOST` and `SMTP_FROM` (required), `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, and `SMTP_SECURITY` (`starttls`, the default; `ssl`; or `none`).
- An alert says what broke, where, when it was detected and the likely cause, and links to the incident; an alert about a silent agent links to its cluster. The link needs the service's public address (`SAML_SP_BASE_URL`): without it alerts are sent without a link. It carries only the incident's or cluster's ID, and opening it needs a sign-in. A test message has a link too, so you can see whether it works.
- The generic webhook's JSON has `event`, `org_id`, `cluster_id`, `cluster_name`, `severity`, `issue_type`, `summary`, `details`, `pod_name`, `namespace`, `incident_id`, `since` (when the incident was detected, or a silent agent's last report), `cause`, `url` and `timestamp`. What isn't known is `null`.
- The same alert (org, cluster, pod, issue) is sent at most once every 5 minutes.

#### AI investigation (off by default)
With an organization's own AI model connected (**Settings > AI and data sources**), the AI explains a failure from the failing pod's own report. Turn on **Look things up before diagnosing** to let it look for the cause elsewhere first, for example the crashed database behind a refused connection.

- It can look at recent changes, other failing pods, the state of a workload, past incidents and fixes, and nodes, plus logs and memory/CPU trends when Loki or Prometheus is connected. Everything is read-only and limited to the failing pod's cluster. No agent update is needed.
- Each diagnosis makes at most 5 lookups, and each batch of failing pods gets at most 3 investigations (one per workload); the rest are diagnosed the usual way.
- It uses up to 7 requests to your AI provider for a diagnosis instead of 1, on your own key.
- What was looked up is listed on the issue under **What the AI checked** and in the incident's history. Fixes are chosen, approved and run exactly as before.
- If the model can't use lookups, or the investigation fails, the usual diagnosis is shown.

#### Audit log export (SIEM)
- Admins add up to 5 exports per organization on the **Audit Log** page (or through `/api/v1/audit-logs/exports`): a Splunk HTTP Event Collector (address, token, optional index) or a signed JSON webhook for other tools. An export starts with new events or with the whole log.
- The worker sends new events every 15 seconds, in the order of the audit chain, up to 100 per request. If the receiver is down or refuses them, they wait and are sent again after 30 seconds, then with growing delays up to an hour, for as long as it takes; **Send test event** ends the wait once it gets through. Nothing is skipped, so an event the receiver keeps refusing holds up the ones after it until the cause is fixed. An event can arrive twice when an answer is lost: drop repeats by its `id`.
- Splunk events have `sourcetype` `zelqora:audit` and the entry's own time. Leave *indexer acknowledgement* off for the token. Webhook requests are `{"type": "zelqora.audit", "org_id": …, "events": […]}` (`zelqora.audit.test` for a test), signed like the alert webhooks: `X-Zelqora-Signature: sha256=<hex>` is an HMAC-SHA256 of `<X-Zelqora-Timestamp>.<body>` with the secret shown once. Any 2xx answer accepts the batch.
- Receivers need https, a public address and a trusted certificate. URLs, tokens and secrets are stored encrypted and never shown again, and a new Splunk address needs the token again.
- Each event has `prev_hash` and `entry_hash`, so a receiver can check its copy. For a hash starting with `v2:`, the rest is the SHA-256 (hex) of this JSON array, written without spaces and with non-ASCII characters as they are (UTF-8): `["zelqora-audit-v2", id, org_id, actor_id, actor_email, action, target, result, ip_address, details, created_at, prev_hash]`, with `""` for null.
- Failures show on the page, and count as `audit_export` in `zelqora_background_errors_total`.

#### Signed fixes
- Each fix the server sends to an agent is signed with Ed25519, using `ACTION_SIGNING_PRIVATE_KEY`, which the database never sees: a copy of the database is not enough to make an agent change a cluster. (The older HMAC signature, keyed on the token hash the database stores, was removed in agent 1.7.0.)
- Generate a key pair with `python -m app.core.action_signing generate` (from `backend/`). Put the private key in the backend's secrets as `ACTION_SIGNING_PRIVATE_KEY`; the public key is shown by `GET /api/v1/system/status` (`action_signing_public_key`) and is added to the install commands in **Add cluster** and the cluster's agent tab. The backend refuses to start with a malformed key, and outside development without one. In development without a key it signs with a key made at startup and logs its public key; agents then need that key again after every restart.
- Agents run a fix only when its Ed25519 signature is valid for the server's public key (chart value `actionSigningPublicKey`, or `ACTION_SIGNING_PUBLIC_KEYS` for the standalone agent), made for their own cluster token, not expired and not seen before. An agent without the key still reports telemetry but runs no fixes; the chart requires the key with the remediation profiles. Agents before 1.6.0 can't check the signature and run no fixes. Existing installs: `helm upgrade` with `--set-string actionSigningPublicKey=<key>`.
- A signature is valid for `ACTION_SIGNATURE_TTL_SECONDS` (default 900, 60 to 3600); the agent allows 5 minutes of clock difference.
- To change keys: give agents both public keys (comma separated), switch the server's private key, then remove the old public key.

#### Audit log integrity
- `audit_logs` is append-only **in the database**: triggers (Alembic `011`) reject `UPDATE`, `DELETE` and `TRUNCATE`, including raw SQL and bulk deletes. A log goes only as a whole, when its organization is deleted (migration 031; [how](docs/BACKUP_AND_DR_RUNBOOK.md#33-delete-an-organization)). A database owner can still drop the triggers, which is what the anchors below are for.
- Every entry is SHA-256 hash-chained per org. `GET /api/v1/audit-logs/verify` checks the chain from the org's signed checkpoint (`mode: "incremental"`): each org's latest valid anchor is kept in `audit_chain_checkpoints` (migration 020), and the check proves its signature, that the entry it ends at is still there unchanged, that every entry added since hashes and links up, and that the org has exactly those entries plus the checkpoint's (so an entry only deleted, or only inserted, before it is caught). Without a valid checkpoint, or when something doesn't add up, it checks the whole chain (`mode: "full"`), which `?full=true` always does. Entries before the checkpoint aren't read, so a change there that keeps the entry count (an entry edited, even with its own hash recomputed, or deleted and replaced) is found only by the full check: the worker runs it on each org whose last full check is older than `AUDIT_FULL_VERIFY_HOURS` (default 24; the time is stored, so restarts don't postpone it) and logs `AUDIT_CHAIN_BROKEN` (counted as `audit_chain_broken` in `zelqora_background_errors_total`). A full check that finds a chain broken drops its checkpoint, so every later check and anchor is a full one and keeps reporting it. Unlike the full check, the checkpoint also catches a chain cut back past it (`CHECKPOINT_HEAD_MISSING`).
- Signed chain-head **anchors** catch deletion of the newest entries, which a hash chain alone cannot. Every `AUDIT_ANCHOR_INTERVAL_MINUTES` (default 15) the leader writes an `AUDIT_ANCHOR {...}` line to the `zelqora.audit.anchor` logger and, if `AUDIT_ANCHOR_WEBHOOK_URL` is set, posts the anchors there. Admins can also fetch one with `GET /api/v1/audit-logs/anchor`. Keep anchors outside ZELQORA and check one later with `POST /api/v1/audit-logs/verify-anchor`.
- Set a separate `AUDIT_ANCHOR_KEY` that the database never sees; otherwise anchors are signed with a key derived from `ZELQORA_ENC_KEY`.

#### Problems of the server itself
Every five minutes ZELQORA checks itself: the database, Redis, its background jobs, the worker, its own errors, and the age of the last backup (with docker compose). It emails the people in `OPERATOR_EMAILS` when a problem is there at two checks in a row, again every day while it lasts, and once when it is over. This needs a mail server (`SMTP_HOST`, `SMTP_FROM`). Without one, the log has a line `SERVER_PROBLEM …`.

- **Try it:** under **Settings > This server**, **Problems of this server**, **Send a test email**.
- **A server that is down can't email you.** Let an uptime checker outside open `https://<your address>/readyz` every few minutes. It answers 200 while the API and its database work.

#### Replacing the encryption key
`ZELQORA_ENC_KEY` encrypts what ZELQORA stores for you: AI keys, alert addresses, access tokens, single sign-on and two-step sign-in secrets. To replace it without entering them again:
1. Set `ZELQORA_ENC_KEY_PREVIOUS` to the key you use now, and `ZELQORA_ENC_KEY` to a new one (`openssl rand -hex 32`). Change both together, for the API and the worker, and restart. ZELQORA then reads secrets with either key and writes them with the new one.
2. Wait. Five minutes after the start, the worker encrypts the stored secrets with the new key.
3. **Settings > This server** tells you when no stored secret needs the previous key (for the people in `OPERATOR_EMAILS`; the worker also logs it). Then remove `ZELQORA_ENC_KEY_PREVIOUS` and restart.

- Replace one key at a time: finish one replacement before you start the next.
- **Changed the key without step 1?** Nothing is lost while you have the old key: set it as `ZELQORA_ENC_KEY_PREVIOUS`. Secrets no key can read are left as they are, and **Settings > This server** counts them.
- **Backups** made before the replacement need the old key: keep it as long as you keep them. After restoring one, set it as `ZELQORA_ENC_KEY_PREVIOUS` again.
- Without an `AUDIT_ANCHOR_KEY`, audit anchors are signed with a key made from `ZELQORA_ENC_KEY`: those from before the replacement can't be checked once `ZELQORA_ENC_KEY_PREVIOUS` is removed.
- If the old key may be known to somebody else, a new key protects what is stored from now on, not copies of the database they already have. Replace the secrets themselves too.

#### Release images & supply chain
Images are published to GHCR as `ghcr.io/a1exxx779/saas-future-project/<backend|frontend|agent>`. Each build is tagged `sha-<commit>`; release builds (tag `zelqora-vX.Y.Z`) also get `X.Y.Z` and `X.Y`. `latest` still moves with `main`, but don't deploy it: pin a version, or better, a digest.

Only the newest 3 commit builds of each image are kept: after each push the pipeline deletes older `sha-<commit>`-only builds, the cosign signatures and attestations of deleted images, and untagged versions older than a day (`scripts/ghcr_prune.py`). Releases, and the signatures and attestations of every kept image, are never deleted, so pin a release (or its digest) for anything that must stay pullable.

Every pushed image is signed with cosign (keyless, GitHub OIDC) and carries an SPDX SBOM attestation and SLSA build provenance. Verify before deploying:

```bash
IMG=ghcr.io/a1exxx779/saas-future-project/agent:1.13.0
cosign verify "$IMG" \
  --certificate-identity-regexp '^https://github.com/a1exxx779/saaS-future-project/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
cosign verify-attestation --type spdxjson "$IMG" \
  --certificate-identity-regexp '^https://github.com/a1exxx779/saaS-future-project/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
cosign verify-attestation --type slsaprovenance1 "$IMG"   --certificate-identity-regexp '^https://github.com/a1exxx779/saaS-future-project/'   --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Pin the digest that `cosign verify` printed (also listed in each deploy run's summary):
- Helm agent chart: `--set image.digest=sha256:...` (takes precedence over `image.tag`; with neither set, the chart uses its `appVersion`, which release-please keeps on the current release).
- Docker Compose: third-party images (`postgres`, `redis`) are already digest-pinned and Renovate keeps the pins current.

#### Agent Helm chart
Each release also publishes the agent's chart to GHCR as a signed OCI chart, `oci://ghcr.io/a1exxx779/saas-future-project/charts/zelqora-agent`. Its version is the ZELQORA release, and by default it runs the agent image of that release. The **Add cluster** dialog shows the install commands for your server's release; they look like this:

```bash
# 1. Store the agent token in a Secret. It is pasted at a hidden prompt, so it never appears in a command line
#    (shell history, the process list) or in Helm's release record.
#    The braces keep the lines together, so a terminal can't give the next line as the answer.
{
kubectl get namespace zelqora-system >/dev/null 2>&1 || kubectl create namespace zelqora-system
printf 'Agent token: '; stty -echo; read -r ZQ_TOKEN; stty echo; echo
case "${#ZQ_TOKEN} $ZQ_TOKEN" in
"40 zq_live_"*)
kubectl -n zelqora-system delete secret zelqora-agent-token --ignore-not-found
printf '%s' "$ZQ_TOKEN" | kubectl -n zelqora-system create secret generic zelqora-agent-token --from-file=cluster-token=/dev/stdin
unset ZQ_TOKEN
kubectl -n zelqora-system get deployment zelqora-agent >/dev/null 2>&1 && kubectl -n zelqora-system rollout restart deployment/zelqora-agent
;;
*) echo 'That is not an agent token (zq_live_ and 32 more characters): nothing was stored. Copy it again and paste these lines again.' ;;
esac
}

# 2. Install the agent, read-only.
helm upgrade --install zelqora-agent oci://ghcr.io/a1exxx779/saas-future-project/charts/zelqora-agent \
  --version 1.14.1 --namespace zelqora-system \
  --set-string saasUrl=https://zelqora.example.com --set clusterTokenSecretName=zelqora-agent-token --set-string clusterName=prod \
  --set rbac.profile=readonly
```

`rbac.profile` sets what the agent may change. It reads pods, workloads, jobs, events, metrics and how full volumes are, in every namespace in all three profiles.

| Profile | Changes | Self-heal from ZELQORA |
| --- | --- | --- |
| `readonly` (default) | nothing | refused; fixes are shown as commands to run yourself |
| `remediation-namespaced` | only in `rbac.remediationNamespaces`, e.g. `--set 'rbac.remediationNamespaces={payments,web}'` (a Role and RoleBinding in each; the namespaces must exist) | allowed in those namespaces, refused elsewhere |
| `remediation` | every namespace | allowed (subject to the cluster's remediation policy) |

The agent (1.4.0+) reports its profile with its telemetry, and ZELQORA refuses a fix the profile doesn't allow before queuing it, with what to change. If Kubernetes still refuses a fix (an older agent, or `agent.py` run with a limited kubeconfig), the fix's result says so. To change the profile later, run `helm upgrade` with `--reuse-values --set rbac.profile=...`. To replace the token, replace it in ZELQORA (the cluster's **Agent and token** tab) and run step 1 again: it stores the new token and restarts the agent.

**A cluster that reaches the internet only through a proxy** needs the proxy's address: add `--set-string proxyUrl=http://proxy.example.com:3128` to the Helm command. The agent then connects to ZELQORA through it. It still talks to the cluster's API server and kubelets directly (the chart sets `HTTPS_PROXY`, `HTTP_PROXY` and `NO_PROXY`).
- **With a user name and password**, store the address in a Secret and name that instead: `--set proxyUrlSecretName=zelqora-agent-proxy`. The chart refuses a password in `proxyUrl`, where anybody who can read the Deployment would see it. The key is `proxy-url` (`proxyUrlSecretKey` changes it), and special characters are written as in any URL (`%40` for `@`). The connect window and the FAQ in the app have the command that asks for the address and stores it. Restart the agent after changing the Secret.
- **A proxy that decrypts HTTPS** must leave the ZELQORA address alone: the agent accepts only certificates from public authorities.
- `agent.py` outside the cluster uses `HTTPS_PROXY` and `NO_PROXY` from its environment, like `kubectl`.

**A fix waiting for approval shows what it would do.** The Approvals page shows, for each fix, what changes (the workload, how many pods are replaced, how many copies are ready, the image and revision) and what users would notice. The agent (1.10.0+) also checks the fix with a Kubernetes server-side dry run as soon as it is proposed: the API server checks the agent's permissions, validation, quotas and admission webhooks, and nothing changes. The page shows whether it passed, the commands and why it failed, and can run it again. The dry run uses the same permissions as the fix, so a read-only agent's dry run fails with what to change. Older agents get no dry run; the page says to update. Each fix also shows its rollback plan: what the agent does by itself if the fix fails (it undoes a restart or memory raise whose new pods never get ready), how the fix is watched afterwards, and whether and how it can be undone by hand, with the command to run. A deleted pod or cleared finalizers can't be undone, and the page says so before you approve.

**A rejected fix stays away.** After somebody rejects a fix, ZELQORA doesn't propose it again while the incident is open. For a fix of an app that covers all its pods and lasts at least 24 hours, or until the app runs a new version; for a runbook also until its steps are edited. Another kind of fix can still be proposed. An operator can always start the rejected fix, and the last decision counts.

**A rollback goes back to a version that worked.** When a new version crashes, or its image can't be downloaded, ZELQORA proposes going back, also when Kubernetes already calls the update finished (an app without a readiness probe counts as ready before it crashes). It picks the last version that ran for 5 minutes without an error, skips restarts of the broken version and other versions that crashed, and names the revision in the command you approve (agent 1.16.0+). An app that crashes after working for a while is not rolled back: its version isn't the likely cause. A restart that just failed isn't suggested again for an hour.

**Apps that fail without crashing are reported too.** The agent (1.18.0+) reports three more failures, each with its cause: an app that runs but never becomes ready, a pod stuck while starting (a missing secret file, a volume that can't be attached, no network), and a container that can't be started (a wrong start command). An app that only starts slowly isn't reported: a new one gets 5 minutes to become ready, or longer when its own startup or readiness check allows more; one that was ready before is reported after 2 minutes. A stuck pod is reported after 2 minutes when Kubernetes names a cause, and after 15 minutes otherwise, because a large image can take long to download. When a new version caused it, ZELQORA proposes going back to the last version that worked; for an app that isn't ready, a person always approves this. Otherwise it explains what to check. To give every app more time, set `unreadyAfterSeconds` in the agent's Helm chart (`UNREADY_AFTER_SECONDS` for `agent.py`). Clusters connected with a kubeconfig report the third failure only.

**An init container that never finishes is reported too** (agent 1.25.0+). The app can't start before it, and Kubernetes waits forever without calling it an error. ZELQORA reports it after 15 minutes, with its log, and says that it may only be doing long work. Where yours do, raise `initAfterSeconds` in the chart (`INIT_AFTER_SECONDS` for `agent.py`). Sidecars and the pods of jobs are left out.

**A killed app is called out of memory only when Kubernetes says so.** Exit code 137 alone only means that a container was killed, and a failed health check ends the same way. Agents before 1.25.0 called both out of memory. ZELQORA now names the health check when it finds it, and doesn't offer more memory on a guess.

**Failed jobs and volumes that are almost full are reported too.** The agent (1.19.0+) reports a job once Kubernetes gives up on it, or after three failed attempts while it still tries; one failed attempt that is tried again is no problem and opens nothing. A CronJob has one incident, however many of its runs fail, until a later run succeeds (or for 7 days, when it is suspended); any other failed job is reported for 7 days or until it is deleted. A volume is reported from 90% of its space or of its number of files, and until it is 5 points below that (`volumeFullPercent` in the chart, `VOLUME_FULL_PERCENT` for `agent.py`). Each shows the cause, the log or who uses the volume, and what to do. ZELQORA changes nothing by itself here.

**It can run a failed job again and make a volume bigger, once somebody approved it** (agent 1.20.0+). Both always wait for approval, also when a person starts them and when the cluster's rules let other fixes run by themselves: some jobs must not run twice, and a volume can't be made smaller again.

- **A job** runs again as a new job, a copy named after it; the failed one stays with its log. A CronJob gets one extra run, with its definition as it is now. ZELQORA doesn't offer it when a copy would fail the same way (it ran out of memory, or its start command is wrong), when Kubernetes, Helm, Argo CD or an operator runs the job again, or when a CronJob runs every hour anyway or is suspended. The agent checks again before it starts anything: a job that runs or worked meanwhile isn't started, and one approval never starts it twice.
- **A volume** is made half as big again, at least 1 GiB more, when its storage class allows it. The approver sees the size, and it is signed with the fix. The agent never makes it more than twice as big in one step (or 2 GiB more), and ZELQORA not more than twice a day. The fix counts as done when the node measures that there is room again.
- **Each is proposed once per incident.** After somebody rejected it, or when it didn't solve the problem, ZELQORA doesn't propose it again until the next incident. An operator can still start it.
- **New permissions** in the `remediation` profiles of the agent's chart: `create` for `jobs` and `patch` for `persistentvolumeclaims`. The `readonly` profile still changes nothing.
- **A cluster with saved rules** keeps them: an admin allows the two under *Automation*, *Rules*. Clusters without saved rules allow them.

- **New read permissions**, in the agent's chart from this version on, in every profile: `jobs` and `cronjobs`, `storageclasses`, and `nodes/stats`. How full a volume is only the kubelet of its node knows, so the agent asks it directly (port 10250), once a minute. The chart doesn't ask for `nodes/proxy`, the usual other way: that permission also allows running commands in every container of the node.
- **When it can't tell**, the cluster's window says so under *Not checked in this cluster*, with the reason: the Helm release is older than this chart, a network rule blocks the port, the storage doesn't report how full it is (hostPath, the default storage of kind and minikube), or the cluster's CA didn't sign the kubelet's certificate. For the last one, on kubeadm clusters, turn on [`serverTLSBootstrap`](https://kubernetes.io/docs/tasks/administer-cluster/kubeadm/kubeadm-certs/#kubelet-serving-certs); the agent never sends its token to a node it can't verify.
- `agent.py` outside the cluster reads the same figures through the API server, with the permissions of the kubeconfig it runs with. Clusters connected with a kubeconfig report neither jobs nor volumes.

**A Service that leads to no ready pod is reported too** (agent 1.26.0+). Its callers get no answer, and Kubernetes doesn't call that an error. ZELQORA reports it after 5 minutes (`serviceAfterSeconds` in the chart, `SERVICE_AFTER_SECONDS` for `agent.py`) and says why: no pod has the labels it looks for, Kubernetes can't create its pods, the pods wait for something else to confirm them (a readiness gate), or they have no port of the name it uses. It proposes no fix: only you know which side is wrong.

- **One incident for a crashed app.** Its own incident names the Services that are down because of it; they get none of their own.
- **Not a problem:** an app scaled to zero, a Service without a selector, one whose pods belong to a job, one that an operator manages, and one that looks for a label the running app sets itself, such as the replica of a database with a single copy.
- **What it can't tell:** whether anything listens on a port given as a number. Kubernetes accepts any number. When the number isn't among the ports that the app's pods list, the cluster's window says so under *Not checked in this cluster*.
- **New read permission**, in the agent's chart from this version on, in every profile: `services`. A cluster with an older chart says that Services aren't checked. Clusters connected with a kubeconfig don't report them.

**An Ingress or a Gateway API route that points to a Service or port that doesn't exist is reported as well** (agent 1.27.0+). Kubernetes accepts it, and whoever opens the address gets an error. ZELQORA reports it after the same 5 minutes, names the address and, when there is one of almost the same name, the Service that was probably meant. It proposes no fix.

- **A Service that is there but has no ready pod** is one incident, the Service's or its crashed app's. It names the web addresses that lead to it.
- **What is checked:** Ingress, and HTTPRoute and GRPCRoute of the Gateway API when the cluster has it. Not checked: routes of other programs (Istio's VirtualService, Traefik's IngressRoute, OpenShift's Route), TCP, UDP and TLS routes, and whether a route may use a Service in another namespace (ReferenceGrant).
- **Not a problem:** a redirect that the Ingress controller answers itself, an action of the AWS load balancer controller, a route with weight 0, and a route to an app scaled to zero.
- **What it can't tell:** whether an Ingress works that names the app's own port (`targetPort`) instead of the Service's. ingress-nginx accepts that, other controllers may not. The cluster's window says so under *Not checked in this cluster*.
- **New read permissions**, in the agent's chart from this version on, in every profile: `ingresses`, `httproutes` and `grpcroutes`. A cluster with an older chart says what isn't checked.

**A certificate that expires soon, or that couldn't be issued or renewed, is reported before visitors notice** (agent 1.28.0+). The agent still can't read Secrets, where certificates are kept. It learns the dates in two other ways:

- **From cert-manager**, when the cluster has it: a Certificate that has expired, one whose renewal is late (by a day, or by a tenth of its lifetime when that is less), one that will expire without a planned renewal, and one that wasn't issued or ready for an hour. The incident says what cert-manager said last and which web addresses use the certificate.
- **From the address itself**, for every other certificate: about once an hour the agent opens the HTTPS addresses of Ingresses and Gateways and reads the certificate that they show to everybody. It is reported from 21 days before the end (`certificateExpiresDays` in the chart, `CERTIFICATE_EXPIRES_DAYS` for `agent.py`), or when a quarter of its lifetime is left if that is later, because short-lived ones are renewed later. A certificate that cert-manager renewed but that the address doesn't show yet is reported too.

What to know about it:

- **What the agent opens:** the address that the cluster itself gives for the Ingress or Gateway (its status), never one of its own pod or its node's (loopback and link-local addresses). It makes only the TLS handshake and sends no request. At most 50 in one report, 10 at once, for 3 seconds each. `--set checkAddressCertificates=false` (`CHECK_ADDRESS_CERTIFICATES=false` for `agent.py`) turns it off; then only cert-manager's dates are known.
- **One incident per certificate**, also when many addresses show it. It closes within about 5 minutes after the new one is in use. An address that stops answering keeps its last known date for a day.
- **It proposes no fix:** what stops a renewal is usually outside the cluster, such as a DNS name or the certificate authority.
- **What it can't tell**, the cluster's window says under *Not checked in this cluster*: an address that the agent can't reach from where it runs, an Ingress without an address in its status, and one that shows a certificate for another name. Not checked at all: routes of other programs (Istio, Traefik, OpenShift), and certificates used only inside the cluster unless cert-manager looks after them.
- **New read permissions**, in the agent's chart from this version on, in every profile: `certificates` of cert-manager and `gateways`. Neither gives access to a private key.

**It can lower a CPU or memory request that no node can satisfy, once somebody approved it** (agent 1.21.0+). A pod that asks for more than any node has waits forever, and Kubernetes only says that no node is available. ZELQORA says how much it asks for and how much the largest node it may run on has.

- **The new number comes from a measurement**, never from a guess. While copies of the app work, for example those of the version before, the agent remembers the most that each container used in the last 24 to 48 hours. It proposes what those copies ask for; or half as much again as the most they used, when that is more. Copies that ask for nothing count as 100m CPU and 128 MiB. Limits stay as they are.
- **Without a measurement there is no number**, only the explanation and what to do: when metrics-server isn't installed, when no copy of the app ever worked, or before there are figures for 5 minutes. The figures start again when the agent restarts.
- **It isn't offered** when the app really needs that much (it then says to add a larger node), when no node has enough free now, when the cluster's autoscaler is already adding a node, when the Vertical Pod Autoscaler sets the requests, or for anything but a Deployment or StatefulSet.
- **It is checked again and undone if needed.** The approver sees the number, and it is signed with the fix. The agent refuses when the app used more meanwhile or the request changed. If the new pods don't become ready, it goes back to the old request. ZELQORA then doesn't propose it again for at least a day.
- **A fix ZELQORA proposes always waits for approval.** One that a person starts follows the cluster's rules. A cluster with saved rules needs an admin to allow *Lower a CPU or memory request* under *Automation*, *Rules*. It needs no new permissions.
- If a Helm chart or a Git repository sets the request, lower it there too, or its next update brings the old one back.

**It names the apps that ask for much more than they use, and can lower what they ask for, once somebody approved it** (agent 1.29.0+). What an app asks for is kept free for it, so it costs the same whether the app uses it or not. The **Costs** page lists each such app with the most it used, for how long that was measured, the request that would be enough and the estimated saving. An operator can propose the change from there.

- **Who is named:** a Deployment or StatefulSet that asks for more than twice the most it used in at least 24 hours of measurement, of which the last 24 to 48 hours count. All its copies must be ready, and the saving at least 100m CPU or 128 MiB over all of them. A shorter measurement could have seen only the night. `COST_MEASURED_SECONDS` (10 to 86400, for `agent.py`) shortens it on a test cluster.
- **What a day misses:** what an app does less often, such as once a week. So the page and the approval say how long it was measured. The agent keeps the figures in its memory: they start again when it restarts.
- **The new number** is half as much again as the most it used, and never below 100m CPU and 128 MiB. Limits stay as they are.
- **It always waits for approval,** whoever proposes it and whatever the cluster's rules are. It then runs, is checked and is undone like the fix above: if the new pods don't become ready, the app gets its old request back. It isn't run when the app has an open incident. With a connected repository it can become a pull request instead.
- **Left out, and named with the reason:** apps whose autoscaler counts copies in percent of the request (a lower request would start more copies), whose requests the Vertical Pod Autoscaler or an operator program sets, whose updates are paused, or whose pods change only when somebody deletes them. Kubernetes' own namespaces are never looked at.
- **The saving is an estimate** at the page's prices. The bill gets lower only once the cluster needs fewer or smaller nodes. It is part of the idle cost of the namespaces, not added to it.
- **Unused volumes** stay a manual step, because deleting one deletes its data.
- **New read permission**, in the agent's chart from this version on, in every profile: `horizontalpodautoscalers`. A cluster with an older chart or agent names no app, and the page says why.

**An incident closes when the error is really over.** A crashing app runs for a moment each time Kubernetes restarts it. The agent (1.17.0+) keeps reporting such a pod as failing until it has run for 5 minutes without a crash, so its incident stays open, its fix stays valid, and nobody is alerted twice. It closes at once when the pod is replaced or removed, or when a fix was verified. A pod that ends with an error while it is being deleted, for example during an update, opens none (1.18.1+).

**Runbooks: your own fixes, under the same rules.** An admin can define a runbook: up to 10 steps from a fixed set (restart, roll back, raise memory, scale to N copies, delete the pod, wait, check that every pod is healthy). There is no step that runs a command. An operator runs one on a pod's workload with `POST /api/v1/runbooks/{id}/run`. The run goes through the cluster's policy like any fix: it may wait for approval, where the approver sees every step, the dry run and the rollback plan. Each change step must be allowed by the policy; scaling is off until you allow `scale_replicas`. The server signs the steps with the run, so they can't be changed on the way. The agent (1.11.0+) runs them in order, verifies each change, and stops at the first one that fails. Editing a runbook doesn't change a run already started. The **Runbooks** page lists them, builds one step by step and runs one on a pod. It also offers admins ready-made ones for common failures to start from: an app that hangs, one that runs out of memory, a bad update, a stuck pod, more visitors than usual. They do nothing until an admin saves one, and everything in them can be changed first. A runbook can also be linked to error types (out of memory, crash loop, failing probe and so on, one runbook per error type): when one is diagnosed, that runbook is proposed instead of the built-in fix, and a proposal always waits for a person's approval, even in `auto` mode. The issue says which runbook was proposed, or why not (AI auto-heal off, the policy refused it). Clusters whose agent is older than 1.11.0 keep getting the built-in fix.

**Fixes that wait too long don't run.** A proposed fix waits for approval, then for the agent. It becomes *Expired, not run* instead of running when its error went away (its incident resolved), when its Deployment, StatefulSet or DaemonSet moved to another version since it was proposed (a rollback would otherwise undo the newer release; StatefulSets and DaemonSets need agent 1.14.0 or later), or when it waited more than `APPROVAL_EXPIRY_HOURS` (default 24) for approval or since its approval. Approving such a fix says why it expired. If the error is still there, the next telemetry proposes a fix for what is failing now.

**CPU and memory usage come from metrics-server.** Without it in the cluster, usage shows as *Not measured*: the CPU/memory history has gaps, and the cost report doesn't check those namespaces for over-provisioning (it says how many it skipped). Requests are what the pods request; a pod without requests adds nothing and is counted as a pod without requests. Agents before 1.5.0 estimated usage from requests when metrics-server was missing; the server recognises that estimate and drops it, but update the agent to stop sending it. Clusters connected with a kubeconfig read usage from metrics-server too, when the kubeconfig may read `pods.metrics.k8s.io`.

**Image vulnerabilities and compliance come from [Trivy Operator](https://aquasecurity.github.io/trivy-operator/), when it is installed in the cluster.** The agent (1.9.0+) reads its VulnerabilityReports, ConfigAuditReports and ClusterComplianceReports every `TRIVY_OPERATOR_INTERVAL` seconds (default 300, 60 to 3600) and sends a capped summary with its telemetry. It reads them a page at a time and keeps only what the summary uses (1.9.1+), so a cluster with many images doesn't run it out of memory. It never runs a scan; the chart only lets it `get` and `list` those three resources. The security audit shows each vulnerable image and failed configuration check as a finding labelled *Trivy Operator vulnerability scan* or *Trivy Operator config audit*, and each compliance report (for example CIS Kubernetes Benchmarks or the NSA hardening guidance) under the framework's own name with its pass and fail counts. Without Trivy Operator, the audit says so and shows the agent's own pod checks only.

**The security score** (0 to 100) counts each distinct failing check once, however many resources fail it: the check costs its severity's weight (critical 10, high 5, medium 2, low 0.5), more the more resources it affects (x1 for one, x2 for ten, x3 for a hundred), and the total penalty P gives 100 × e^(−P/100). Grades: A from 90, B from 80, C from 70, D from 60, F below. The audit lists the checks that cost the most.

Running `agent.py` outside the cluster, set the token in the `CLUSTER_TOKEN` environment variable; `--token` still works but logs a warning, as it puts the token in shell history and the process list. When the server refuses a report, the agent (1.15.0+) logs the reason, for example that the token was replaced.

Verify the chart before installing it:

```bash
cosign verify ghcr.io/a1exxx779/saas-future-project/charts/zelqora-agent:1.14.1 \
  --certificate-identity-regexp '^https://github.com/a1exxx779/saaS-future-project/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**Upgrading from the `k8s-pulse-agent` chart** (installed from a checkout with `./charts/k8s-pulse-agent`): upgrade the existing release in place, keeping its values. Its resources are renamed (`zelqora-agent`, `zelqora-agent-token`, ClusterRole `zelqora-agent`); Helm removes the old ones, and the agent restarts once.

```bash
helm upgrade k8s-pulse-agent oci://ghcr.io/a1exxx779/saas-future-project/charts/zelqora-agent \
  --version 1.14.1 --namespace zelqora-system --reuse-values
```

If the token was passed with `--set clusterToken`, `--reuse-values` keeps it; if it came from your own Secret (`clusterTokenSecretName`), that Secret is used as before. If neither works, rotate the cluster's token (`POST /api/v1/clusters/{id}/token/rotate`) and install with the new one.

### 2. Run Backend Locally
```bash
cd backend
python -m venv venv
# On Windows PowerShell:
.\venv\Scripts\Activate.ps1
# On Linux/macOS:
source venv/bin/activate

# Locked versions with hashes; requirements-dev.txt adds the test and lint tools.
# To change a dependency, edit requirements.in (or requirements-dev.in) and regenerate the lock
# with the uv command at the top of that file.
pip install --require-hashes -r requirements-dev.txt
$env:PYTHONPATH="."
uvicorn app.main:app --reload --port 8000
```

### 3. Run Backend Tests
```bash
$env:PYTHONPATH="backend"
python -m pytest backend/tests
```

---

## 📄 License
MIT License
