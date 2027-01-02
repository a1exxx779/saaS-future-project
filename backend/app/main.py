import hashlib
import hmac
import json
import logging
import math
import os
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.public_routes import PREFIX as PUBLIC_API_PREFIX
from app.api.public_routes import router as public_router
from app.api.routes import router
from app.core.action_signing import check_action_signing_config, signing_public_key
from app.core.body_limit import BodySizeLimitMiddleware
from app.core.observability import (
    configure_structured_logging,
    init_opentelemetry,
    metrics_registry,
    reset_request_id,
    sanitize_request_id,
    set_request_id,
    shutdown_opentelemetry,
)
from app.core.process_role import ProcessRoleError, check_role_config, process_role
from app.core.redis_breaker import redis_failed, redis_usable
from app.core.secret_policy import is_dev_environment
from app.core.security import decode_access_token, is_token_revoked
from app.core.website import serve_website, website_dir
from app.db.database import engine, get_db
from app.db.models import ClusterDB, IncidentDB, UserDB
from app.services.poller import poller_service
from app.services.sessions import is_current_session

configure_structured_logging()
logger = logging.getLogger("zelqora.api")

_STARTUP_TIME = time.time()


def _resolve_app_version() -> str:
    env_ver = os.getenv("APP_VERSION", "").strip()
    if env_ver:
        return env_ver
    manifest_candidates = [
        Path(__file__).resolve().parents[2] / ".github" / "release-please-manifest.json",
        Path(".github") / "release-please-manifest.json",
    ]
    for candidate in manifest_candidates:
        if candidate.exists():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
                ver = str(data.get(".", "")).strip()
                if ver:
                    return ver
            except Exception as exc:
                logger.debug("Unable to read release-please manifest version: %s", exc)
    return "1.13.0"


APP_VERSION = _resolve_app_version()


class ObservabilityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = sanitize_request_id(request.headers.get("X-Request-ID"))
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
            route_path = getattr(route, "path", None) or "__unmatched__"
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


# Requests per minute, per bucket. There is deliberately no environment switch that raises these: the test suite
# overrides this mapping from a conftest fixture instead.
#   auth         sign-in, registration, token refresh and SSO, per client IP
#   api          every other API request, per client IP
#   push         agent telemetry pushes, per agent token (an agent pushes every 15 s: 4 a minute)
#   push_ip      agent telemetry pushes from one IP, whatever the token: many agents can share a NAT address
#   push_denied  pushes from one IP refused for a missing or invalid token; past this, that IP's pushes get 429
#   scim         an identity provider's SCIM requests, per SCIM token
#   public       an organization's own scripts on the public API, per API key
#   public_ip    requests to the public API from one IP, whatever the key
#   scim_ip      SCIM requests from one IP, whatever the token: one provider serves many organizations from one address
DEFAULT_RATE_LIMITS = {
    "auth": 30, "api": 600, "push": 120, "push_ip": 6000, "push_denied": 30, "scim": 1500, "scim_ip": 6000,
    "public": 120, "public_ip": 600,
}
RATE_LIMITS = dict(DEFAULT_RATE_LIMITS)
RATE_LIMIT_WINDOW_SECONDS = 60


def _agent_token_key(request: Request) -> Optional[str]:
    """A rate-limit key for the agent token a push carries (a hash: the token itself is never stored), or None."""
    token = (request.headers.get("x-zelqora-agent-token") or request.headers.get("x-cluster-token") or "").strip()
    return "agent-" + hashlib.sha256(token.encode()).hexdigest()[:32] if token else None


