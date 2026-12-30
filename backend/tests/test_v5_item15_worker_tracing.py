"""Issue #163, item 15: the background jobs are traced too, and the load benchmark times them."""

import asyncio
import json
import logging
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode
from sqlalchemy import create_engine, text

from app.core import observability
from app.core.observability import (
    JsonLogFormatter,
    background_span,
    init_opentelemetry,
    init_worker_tracing,
    metrics_registry,
    shutdown_opentelemetry,
    step_span,
    trace_carrier,
)
from app.services import analysis_worker as aw
from app.services import poller, server_watch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "scripts"))

import benchmark_load  # noqa: E402
from benchmark_summary import detail_table  # noqa: E402


@pytest.fixture(autouse=True)
def _no_otel_env(monkeypatch):
    for name in ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "OTEL_SDK_DISABLED",
                 "OTEL_SERVICE_NAME", "OTEL_TRACES_SAMPLER", "OTEL_TRACES_SAMPLER_ARG"):
        monkeypatch.delenv(name, raising=False)
    yield
    shutdown_opentelemetry()


@pytest.fixture
def spans():
    exporter = InMemorySpanExporter()
    assert init_worker_tracing(span_processor=SimpleSpanProcessor(exporter)) is True
    return exporter.get_finished_spans


@pytest.fixture
def scratch_engine():
    engine = create_engine("sqlite://")
    yield engine
    SQLAlchemyInstrumentor().uninstrument()
    engine.dispose()


def _run_queued(job, **process):
    """What the worker loop does with a job it took from the queue."""
    with patch.object(aw, "process_analysis_job", new=AsyncMock(**process)) as done:
        asyncio.run(aw._run_queued_job(job))
    return done


# --- on and off -------------------------------------------------------------------------------------------------------

def test_the_worker_is_traced_only_with_an_endpoint(monkeypatch):
    assert init_worker_tracing() is False
    with background_span("job x"):
        with step_span("y"):
            assert trace_carrier() is None
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:9")
    assert init_worker_tracing() is True


def test_the_worker_has_a_name_of_its_own(monkeypatch, spans):
    with background_span("job x"):
        pass
    monkeypatch.setenv("OTEL_SERVICE_NAME", "jobs-eu")
    exporter = InMemorySpanExporter()
    init_worker_tracing(span_processor=SimpleSpanProcessor(exporter))
    with background_span("job x"):
        pass
    names = [found[0].resource.attributes["service.name"] for found in (spans(), exporter.get_finished_spans())]
    assert names == ["zelqora-worker", "jobs-eu"]


def test_the_worker_process_starts_tracing_and_sends_what_is_queued_when_it_stops(monkeypatch, tmp_path):
    from app import runtime, worker

    order = []
    monkeypatch.setenv("ZELQORA_ROLE", "worker")
    monkeypatch.setattr(worker, "resolve_role", lambda: "worker")
    monkeypatch.setattr(worker, "_install_stop_handlers", lambda stop: None)
    monkeypatch.setattr(worker, "heartbeat_file", lambda: tmp_path / "beat")
    monkeypatch.setattr(runtime, "prepare_database", lambda: order.append("database"))
    monkeypatch.setattr(runtime, "start_services", AsyncMock(side_effect=lambda role: order.append("start")))
    monkeypatch.setattr(runtime, "stop_services", AsyncMock(side_effect=lambda role: order.append("stop")))
    monkeypatch.setattr(worker, "init_worker_tracing", lambda engine: order.append(f"trace {engine.name}"))
    monkeypatch.setattr(worker, "shutdown_opentelemetry", lambda: order.append("flush"))

    async def run():
        stop = asyncio.Event()
        stop.set()
        await worker.run_worker(stop)

    asyncio.run(run())
    assert [step.split()[0] for step in order] == ["database", "trace", "start", "stop", "flush"]


# --- a queued analysis ------------------------------------------------------------------------------------------------

