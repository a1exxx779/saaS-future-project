# K8s Pulse — Multi-Cluster Health Check & Pod Sentinel Dashboard

> **Lightweight, real-time health monitoring and alerting engine for Kubernetes (AKS, EKS, GKE, Bare-Metal) designed for SMBs, DevOps agencies, and SaaS teams.**

![K8s Pulse Dashboard](https://img.shields.io/badge/Kubernetes-326CE5?style=for-the-badge&logo=kubernetes&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-61DAFB?style=for-the-badge&logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

---

## 🚀 Key Features

- **Fleet Health "Traffic Light" Dashboard**: Instant visual status (Healthy / Warning / Critical) across all registered Kubernetes clusters.
- **Pod Crash Loop Inspector**: Auto-detects `CrashLoopBackOff`, `OOMKilled`, `ImagePullBackOff`, and `Error` states with exact container exit codes and error logs.
- **Node Status Tracker**: Real-time detection of `NotReady` nodes, kubelet versions, and CPU/RAM capacities.
- **Namespace Resource Gauges**: Track requested vs. used CPU cores and RAM (MB) per namespace.
- **Zero-Agent / Dual Connection Mode**: Connect via Kubeconfig (Read-Only RBAC) or deploy an optional lightweight outbound telemetric agent for private VPC/VNet clusters.
- **Alerting Engine**: Send structured Slack / Webhook alerts when pods remain in failure states.

---

## 🛠️ Architecture

```
┌────────────────────────────────────────────────────────────────────────┐
│                   Dashboard UI (React + Vite + Modern CSS)             │
│            - Cluster Cards | Pod Crash Inspector | Node Table          │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ REST API
┌───────────────────────────────────▼────────────────────────────────────┐
│                    Backend Telemetry Engine (FastAPI)                  │
│            - K8s API Collector | Health Status Evaluator               │
│            - Slack / Webhook Alert Dispatcher                          │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │ K8s API (Inbound/Outbound)
                        ┌───────────▼────────────────────┐
                        │ Target K8s / AKS Clusters      │
                        │ (Pods, Nodes, Metrics Server)  │
                        └────────────────────────────────┘
```

---

## 📦 Quick Start (Local Development)

### 1. Run via Docker Compose (Recommended)
```bash
docker compose up --build
```
- **Frontend Dashboard**: [http://localhost:3000](http://localhost:3000)
- **Backend API Docs**: [http://localhost:8000/docs](http://localhost:8000/docs)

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

## 🛡️ Security & RBAC

When connecting live Kubernetes clusters, grant the minimum read-only permissions required:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: k8s-pulse-readonly
rules:
- apiGroups: [""]
  resources: ["nodes", "pods", "namespaces", "events"]
  verbs: ["get", "list", "watch"]
- apiGroups: ["metrics.k8s.io"]
  resources: ["pods", "nodes"]
  verbs: ["get", "list"]
```

---

## 📄 License
MIT License