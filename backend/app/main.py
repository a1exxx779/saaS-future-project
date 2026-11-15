import hashlib
import logging
import os
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.routes import router
from app.api.telemetry_routes import broadcaster
from app.core.observability import (
    configure_structured_logging,
    init_opentelemetry,
    metrics_registry,
    reset_request_id,
    set_request_id,
)
from app.db.database import get_db, init_db
from app.db.models import ClusterDB, IncidentDB
from app.services.analysis_worker import analysis_worker
from app.services.poller import ClusterPollerService

configure_structured_logging()
logger = logging.getLogger("zelqora.api")

poller_service = ClusterPollerService(poll_interval_seconds=60)
_STARTUP_TIME = time.time()


class ObservabilityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = (request.headers.get("X-Request-ID") or "").strip() or uuid.uuid4().hex
        token = set_request_id(request_id)
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            duration = time.perf_counter() - start
            route = request.scope.get("route")
            route_path = getattr(route, "path", None) or request.url.path
            metrics_registry.inc_http_request(request.method, route_path, status_code, duration)
            if route_path != "/healthz":
                logger.info(
                    "http_request method=%s path=%s status=%s duration_ms=%.2f",
                    request.method,
                    route_path,
                    status_code,
                    duration * 1000.0,
                )
            reset_request_id(token)


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self.requests = defaultdict(list)
        self._redis = None

    async def _is_redis_rate_limited(
        self, client_ip: str, bucket: str, limit: int, window: int = 60
    ) -> bool | None:
        """Checks distributed Redis fixed-window rate limits, returning None if Redis is unavailable."""
        from app.config import settings

        if not settings.REDIS_URL:
            return None
        try:
            import redis.asyncio as aioredis

            if self._redis is None:
                self._redis = aioredis.from_url(
                    settings.REDIS_URL,
                    socket_connect_timeout=0.5,
                    socket_timeout=0.5,
                )
            key = f"zelqora:ratelimit:{bucket}:{client_ip}:{int(time.time() // window)}"
            count = await self._redis.incr(key)
            if count == 1:
                await self._redis.expire(key, window + 2)
            return int(count) > limit
        except Exception as exc:
            logger.warning("Redis rate limiter unavailable (%s); falling back to in-memory bucket", exc)
            metrics_registry.inc_error("rate_limit_redis")
            self._redis = None
            return None

    @staticmethod
    def _resolve_client_ip(request: Request) -> str:
        from app.services.audit import get_client_ip

        return get_client_ip(request) or "127.0.0.1"

    async def dispatch(self, request: Request, call_next):
        client_ip = self._resolve_client_ip(request)

        path = request.url.path
        now = time.time()

        is_testing = (
            os.getenv("TESTING", "").lower() in ("1", "true")
            or "PYTEST_CURRENT_TEST" in os.environ
        )

        if is_testing:
            limit = 5000
        elif "/auth/login" in path or "/auth/register" in path:
            limit = 30
        elif "/telemetry/push" in path:
            limit = 120
        else:
            limit = 600

        bucket = (
            "auth"
            if ("/auth/login" in path or "/auth/register" in path)
            else ("push" if "/telemetry/push" in path else "api")
        )
        window = 60.0
        redis_limited = await self._is_redis_rate_limited(client_ip, bucket, limit, int(window))
        if redis_limited is True:
            return Response(
                content='{"detail": "Rate limit exceeded. Please retry later."}',
                status_code=429,
                media_type="application/json",
            )
        if redis_limited is False:
            return await call_next(request)

        req_times = [t for t in self.requests[client_ip] if now - t < window]
        if len(req_times) >= limit:
            return Response(
                content='{"detail": "Rate limit exceeded. Please retry later."}',
                status_code=429,
                media_type="application/json",
            )

        req_times.append(now)
        self.requests[client_ip] = req_times
        if len(self.requests) > 1000:
            self.requests = defaultdict(
                list,
                {
                    k: [t for t in v if now - t < window]
                    for k, v in self.requests.items()
                    if any(now - t < window for t in v)
                },
            )
        return await call_next(request)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    poller_service.start()
    await broadcaster.start()
    await analysis_worker.start()
    yield
    await analysis_worker.stop()
    poller_service.stop()
    await broadcaster.close()


tags_metadata = [
    {
        "name": "terminal",
        "description": "Dual-engine SRE terminal: Mode 1 snapshot-backed REST CLI and Mode 2 WebSocket terminal stream.",
    },
    {
        "name": "clusters",
        "description": "Multi-cluster discovery, telemetry inspection, and 1-click autonomous rolling remediation.",
    },
    {
        "name": "telemetry",
        "description": "Zero-inbound outbound push agent ingestion, Redis pub/sub broadcasting, and SSE event streaming.",
    },
    {
        "name": "operations",
        "description": "GitOps Drift Sentinel, CIS Benchmark Security Audits, and FinOps Cloud Cost Optimization.",
    },
    {
        "name": "reports",
        "description": "Executive SLA availability compliance and FinOps ROI impact reporting.",
    },
    {
        "name": "auth",
        "description": "Enterprise JWT authentication, RBAC access control, and dynamic agent token rotation.",
    },
    {
        "name": "system",
        "description": "Kubernetes cloud probes (/healthz, /readyz) and native Prometheus telemetry gauges.",
    },
]

