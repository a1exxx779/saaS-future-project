"""Structured logging, request-ID propagation, Prometheus self-metrics, and optional OpenTelemetry."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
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
        trace_ids = current_trace_ids()
        if trace_ids:
            payload["trace_id"], payload["span_id"] = trace_ids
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
    # These log every outbound request with its full URL (and headers at DEBUG). A Slack or signed webhook's URL, and an
    # Authorization header, are secrets, so they stay out of the log at any LOG_LEVEL.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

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
        self._last_error: dict[str, float] = {}
        self._last_poll: float | None = None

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
            if outcome != "error":  # another worker being the one that polls is fine too
                self._last_poll = time.monotonic()

    def inc_error(self, component: str) -> None:
        """Record a handled background or middleware error for observability."""
        with self._lock:
            self._background_errors[component] += 1
            self._last_error[component] = time.monotonic()

    def seconds_since_error(self, component: str) -> float | None:
        """How long ago `component` last failed in this process; None when it never did."""
        with self._lock:
            at = self._last_error.get(component)
        return None if at is None else time.monotonic() - at

    def seconds_since_poll(self) -> float | None:
        """How long ago the clusters were last polled without an error; None when they never were."""
        with self._lock:
            at = self._last_poll
        return None if at is None else time.monotonic() - at

    def server_errors(self) -> dict[str, int]:
        """The requests that ended in HTTP 500 so far, by method and route."""
        with self._lock:
            return {f"{method} {path}": n for (method, path, status), n in self._http_requests.items() if status == "500"}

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


# Routes left out of tracing: probes and scrapes (one span every few seconds, no value), and the event stream and
# terminal, which stay open for minutes. Matched as regular expressions against the URL.
TRACING_EXCLUDED_URLS = r"/healthz$,/readyz$,/metrics$,/api/v1/stream/events,/api/v1/terminal/ws"

_tracer_provider: Any = None


def tracing_requested() -> bool:
    """Tracing is on when an OTLP endpoint is configured (the standard variables) and OTEL_SDK_DISABLED isn't true."""
    if os.getenv("OTEL_SDK_DISABLED", "").strip().lower() == "true":
        return False
    return bool(
        os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip() or os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "").strip()
    )


def current_trace_ids() -> tuple[str, str] | None:
    """(trace_id, span_id) of the active span as hex, for log lines; None outside a recorded span."""
    try:
        from opentelemetry import trace
    except ImportError:
        return None
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return None
    return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")


def _keep_path_only(span: Any, scope: dict[str, Any]) -> None:
    """A request span records the path, not the query string: the event stream and the terminal take a token there,
    and sign-in callbacks a code. Runs after the instrumentation sets its attributes, and overwrites them."""
    if span is None or not span.is_recording():
        return
    attributes = getattr(span, "attributes", None) or {}
    path = scope.get("path") or ""
    if "http.target" in attributes:
        span.set_attribute("http.target", path)
    if "http.url" in attributes:
        span.set_attribute("http.url", str(attributes["http.url"]).split("?", 1)[0])
    if "url.query" in attributes:
        span.set_attribute("url.query", "REDACTED")


def init_opentelemetry(app: Any, *, engine: Any = None, span_processor: Any = None) -> bool:
    """Traces the API's requests (and its database queries, given the engine) when tracing_requested().

    Spans go over OTLP/HTTP to the collector the standard variables name (OTEL_EXPORTER_OTLP_ENDPOINT, a base URL
    to which /v1/traces is added, or OTEL_EXPORTER_OTLP_TRACES_ENDPOINT, the full URL; OTEL_EXPORTER_OTLP_HEADERS
    for authentication). OTEL_SERVICE_NAME names the service (zelqora-backend), OTEL_TRACES_SAMPLER and its
    argument choose how many requests are kept (all by default). `span_processor` replaces the exporter (tests).
    """
    global _tracer_provider
    if span_processor is None and not tracing_requested():
        return False

    try:
        from opentelemetry import trace
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider

        if span_processor is None:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            # No endpoint argument: given one, the exporter would post to it as is, without /v1/traces.
            span_processor = BatchSpanProcessor(OTLPSpanExporter())

        service_name = os.getenv("OTEL_SERVICE_NAME", "").strip() or "zelqora-backend"
        provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
        provider.add_span_processor(span_processor)
        if _tracer_provider is None:
            trace.set_tracer_provider(provider)
        _tracer_provider = provider
        FastAPIInstrumentor.instrument_app(
            app,
            tracer_provider=provider,
            excluded_urls=TRACING_EXCLUDED_URLS,
            server_request_hook=_keep_path_only,
            # One span per request, not one per chunk sent or received.
            exclude_spans=["receive", "send"],
        )
    except Exception as exc:
        logger.warning("OpenTelemetry requested but could not be initialized: %s", exc)
        return False

    if engine is not None:
        # Requests stay traced if the database instrumentation can't load.
        try:
            from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

            # Statements are recorded with their placeholders, never the values.
            SQLAlchemyInstrumentor().instrument(engine=engine, tracer_provider=provider, enable_commenter=False)
        except Exception as exc:
            logger.warning("OpenTelemetry: database queries are not traced: %s", exc)
    logger.info("OpenTelemetry tracing enabled for %s", service_name)
    return True


def shutdown_opentelemetry() -> None:
    """Sends the spans still queued before the process exits."""
    global _tracer_provider
    if _tracer_provider is not None:
        try:
            _tracer_provider.shutdown()
        except Exception as exc:
            logger.warning("OpenTelemetry shutdown failed: %s", exc)
        _tracer_provider = None