def _too_many_requests() -> Response:
    return Response(
        content='{"detail": "Rate limit exceeded. Please retry later."}',
        status_code=429,
        media_type="application/json",
    )


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Fixed one-minute windows in Redis when REDIS_URL is set (shared by every API process), else in memory."""

    def __init__(self, app):
        super().__init__(app)
        self.requests = defaultdict(list)
        self._redis = None
        self._last_prune = 0.0

    def _redis_key(self, key: str, bucket: str, window: int) -> str:
        return f"zelqora:ratelimit:{bucket}:{key}:{int(time.time() // window)}"

    def _redis_client(self):
        from app.config import settings

        if not settings.REDIS_URL or not redis_usable():
            return None
        if self._redis is None:
            import redis.asyncio as aioredis

            self._redis = aioredis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5, socket_timeout=0.5)
        return self._redis

    def _redis_failed(self, exc: Exception) -> None:
        logger.warning("Redis rate limiter unavailable (%s); falling back to in-memory bucket", exc)
        metrics_registry.inc_error("rate_limit_redis")
        redis_failed("rate limiter", exc)
        self._redis = None

    async def _is_redis_rate_limited(self, key: str, bucket: str, limit: int, window: int = 60) -> bool | None:
        """Counts this request in Redis and says whether it is over the limit; None if Redis is unavailable."""
        try:
            client = self._redis_client()
            if client is None:
                return None
            redis_key = self._redis_key(key, bucket, window)
            count = await client.incr(redis_key)
            if count == 1:
                await client.expire(redis_key, window + 2)
            return int(count) > limit
        except Exception as exc:
            self._redis_failed(exc)
            return None

    async def _redis_count(self, key: str, bucket: str, window: int) -> int | None:
        """This window's count in Redis without adding to it; None if Redis is unavailable."""
        try:
            client = self._redis_client()
            if client is None:
                return None
            return int(await client.get(self._redis_key(key, bucket, window)) or 0)
        except Exception as exc:
            self._redis_failed(exc)
            return None

    def _recent(self, key: str, bucket: str, now: float) -> list[float]:
        times = [t for t in self.requests.get((key, bucket), ()) if now - t < RATE_LIMIT_WINDOW_SECONDS]
        # With one key per agent token there can be thousands of keys: prune now and then, not on every request.
        if len(self.requests) > 1000 and now - self._last_prune > 10:
            self._last_prune = now
            self.requests = defaultdict(
                list,
                {k: kept for k, v in self.requests.items() if (kept := [t for t in v if now - t < RATE_LIMIT_WINDOW_SECONDS])},
            )
        return times

    async def _hit(self, key: str, bucket: str) -> bool:
        """Counts a request against `bucket` for `key`. True when it is over the limit (and must be refused)."""
        limit = RATE_LIMITS[bucket]
        over = await self._is_redis_rate_limited(key, bucket, limit, RATE_LIMIT_WINDOW_SECONDS)
        if over is not None:
            return over
        now = time.time()
        times = self._recent(key, bucket, now)
        if len(times) >= limit:
            self.requests[(key, bucket)] = times
            return True
        times.append(now)
        self.requests[(key, bucket)] = times
        return False

    async def _is_over(self, key: str, bucket: str) -> bool:
        """True when `key` has already reached the limit of `bucket`, without counting this request."""
        count = await self._redis_count(key, bucket, RATE_LIMIT_WINDOW_SECONDS)
        if count is None:
            count = len(self._recent(key, bucket, time.time()))
        return count >= RATE_LIMITS[bucket]

    async def _count(self, key: str, bucket: str) -> None:
        """Adds one to `bucket` for `key`."""
        if await self._is_redis_rate_limited(key, bucket, RATE_LIMITS[bucket], RATE_LIMIT_WINDOW_SECONDS) is None:
            now = time.time()
            self.requests[(key, bucket)] = [*self._recent(key, bucket, now), now]

    @staticmethod
    def _resolve_client_ip(request: Request) -> str:
        from app.services.audit import get_client_ip

        return get_client_ip(request) or "127.0.0.1"

    async def dispatch(self, request: Request, call_next):
        client_ip = self._resolve_client_ip(request)
        path = request.url.path

        if "/telemetry/push" in path:
            return await self._dispatch_push(request, call_next, client_ip)
        if path.startswith("/api/v1/scim/"):
            token = (request.headers.get("authorization") or "").strip()
            scim_key = "scim-" + hashlib.sha256(token.encode()).hexdigest()[:32]
            if await self._hit(client_ip, "scim_ip") or await self._hit(scim_key, "scim"):
                return _too_many_requests()
            return await call_next(request)

        if path.startswith(f"{PUBLIC_API_PREFIX}/"):
            token = (request.headers.get("authorization") or "").strip()
            public_key = "key-" + hashlib.sha256(token.encode()).hexdigest()[:32]
            if await self._hit(client_ip, "public_ip") or await self._hit(public_key, "public"):
                refused = _too_many_requests()
                refused.headers["Retry-After"] = str(RATE_LIMIT_WINDOW_SECONDS)
                return refused
            return await call_next(request)

        # /auth/saml/providers only says whether SAML is on, and the sign-in dialog asks while the organization is typed:
        # it doesn't use up the sign-in limit, which everyone behind one office address shares.
        is_auth_route = path != "/api/v1/auth/saml/providers" and any(
            seg in path
            for seg in ("/auth/login", "/auth/register", "/auth/password/", "/auth/refresh", "/auth/oidc/", "/auth/saml/")
        )
        if await self._hit(client_ip, "auth" if is_auth_route else "api"):
            return _too_many_requests()
        return await call_next(request)

    async def _dispatch_push(self, request: Request, call_next, client_ip: str):
        """Agent pushes are limited per agent token, so agents behind one NAT address don't share a limit. An address
        that keeps sending pushes without a valid token is cut off, and one address has a high overall ceiling."""
        if await self._is_over(client_ip, "push_denied"):
            return _too_many_requests()
        if await self._hit(client_ip, "push_ip"):
            return _too_many_requests()
        agent_key = _agent_token_key(request)
        if agent_key is not None and await self._hit(agent_key, "push"):
            return _too_many_requests()
        response = await call_next(request)
        if response.status_code in (401, 403):
            await self._count(client_ip, "push_denied")
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.runtime import prepare_database, start_services, stop_services

    role = process_role()
    check_role_config(role)
    check_action_signing_config()
    if role == "worker":
        raise ProcessRoleError("ZELQORA_ROLE=worker runs with `python -m app.worker`, not as the API server")
    prepare_database()
    await start_services(role)
    yield
    await stop_services(role)
    shutdown_opentelemetry()


