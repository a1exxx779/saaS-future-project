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
- **GitOps Drift Sentinel**: Continuous multi-cluster drift detection and automated reconciliation via ArgoCD & Flux Engine.
- **Executive SLA & FinOps Reports**: Comprehensive availability benchmarks (99.98% SLA), MTTR tracking, and cloud waste right-sizing calculations.
- **Pod Crash Loop Inspector**: Auto-detects `CrashLoopBackOff`, `OOMKilled`, `ImagePullBackOff`, and `Error` states with exact container exit codes and error logs.
- **Node Status Tracker**: Real-time detection of `NotReady` nodes, kubelet versions, and CPU/RAM capacities.
- **Namespace Resource Gauges**: Track requested vs. used CPU cores and RAM (MB) per namespace.
- **Dual Connection Engine**:
  - *Direct Mode (Agentless)*: Connect via Kubeconfig / ServiceAccount RBAC for reachable API servers.
  - *Agent Mode (Private VNets)*: Deploy a tiny outbound Helm agent (`charts/k8s-pulse-agent/`) that pushes telemetry outbound over HTTPS.
- **Multi-Tenant JWT Authentication**: Secure user sign-up/login (Bcrypt + JWT) with user-isolated cluster fleets.
- **Alerting Engine**: Formatted Slack / Webhook incident alerts dispatched automatically on pod/node failures.

---

## Architecture

```
┌────────────────────────────────────────────────────────────────────────┐
│                   Dashboard UI (React + Vite + Modern CSS)             │
│            - Cluster Cards | Pod Crash Inspector | Node Table          │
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
docker compose up --build
```
> **Note:** Postgres only applies `DB_PASSWORD` when it first initializes the `postgres_data` volume. If you already have a volume from an earlier run, either keep the old password (default `postgres_secret`) or change it in place with `docker compose exec postgres psql -U postgres -c "ALTER USER postgres PASSWORD '<new>';"` before restarting the backend. Running `docker compose down -v` also resets it, but **deletes all data**.

- **Frontend Dashboard**: [http://localhost:3000](http://localhost:3000)
- **Backend API Docs**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **Disaster Recovery & PITR Runbook**: [docs/BACKUP_AND_DR_RUNBOOK.md](docs/BACKUP_AND_DR_RUNBOOK.md)

### 2. Run Backend Locally
```bash
cd backend
python -m venv venv
# On Windows PowerShell:
.\venv\Scripts\Activate.ps1
# On Linux/macOS:
source venv/bin/activate

pip install -r requirements.txt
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