app = FastAPI(
    title="ZELQORA — Kubernetes Fleet Intelligence Engine",
    description=(
        "Enterprise Multi-Tenant Kubernetes Fleet Observability, Autonomous AI SRE Copilot & "
        "Automated Zero-Downtime Remediation Platform API."
    ),
    version="1.0.0",
    openapi_tags=tags_metadata,
    lifespan=lifespan,
)

# Gzip compression middleware (compress API responses > 500 bytes)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(ObservabilityMiddleware)
init_opentelemetry(app)

cors_origins_env = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173")
allow_origins = [o.strip() for o in cors_origins_env.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api/v1")


@app.get("/", tags=["system"])
def root():
    """Root platform status and documentation pointer."""
    return {
        "app": "ZELQORA",
        "version": "1.0.0",
        "status": "Operational",
        "uptime_seconds": round(time.time() - _STARTUP_TIME, 1),
        "docs_url": "/docs",
        "openapi_url": "/openapi.json",
    }


@app.get("/healthz", tags=["system"])
def liveness_probe():
    """Kubernetes Liveness Probe: Verifies event-loop responsiveness."""
    return {
        "status": "pass",
        "uptime_seconds": round(time.time() - _STARTUP_TIME, 1),
        "service": "zelqora-backend",
        "timestamp": time.time(),
    }


@app.get("/readyz", tags=["system"])
def readiness_probe(db: Session = Depends(get_db)):
    """Kubernetes Readiness Probe: Verifies live database connection and poller readiness."""
    try:
        db.execute(text("SELECT 1"))
        db_status = "healthy"
    except Exception as ex:
        logging.getLogger("zelqora").warning("Readiness DB check failed: %s", ex)
        db_status = "unhealthy"

    is_ready = db_status == "healthy"
    status_code = 200 if is_ready else 503

    return JSONResponse(
        status_code=status_code,
        content={
            "status": "pass" if is_ready else "fail",
            "database": db_status,
            "poller": "running" if poller_service.is_running else "stopped",
            "uptime_seconds": round(time.time() - _STARTUP_TIME, 1),
        },
    )


@app.get("/metrics", tags=["system"])
def prometheus_metrics(
    request: Request,
    org_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Exposes native Prometheus metrics with optional METRICS_BEARER_TOKEN guard and org scoping."""
    expected_token = os.getenv("METRICS_BEARER_TOKEN", "").strip()
    if expected_token:
        auth_header = (request.headers.get("Authorization") or "").strip()
        if auth_header != f"Bearer {expected_token}":
            raise HTTPException(status_code=401, detail="Invalid or missing metrics bearer token.")

    cluster_q = db.query(ClusterDB)
    incident_q = db.query(IncidentDB).filter(IncidentDB.status == "ACTIVE")
    if org_id:
        cluster_q = cluster_q.filter(ClusterDB.org_id == org_id)
        incident_q = incident_q.filter(IncidentDB.org_id == org_id)

    clusters = cluster_q.all()
    total_clusters = len(clusters)
    active_incidents = incident_q.count()
    if total_clusters == 0:
        health_score = 100.0
    else:
        healthy_clusters = sum(
            1
            for c in clusters
            if c.overall_status == "Healthy" and (c.problematic_pods_count or 0) == 0
        )
        base_ratio = (healthy_clusters / total_clusters) * 100.0
        incident_penalty = min(40.0, active_incidents * 2.5)
        health_score = round(max(0.0, min(100.0, base_ratio - incident_penalty if active_incidents > 0 else base_ratio)), 1)
    metrics_text = f"""# HELP zelqora_active_clusters Total monitored Kubernetes clusters
# TYPE zelqora_active_clusters gauge
zelqora_active_clusters {total_clusters}

# HELP zelqora_fleet_health_score_pct Overall fleet health percentage
# TYPE zelqora_fleet_health_score_pct gauge
zelqora_fleet_health_score_pct {health_score}

# HELP zelqora_active_incidents Active critical cluster incidents
# TYPE zelqora_active_incidents gauge
zelqora_active_incidents {active_incidents}
"""
    metrics_text += metrics_registry.render_prometheus()
    return Response(content=metrics_text, media_type="text/plain")


def _resolve_agent_script_content() -> tuple[str, str]:
    """Resolves the canonical outbound agent script and its SHA-256 hex digest."""
    candidate_paths = [
        Path(__file__).resolve().parent / "agent" / "push_agent.py",
        Path(__file__).resolve().parent.parent.parent / "agent" / "main.py",
        Path(__file__).resolve().parent.parent.parent / "agent.py",
        Path("agent.py"),
    ]
    for p in candidate_paths:
        if p.exists():
            content = p.read_text(encoding="utf-8")
            sha256_hex = hashlib.sha256(content.encode("utf-8")).hexdigest()
            return content, sha256_hex
    raise HTTPException(status_code=404, detail="agent.py not found on server")


@app.get("/agent.py", tags=["agent"])
@app.get("/api/v1/agent.py", tags=["agent"])
def download_agent_script():
    """Serves the zero-dependency Python push agent directly from the ZELQORA server."""
    content, sha256_hex = _resolve_agent_script_content()
    return Response(
        content=content,
        media_type="text/x-python",
        headers={"X-Agent-SHA256": sha256_hex},
    )


@app.get("/api/v1/agent/checksum", tags=["agent"])
def get_agent_checksum():
    """Returns the SHA-256 checksum of the served outbound agent script."""
    _, sha256_hex = _resolve_agent_script_content()
    return {"sha256": sha256_hex, "algorithm": "SHA-256"}