tags_metadata = [
    {
        "name": "clusters",
        "description": "Clusters, what they last reported, and fixes for their failing pods.",
    },
    {
        "name": "telemetry",
        "description": "What the agents report, and the live event stream.",
    },
    {
        "name": "operations",
        "description": "Drift from Git, pod security checks (Pod Security Standards) and idle costs.",
    },
    {
        "name": "reports",
        "description": "Incidents, fixes and idle costs, from measured data.",
    },
    {
        "name": "auth",
        "description": "Sign-in, roles and agent tokens.",
    },
    {
        "name": "public",
        "description": "What an organization's own scripts read with an API key (docs/PUBLIC_API.md).",
    },
    {
        "name": "system",
        "description": "Health probes (/healthz, /readyz) and Prometheus metrics.",
    },
]

def _api_docs_enabled() -> bool:
    """Interactive docs and the OpenAPI schema are dev-only unless API_DOCS_ENABLED=true is set explicitly."""
    explicit = os.getenv("API_DOCS_ENABLED", "").strip().lower()
    if explicit in {"1", "true", "yes", "on"}:
        return True
    if explicit in {"0", "false", "no", "off"}:
        return False
    return is_dev_environment()


API_DOCS_ENABLED = _api_docs_enabled()

app = FastAPI(
    title="ZELQORA API",
    description=(
        "Watches Kubernetes clusters, diagnoses failing pods, and applies the fixes an organization's policy allows."
    ),
    version=APP_VERSION,
    openapi_tags=tags_metadata,
    lifespan=lifespan,
    docs_url="/docs" if API_DOCS_ENABLED else None,
    redoc_url="/redoc" if API_DOCS_ENABLED else None,
    openapi_url="/openapi.json" if API_DOCS_ENABLED else None,
)


def _json_safe(value):
    """`value` with every non-finite float written as text (JSON has no NaN or Infinity) and every lone surrogate
    ("\\ud800", which UTF-8 can't encode) as "?"."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, dict):
        return {_json_safe(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's own 422 answer. The errors echo the input, and a body with NaN, Infinity or a number too large for a
    float (1e9999) parses to a float JSON can't write, which made the default handler fail with a 500. So did half of
    a surrogate pair in a text or a field name."""
    return JSONResponse(status_code=422, content={"detail": _json_safe(jsonable_encoder(exc.errors()))})

# Gzip compression middleware (compress API responses > 500 bytes)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(ObservabilityMiddleware)
init_opentelemetry(app, engine=engine)
# Outside every app middleware (inside CORS, so 413s still carry CORS headers): caps all request bodies.
app.add_middleware(BodySizeLimitMiddleware)

cors_origins_env = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173")
allow_origins = [o.strip() for o in cors_origins_env.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Paginated lists (GET /clusters) put the total and the next page in these headers.
    expose_headers=["X-Total-Count", "Link"],
)

app.include_router(router, prefix="/api/v1")
# For customers' own scripts, with an API key: kept apart because it is a promise, and the rest can change.
app.include_router(public_router, prefix=PUBLIC_API_PREFIX, tags=["public"])


WEBSITE_DIR = website_dir()


def root():
    """Root platform status and documentation pointer."""
    return {
        "app": "ZELQORA",
        "version": APP_VERSION,
        "status": "Operational",
        "uptime_seconds": round(time.time() - _STARTUP_TIME, 1),
        "docs_url": "/docs" if API_DOCS_ENABLED else None,
        "openapi_url": "/openapi.json" if API_DOCS_ENABLED else None,
    }


if WEBSITE_DIR:
    serve_website(app, WEBSITE_DIR)
else:
    app.get("/", tags=["system"])(root)