def test_an_analysis_continues_the_trace_of_the_push_that_asked_for_it(monkeypatch):
    monkeypatch.setattr(aw.settings, "REDIS_URL", "")
    exporter = InMemorySpanExporter()
    app, queue = FastAPI(), aw.AnalysisWorker()

    @app.post("/push")
    async def push():
        await queue.enqueue({"cluster_id": "c-1", "org_id": "o-1", "issues": [{"pod_name": "web"}, {"pod_name": "api"}]})
        return {}

    init_opentelemetry(app, span_processor=SimpleSpanProcessor(exporter))
    TestClient(app).post("/push", headers={"baggage": "note=from-the-client"})
    job = json.loads(json.dumps(queue._queue.get_nowait()))  # as it comes back from Redis
    assert set(job["trace"]) == {"traceparent"}

    _run_queued(job, return_value={"diagnosed_count": 2, "queued_actions": [{}]})
    request, analysis = exporter.get_finished_spans()
    assert (request.name, analysis.name, analysis.kind) == ("POST /push", "analysis job", SpanKind.CONSUMER)
    assert analysis.context.trace_id == request.context.trace_id and analysis.parent.span_id == request.context.span_id
    noted = dict(analysis.attributes)
    assert 0 <= noted.pop("zelqora.waited_seconds") < 60
    assert noted == {"zelqora.cluster_id": "c-1", "zelqora.issues": 2, "zelqora.diagnosed": 2, "zelqora.fixes": 1}


def test_a_push_that_is_not_kept_keeps_no_analysis_either(monkeypatch):
    monkeypatch.setattr(aw.settings, "REDIS_URL", "")
    monkeypatch.setenv("OTEL_TRACES_SAMPLER", "parentbased_traceidratio")
    monkeypatch.setenv("OTEL_TRACES_SAMPLER_ARG", "0")
    exporter = InMemorySpanExporter()
    init_worker_tracing(span_processor=SimpleSpanProcessor(exporter))
    queue = aw.AnalysisWorker()
    with background_span("push"):
        asyncio.run(queue.enqueue({"cluster_id": "c-1"}))
    job = queue._queue.get_nowait()
    assert int(job["trace"]["traceparent"][-2:], 16) & 1 == 0  # the "sampled" bit
    monkeypatch.delenv("OTEL_TRACES_SAMPLER")
    init_worker_tracing(span_processor=SimpleSpanProcessor(exporter))  # a worker that would keep everything of its own
    _run_queued(job, return_value={})
    assert exporter.get_finished_spans() == ()


@pytest.mark.parametrize("trace", [None, "nonsense", {"traceparent": 7}, {"traceparent": "00-zz-1-01"}, []])
def test_a_job_without_a_usable_trace_gets_its_own(spans, trace):
    done = _run_queued({"cluster_id": "c-1", "trace": trace}, return_value={})
    assert done.await_count == 1
    (span,) = spans()
    assert span.parent is None and span.name == "analysis job"


def test_without_tracing_a_job_is_queued_and_run_as_before(monkeypatch):
    monkeypatch.setattr(aw.settings, "REDIS_URL", "")
    queue = aw.AnalysisWorker()
    asyncio.run(queue.enqueue({"cluster_id": "c-1"}))
    job = queue._queue.get_nowait()
    assert set(job) == {"cluster_id", "pushed_at"}
    assert _run_queued(job, return_value={}).await_count == 1


def test_an_analysis_that_fails_is_counted_and_marked(spans, monkeypatch):
    before = metrics_registry._background_errors["analysis_job"]

    def no_database():
        raise RuntimeError("password=hunter2")

    session = type("Session", (), {"query": lambda self, *_: no_database(), "rollback": lambda self: None, "close": lambda self: None})
    monkeypatch.setattr(aw, "SessionLocal", session)
    asyncio.run(aw._run_queued_job({"cluster_id": "c-1", "org_id": "o-1", "issues": []}))
    (span,) = spans()
    assert span.status.status_code is StatusCode.ERROR and span.status.description == "analysis_job"
    assert metrics_registry._background_errors["analysis_job"] == before + 1
    assert "hunter2" not in span.to_json()


def test_a_step_of_an_analysis_shows_and_an_exception_only_by_its_type(spans):
    with background_span("analysis job"):
        with pytest.raises(ValueError):
            with step_span("AI diagnosis"):
                raise ValueError("the key sk-secret is wrong")
    step, analysis = spans()
    assert (step.name, step.status.description, step.parent.span_id) == ("AI diagnosis", "ValueError", analysis.context.span_id)
    assert "sk-secret" not in step.to_json() + analysis.to_json()
    # The step was handled: the analysis itself went on.
    assert analysis.status.status_code is StatusCode.UNSET


def test_what_fails_after_a_step_is_the_jobs_own_failure(spans):
    with background_span("analysis job"):
        with step_span("AI diagnosis"):
            pass
        metrics_registry.inc_error("analysis_job")
    step, analysis = spans()
    assert step.status.status_code is StatusCode.UNSET and analysis.status.description == "analysis_job"


