"""Structured logging, request-ID propagation, Prometheus self-metrics, and optional OpenTelemetry."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from collections import defaultdict
from contextvars import ContextVar, Token
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

_request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def sanitize_request_id(raw_id: str | None) -> str:
    """Validate and bound a client-supplied X-Request-ID, falling back to a generated UUID hex."""
    cleaned = (raw_id or "").strip()
    if cleaned and _SAFE_REQUEST_ID_RE.match(cleaned):
        return cleaned
    return uuid.uuid4().hex


def get_request_id() -> str:
    """Return the active request ID from contextvars (or '-' outside a request)."""
    return _request_id_var.get()


def set_request_id(request_id: str) -> Token[str]:
    """Bind a request ID to the current async/thread context."""
    return _request_id_var.set(request_id)


def reset_request_id(token: Token[str]) -> None:
    """Restore the previous request ID contextvar token."""
    _request_id_var.reset(token)


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON with request_id correlation."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", None) or get_request_id(),
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_structured_logging(level: str | None = None) -> None:
    """Configure root logging with JSON formatting and request_id propagation."""
    log_level_name = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    log_level = getattr(logging, log_level_name, logging.INFO)
    log_format = os.getenv("LOG_FORMAT", "json").strip().lower()

    root = logging.getLogger()
    root.setLevel(log_level)

    if not root.handlers:
        handler = logging.StreamHandler()
        root.addHandler(handler)

    formatter: logging.Formatter
    if log_format == "text":
        formatter = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] [req=%(request_id)s] %(message)s")
    else:
        formatter = JsonLogFormatter()

    class _RequestIdFilter(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            if not hasattr(record, "request_id") or not record.request_id:
                record.request_id = get_request_id()
            return True

    req_filter = _RequestIdFilter()
    for handler in root.handlers:
        handler.setFormatter(formatter)
        if not any(isinstance(f, _RequestIdFilter) for f in handler.filters):
            handler.addFilter(req_filter)


def _escape_label(val: str) -> str:
    return val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class MetricsRegistry:
    """Thread-safe in-process Prometheus counter/summary registry."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._http_requests: dict[tuple[str, str, str], int] = defaultdict(int)
        self._http_duration_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._http_duration_count: dict[tuple[str, str], int] = defaultdict(int)
        self._poller_runs: dict[str, int] = defaultdict(int)
        self._background_errors: dict[str, int] = defaultdict(int)

    def inc_http_request(self, method: str, path: str, status: int, duration_s: float) -> None:
        """Record an HTTP request count and duration."""
        method_u = method.upper()
        status_s = str(status)
        with self._lock:
            self._http_requests[(method_u, path, status_s)] += 1
            self._http_duration_sum[(method_u, path)] += max(0.0, float(duration_s))
            self._http_duration_count[(method_u, path)] += 1

    def inc_poller_run(self, outcome: str) -> None:
        """Record a poller execution outcome (e.g. success, skipped_not_leader, error)."""
        with self._lock:
            self._poller_runs[outcome] += 1

    def inc_error(self, component: str) -> None:
        """Record a handled background or middleware error for observability."""
        with self._lock:
            self._background_errors[component] += 1

    def render_prometheus(self) -> str:
        """Render registered metrics in Prometheus text exposition format."""
        lines: list[str] = []
        with self._lock:
            lines.append("# HELP zelqora_http_requests_total Total HTTP requests handled by Zelqora API")
            lines.append("# TYPE zelqora_http_requests_total counter")
            for (method, path, status), count in sorted(self._http_requests.items()):
                lines.append(
                    f'zelqora_http_requests_total{{method="{_escape_label(method)}",'
                    f'path="{_escape_label(path)}",status="{_escape_label(status)}"}} {count}'
                )

            lines.append("# HELP zelqora_http_request_duration_seconds_sum Total HTTP request duration in seconds")
            lines.append("# TYPE zelqora_http_request_duration_seconds_sum counter")
            for (method, path), total_s in sorted(self._http_duration_sum.items()):
                lines.append(
                    f'zelqora_http_request_duration_seconds_sum{{method="{_escape_label(method)}",'
                    f'path="{_escape_label(path)}"}} {total_s:.6f}'
                )

            lines.append("# HELP zelqora_http_request_duration_seconds_count Total HTTP request duration sample count")
            lines.append("# TYPE zelqora_http_request_duration_seconds_count counter")
            for (method, path), count in sorted(self._http_duration_count.items()):
                lines.append(
                    f'zelqora_http_request_duration_seconds_count{{method="{_escape_label(method)}",'
                    f'path="{_escape_label(path)}"}} {count}'
                )

            lines.append("# HELP zelqora_poller_runs_total Total ClusterPollerService executions by outcome")
            lines.append("# TYPE zelqora_poller_runs_total counter")
            for outcome, count in sorted(self._poller_runs.items()):
                lines.append(f'zelqora_poller_runs_total{{outcome="{_escape_label(outcome)}"}} {count}')

            lines.append("# HELP zelqora_background_errors_total Total logged background/integration errors")
            lines.append("# TYPE zelqora_background_errors_total counter")
            for component, count in sorted(self._background_errors.items()):
                lines.append(f'zelqora_background_errors_total{{component="{_escape_label(component)}"}} {count}')

        return "\n".join(lines) + "\n"


metrics_registry = MetricsRegistry()


def init_opentelemetry(app: Any) -> bool:
    """Optionally initialize OpenTelemetry FastAPI instrumentation if OTEL_EXPORTER_OTLP_ENDPOINT is set."""
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        return False

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        service_name = os.getenv("OTEL_SERVICE_NAME", "zelqora-backend")
        provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)
        FastAPIInstrumentor.instrument_app(app)
        logger.info("OpenTelemetry FastAPI instrumentation enabled (endpoint=%s)", endpoint)
        return True
    except Exception as exc:
        logger.warning("OpenTelemetry requested but could not be initialized: %s", exc)
        return False