@app.get("/healthz", tags=["system"])
def liveness_probe():
    """Kubernetes Liveness Probe: Verifies event-loop responsiveness."""
    return {
        "status": "pass",
        "uptime_seconds": round(time.time() - _STARTUP_TIME, 1),
        "service": "zelqora-backend",
        "timestamp": time.time(),
    }


def _poller_status() -> str:
    """"running" or "stopped" here; "worker" when this API process leaves polling to the worker process."""
    if poller_service.is_running:
        return "running"
    return "worker" if process_role() == "api" else "stopped"


def _database_status(db: Session) -> str:
    try:
        db.execute(text("SELECT 1"))
        return "healthy"
    except Exception as ex:
        logging.getLogger("zelqora").warning("Readiness DB check failed: %s", ex)
        return "unhealthy"


@app.get("/readyz", tags=["system"])
def readiness_probe(db: Session = Depends(get_db)):
    """Kubernetes Readiness Probe: Verifies live database connection and poller readiness."""
    db_status = _database_status(db)
    is_ready = db_status == "healthy"
    status_code = 200 if is_ready else 503

    return JSONResponse(
        status_code=status_code,
        content={
            "status": "pass" if is_ready else "fail",
            "database": db_status,
            "poller": _poller_status(),
            "uptime_seconds": round(time.time() - _STARTUP_TIME, 1),
        },
    )


@app.get("/api/v1/system/status", tags=["system"])
def system_status(db: Session = Depends(get_db)):
    """Public build version and readiness for the dashboard sidebar (same checks as /readyz, reachable via /api)."""
    db_status = _database_status(db)
    return {
        "version": APP_VERSION,
        "ready": db_status == "healthy",
        # Public by design: agents check the signature on each fix with it (chart value actionSigningPublicKey).
        "action_signing_public_key": signing_public_key(),
        # Whether the Setup Manual links to /docs. Served with the website, its security policy blocks that page's scripts.
        "api_docs": API_DOCS_ENABLED and not WEBSITE_DIR,
        "database": db_status,
        "poller": _poller_status(),
    }


@app.get("/metrics", tags=["system"])
def prometheus_metrics(
    request: Request,
    db: Session = Depends(get_db),
):
    """Exposes Prometheus metrics guarded by METRICS_BEARER_TOKEN or an authenticated admin JWT."""
    expected_token = os.getenv("METRICS_BEARER_TOKEN", "").strip()
    env_name = os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).lower()
    auth_header = (request.headers.get("Authorization") or "").strip()
    bearer_token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""

    scoped_org_id: Optional[str] = None
    if expected_token and bearer_token and hmac.compare_digest(bearer_token, expected_token):
        pass
    elif bearer_token:
        payload = decode_access_token(bearer_token)
        if (
            not payload
            or payload.get("token_type") not in (None, "access")
            or "sub" not in payload
            or is_token_revoked(payload.get("jti"), db)
        ):
            raise HTTPException(status_code=401, detail="Invalid or missing metrics bearer token.")
        user = db.query(UserDB).filter(UserDB.id == payload["sub"]).first()
        if not user or not is_current_session(payload, user):
            raise HTTPException(status_code=401, detail="Invalid or missing metrics bearer token.")
        if user.is_active is False:
            raise HTTPException(status_code=403, detail="Account has been suspended.")
        if (getattr(user, "role", None) or "viewer").lower() != "admin":
            raise HTTPException(status_code=403, detail="Admin role required to scrape organization metrics.")
        scoped_org_id = user.org_id
    elif expected_token or not is_dev_environment(env_name):
        raise HTTPException(status_code=401, detail="Invalid or missing metrics bearer token.")

    cluster_q = db.query(ClusterDB)
    incident_q = db.query(IncidentDB).filter(IncidentDB.status == "ACTIVE")
    if scoped_org_id:
        cluster_q = cluster_q.filter(ClusterDB.org_id == scoped_org_id)
        incident_q = incident_q.filter(IncidentDB.org_id == scoped_org_id)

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
    if scoped_org_id is None:
        metrics_text += metrics_registry.render_prometheus()
    return Response(content=metrics_text, media_type="text/plain")


def _resolve_agent_script_content() -> tuple[str, str]:
    """The agent's only source, backend/app/agent/push_agent.py, and its SHA-256 hex digest."""
    source = Path(__file__).resolve().parent / "agent" / "push_agent.py"
    if not source.exists():
        raise HTTPException(status_code=404, detail="agent.py not found on server")
    content = source.read_text(encoding="utf-8")
    return content, hashlib.sha256(content.encode("utf-8")).hexdigest()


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