def test_a_step_outside_a_job_is_no_trace(spans):
    with step_span("AI diagnosis"):
        pass
    assert spans() == ()


def test_the_ai_and_the_pods_logs_are_steps():
    source = (ROOT / "backend" / "app" / "services" / "analysis_worker.py").read_text(encoding="utf-8")
    for step, call in (("AI diagnosis", "diag = await call_custom_ai_copilot("),
                       ("logs and metrics of the pod", "obs_ctx = await fetch_pod_observability_context(")):
        assert call in source.split(f'with step_span("{step}"):\n')[1].split("\n")[0]


# --- scheduled jobs ---------------------------------------------------------------------------------------------------

def test_every_scheduled_job_is_traced(monkeypatch, spans):
    service = poller.ClusterPollerService()
    monkeypatch.setattr(poller, "previous_keys", lambda: ["a key"])  # the job that only runs while a key is replaced
    monkeypatch.setattr(service.scheduler, "start", lambda: None)
    service.start()
    jobs = {job.id: job.func for job in service.scheduler.get_jobs()} or {
        args[0].id: args[0].func for args in service.scheduler._pending_jobs
    }
    assert len(jobs) == 8
    for lock in ("leader_lock", "purge_lock", "anchor_lock", "full_verify_lock", "export_lock", "key_lock", "direct_lock"):
        monkeypatch.setattr(getattr(service, lock), "try_acquire", lambda: False)
    monkeypatch.setattr(service, "_ensure_partitions_sync", lambda: [])
    for func in jobs.values():
        asyncio.run(func())
    found = {span.name: span.attributes.get("zelqora.skipped") for span in spans()}
    # Another worker has them; the partitions are prepared by every worker.
    assert found == {
        "job audit_chain_anchor": "lock not acquired", "job audit_export": "lock not acquired",
        "job audit_full_verify": "lock not acquired", "job direct_cluster_collection": "lock not acquired",
        "job encryption_key": "lock not acquired", "job k8s_cluster_poller": "lock not acquired",
        "job metrics_retention_purge": "lock not acquired", "job snapshot_partitions": None,
    }
    assert set(found) == {f"job {job_id}" for job_id in jobs}  # each trace is named after its job


def test_a_failing_job_is_marked_and_its_log_line_carries_the_trace(monkeypatch, spans):
    service = poller.ClusterPollerService()
    lines = []

    class Lines(logging.Handler):
        def emit(self, record):
            lines.append(json.loads(JsonLogFormatter().format(record)))

    def broken():
        raise RuntimeError("no space left")

    monkeypatch.setattr(service, "_ensure_partitions_sync", broken)
    handler = Lines()
    poller.logger.addHandler(handler)
    try:
        assert asyncio.run(service.snapshot_partitions_job()) == []
    finally:
        poller.logger.removeHandler(handler)
    (span,) = spans()
    assert span.status.status_code is StatusCode.ERROR and span.status.description == "snapshot_partitions"
    assert lines[0]["trace_id"] == format(span.context.trace_id, "032x")
    # The next run starts clean, in a trace of its own.
    monkeypatch.setattr(service, "_ensure_partitions_sync", lambda: [])
    asyncio.run(service.snapshot_partitions_job())
    again = spans()[1]
    assert again.status.status_code is StatusCode.UNSET and again.context.trace_id != span.context.trace_id


def test_a_job_started_inside_a_request_is_still_a_trace_of_its_own(spans):
    with background_span("request"):
        with background_span("job x"):
            pass
    job, request = spans()
    assert job.parent is None and job.context.trace_id != request.context.trace_id


def test_the_servers_check_of_itself_is_traced(monkeypatch, spans):
    monkeypatch.setattr(server_watch.ServerWatch, "check", lambda self: None)
    monkeypatch.setattr(server_watch.asyncio, "sleep", AsyncMock(side_effect=asyncio.CancelledError))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(server_watch.watch("worker"))
    assert [span.name for span in spans()] == ["job server_watch"]


# --- database queries -------------------------------------------------------------------------------------------------

def test_a_jobs_queries_belong_to_it_and_stray_ones_are_left_out(scratch_engine):
    exporter = InMemorySpanExporter()
    init_worker_tracing(engine=scratch_engine, span_processor=SimpleSpanProcessor(exporter))

    def query():
        with scratch_engine.connect() as conn:
            conn.execute(text("SELECT :v"), {"v": "secret-value"})

    query()  # what a readiness probe or the startup asks
    assert exporter.get_finished_spans() == ()
    with background_span("job x"):
        query()
    found = {span.name: span for span in exporter.get_finished_spans()}
    job = found.pop("job x")
    assert found and all(span.parent.span_id == job.context.span_id for span in found.values())
    assert any("SELECT" in (span.attributes.get("db.statement") or "") for span in found.values())
    assert "secret-value" not in "".join(span.to_json() for span in found.values())


