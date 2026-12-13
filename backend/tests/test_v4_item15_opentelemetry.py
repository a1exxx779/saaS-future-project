"""Issue #75, item 15: OpenTelemetry tracing of the API's requests and database queries, on when an OTLP endpoint
is configured."""

import json
import logging
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import create_engine, text

from app.core import observability
from app.core.observability import (
    JsonLogFormatter,
    init_opentelemetry,
    shutdown_opentelemetry,
    tracing_requested,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _no_otel_env(monkeypatch):
    for name in ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "OTEL_SDK_DISABLED",
                 "OTEL_SERVICE_NAME"):
        monkeypatch.delenv(name, raising=False)
    yield
    shutdown_opentelemetry()


def _app(engine=None):
    app = FastAPI()

    @app.get("/api/v1/clusters/{cluster_id}")
    def cluster(cluster_id: str):
        record = logging.LogRecord("t", logging.INFO, __file__, 1, "inside a request", None, None)
        log_line = json.loads(JsonLogFormatter().format(record))
        if engine is not None:
            with engine.connect() as conn:
                conn.execute(text("SELECT :value"), {"value": "secret-value"})
        return log_line

    @app.get("/api/v1/stream/events")
    def stream():
        return {}

    @app.get("/healthz")
    def healthz():
        return {}

    return app


def _traced(engine=None):
    exporter = InMemorySpanExporter()
    app = _app(engine)
    assert init_opentelemetry(app, engine=engine, span_processor=SimpleSpanProcessor(exporter)) is True
    return TestClient(app), exporter


@pytest.mark.parametrize(
    "env, expected",
    [
        ({}, False),
        ({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318"}, True),
        ({"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://collector:4318/v1/traces"}, True),
        ({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318", "OTEL_SDK_DISABLED": "true"}, False),
        ({"OTEL_EXPORTER_OTLP_ENDPOINT": "   "}, False),
    ],
)
def test_tracing_is_on_only_with_an_endpoint(monkeypatch, env, expected):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert tracing_requested() is expected


def test_without_an_endpoint_nothing_is_instrumented():
    app = _app()
    assert init_opentelemetry(app) is False
    assert not getattr(app, "_is_instrumented_by_opentelemetry", False)


def test_the_exporter_adds_the_traces_path_to_the_base_endpoint(monkeypatch):
    # Given an endpoint argument the exporter posts to it as is; read from the variable it adds /v1/traces.
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    from opentelemetry.exporter.otlp.proto.http import trace_exporter

    built = []
    real = trace_exporter.OTLPSpanExporter

    def recording(*args, **kwargs):
        built.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(trace_exporter, "OTLPSpanExporter", recording)
    assert init_opentelemetry(_app()) is True
    assert built == [((), {})]
    assert real()._endpoint == "http://collector:4318/v1/traces"


def test_a_request_is_one_span_named_after_its_route_without_the_query_string():
    client, exporter = _traced()
    assert client.get("/api/v1/clusters/c-1?token=zq_stream_secret&code=oidc-code").status_code == 200
    spans = exporter.get_finished_spans()
    assert [s.name for s in spans] == ["GET /api/v1/clusters/{cluster_id}"]
    attributes = json.dumps(dict(spans[0].attributes))
    assert "zq_stream_secret" not in attributes and "oidc-code" not in attributes
    assert dict(spans[0].attributes).get("http.target") == "/api/v1/clusters/c-1"


def test_probes_metrics_and_the_event_stream_are_not_traced():
    client, exporter = _traced()
    client.get("/healthz")
    client.get("/api/v1/stream/events?token=zq_stream_secret")
    assert exporter.get_finished_spans() == ()


def test_log_lines_in_a_request_carry_its_trace_id():
    client, exporter = _traced()
    log_line = client.get("/api/v1/clusters/c-1").json()
    (span,) = exporter.get_finished_spans()
    assert log_line["trace_id"] == format(span.context.trace_id, "032x")
    assert log_line["span_id"] and log_line["message"] == "inside a request"
    # Outside a span the line has no trace fields.
    outside = json.loads(JsonLogFormatter().format(logging.LogRecord("t", logging.INFO, __file__, 1, "x", None, None)))
    assert "trace_id" not in outside


def test_database_queries_are_child_spans_without_their_values():
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    engine = create_engine("sqlite://")
    try:
        client, exporter = _traced(engine)
        client.get("/api/v1/clusters/c-1")
        spans = exporter.get_finished_spans()
        request = next(s for s in spans if s.name.startswith("GET "))
        queries = [s for s in spans if s.attributes.get("db.statement")]
        assert queries and all(q.parent.span_id == request.context.span_id for q in queries)
        assert "secret-value" not in json.dumps([dict(q.attributes) for q in queries])
    finally:
        SQLAlchemyInstrumentor().uninstrument()


def test_requests_stay_traced_when_the_database_instrumentation_cannot_load(monkeypatch, caplog):
    import builtins

    real_import = builtins.__import__

    def no_sqlalchemy_instrumentation(name, *args, **kwargs):
        if name == "opentelemetry.instrumentation.sqlalchemy":
            raise ImportError("greenlet is missing")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_sqlalchemy_instrumentation)
    with caplog.at_level(logging.WARNING, logger="app.core.observability"):
        client, exporter = _traced(create_engine("sqlite://"))
    client.get("/api/v1/clusters/c-1")
    assert [s.name for s in exporter.get_finished_spans()] == ["GET /api/v1/clusters/{cluster_id}"]
    assert "database queries are not traced: greenlet is missing" in caplog.text


def test_the_database_instrumentation_can_load():
    # Its import needs greenlet, which SQLAlchemy 2.1 doesn't install: requirements.in lists it.
    import greenlet  # noqa: F401
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor  # noqa: F401


def test_the_service_name_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("OTEL_SERVICE_NAME", "zelqora-api-eu")
    exporter = InMemorySpanExporter()
    app = _app()
    init_opentelemetry(app, span_processor=SimpleSpanProcessor(exporter))
    TestClient(app).get("/api/v1/clusters/c-1")
    (span,) = exporter.get_finished_spans()
    assert span.resource.attributes["service.name"] == "zelqora-api-eu"


def test_shutdown_sends_what_is_queued():
    class Recording(SimpleSpanProcessor):
        shut = False

        def shutdown(self):
            Recording.shut = True
            super().shutdown()

    init_opentelemetry(_app(), span_processor=Recording(InMemorySpanExporter()))
    shutdown_opentelemetry()
    assert Recording.shut and observability._tracer_provider is None


def test_the_api_traces_its_database_and_flushes_on_shutdown():
    main = (ROOT / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    assert "init_opentelemetry(app, engine=engine)" in main
    assert "shutdown_opentelemetry()" in main
