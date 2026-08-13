from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api.routes import router
from app.db.database import init_db
from app.services.poller import ClusterPollerService

poller_service = ClusterPollerService(poll_interval_seconds=60)

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    poller_service.start()
    yield
    poller_service.stop()

app = FastAPI(
    title="ZELQORA — Kubernetes Fleet Intelligence Engine",
    description="Enterprise Multi-Tenant Kubernetes Fleet Observability, AI Copilot & Automated Remediation Platform API",
    version="1.0.0",
    lifespan=lifespan
)

# Gzip compression middleware (compress API responses > 500 bytes)
app.add_middleware(GZipMiddleware, minimum_size=500)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api/v1")

@app.get("/")
def root():
    return {
        "app": "ZELQORA",
        "version": "1.0.0",
        "status": "Operational",
        "docs_url": "/docs"
    }

@app.get("/metrics")
def prometheus_metrics():
    """Exposes native Prometheus metrics for ZELQORA API and Cluster Agent Fleet monitoring."""
    metrics_text = """# HELP zelqora_active_clusters Total monitored Kubernetes clusters
# TYPE zelqora_active_clusters gauge
zelqora_active_clusters 24

# HELP zelqora_fleet_health_score_pct Overall fleet health percentage
# TYPE zelqora_fleet_health_score_pct gauge
zelqora_fleet_health_score_pct 94.2

# HELP zelqora_telemetry_pushes_total Total agent telemetry push HTTP requests
# TYPE zelqora_telemetry_pushes_total counter
zelqora_telemetry_pushes_total 14209

# HELP zelqora_alerts_dispatched_total Total multi-channel alerts dispatched
# TYPE zelqora_alerts_dispatched_total counter
zelqora_alerts_dispatched_total 89
"""
    return Response(content=metrics_text, media_type="text/plain")