def test_the_readiness_probe_of_a_traced_api_records_nothing(scratch_engine):
    exporter = InMemorySpanExporter()
    app = FastAPI()

    @app.get("/readyz")
    def readyz():
        with scratch_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {}

    init_opentelemetry(app, engine=scratch_engine, span_processor=SimpleSpanProcessor(exporter))
    assert TestClient(app).get("/readyz").status_code == 200
    assert exporter.get_finished_spans() == ()


def test_the_configured_sampler_still_decides(monkeypatch):
    monkeypatch.setenv("OTEL_TRACES_SAMPLER", "parentbased_traceidratio")
    monkeypatch.setenv("OTEL_TRACES_SAMPLER_ARG", "0.25")
    init_worker_tracing(span_processor=SimpleSpanProcessor(InMemorySpanExporter()))
    assert "0.25" in observability._tracer_provider.sampler.get_description()


# --- Docker Compose ---------------------------------------------------------------------------------------------------

def test_compose_passes_the_tracing_settings_on():
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    for name in ("backend", "worker"):
        env = services[name]["environment"]
        for setting in ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "OTEL_EXPORTER_OTLP_HEADERS",
                        "OTEL_TRACES_SAMPLER", "OTEL_TRACES_SAMPLER_ARG", "OTEL_RESOURCE_ATTRIBUTES", "OTEL_SDK_DISABLED"):
            # No value: passed on when set, absent otherwise. An empty OTEL_TRACES_SAMPLER would be warned about.
            assert setting in env and env[setting] is None
        assert f"-zelqora-{name}}}" in env["OTEL_SERVICE_NAME"]


# --- the load benchmark -----------------------------------------------------------------------------------------------

def test_the_benchmark_times_the_analyses_and_both_halves_of_a_read():
    summary = benchmark_load.run_load_benchmark(num_agents=4, pushes_per_agent=2, purge_audit=True, fix_share=0.5)
    assert summary["errors"] == 0, (summary["failed_responses"], summary["consistency_problems"])
    assert summary["analysis_ms"]["count"] == 2 * (1 + 2)  # two failing agents: the push of the seeding, and two more
    reads = summary["dashboard_and_audit_verify_ms"]["count"]
    assert summary["cluster_list_ms"]["count"] == summary["audit_verify_ms"]["count"] == reads == 4
    assert summary["analysis_drain_seconds"] >= 0


def test_an_analysis_that_fails_or_never_runs_counts_as_an_error(monkeypatch):
    async def broken(job, *_args, **_kwargs):
        return {"error": "boom"}

    monkeypatch.setattr(aw, "process_analysis_job", broken)
    summary = benchmark_load.run_load_benchmark(num_agents=2, pushes_per_agent=1, purge_audit=True, fix_share=0.5)
    assert summary["consistency_problems"] == ["2 analyses failed or were dropped"] and summary["errors"] == 1

    monkeypatch.setattr(benchmark_load._AnalysisJobs.wait_for, "__defaults__", (0.0,))
    monkeypatch.setattr(aw.AnalysisWorker, "enqueue", AsyncMock())
    summary = benchmark_load.run_load_benchmark(num_agents=2, pushes_per_agent=1, purge_audit=True, fix_share=0.5)
    assert summary["consistency_problems"] == ["0 analyses ran, expected 2"]


def test_the_summary_adds_what_older_results_do_not_have():
    old = json.loads((ROOT / "docs" / "benchmarks" / "results" / "postgresql-100.json").read_text(encoding="utf-8"))
    for key in ("analysis_ms", "cluster_list_ms", "audit_verify_ms", "analysis_drain_seconds"):
        old.pop(key, None)
    assert detail_table([old]) is None
    stats = {"count": 30, "p50": 1, "p95": 2.5, "p99": 3}
    new = {**old, "cluster_list_ms": stats, "audit_verify_ms": stats, "analysis_ms": stats, "analysis_drain_seconds": 1.25}
    lines = detail_table([old, new]).splitlines()
    assert len(lines) == 3 and lines[2].endswith("| 1 / 2.5 / 3 | 1 / 2.5 / 3 | 30 | 1 / 2.5 / 3 | 1.25 |")
