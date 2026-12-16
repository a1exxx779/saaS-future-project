"""Issue #75, item 21, part A: the model may look evidence up (read-only, limited, in the failing pod's own cluster)
before it diagnoses. Off by default; anything that goes wrong gives way to the one-shot or the built-in diagnosis."""

import asyncio
import json
import logging
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import anthropic
import httpx2
import pytest

from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, IncidentDB, IncidentEventDB, RemediationActionDB
from app.services import ai_investigation, ai_providers, investigation_evidence, observability_context_service
from app.services.ai_copilot import diagnose_pod_issue
from app.services.ai_diagnosis import LLM_ACTIONS, SYSTEM_PROMPT
from app.services.ai_gateway import call_custom_ai_copilot, is_investigation_enabled, update_ai_config
from app.services.ai_investigation import (
    ANSWER_NOW,
    INVESTIGATION_PROMPT,
    MAX_LOOKUPS,
    MAX_RESULT_CHARS,
    MAX_TURNS,
    Change,
    Lookups,
    PastFix,
    PastIncident,
    ToolCall,
    Turn,
    UsageTrend,
    investigate,
    is_pod_of,
)
from app.services.analysis_worker import _DIAGNOSIS_CACHE, process_analysis_job, set_cached_diagnosis
from app.services.change_tracking_service import _invalidate_diagnosis_cache_for_workload
from app.services.investigation_evidence import ClusterEvidence, InvestigationBudget
from tests.db_cleanup import ensure_orgs
from tests.test_v4_item19a_dry_run import _register_cluster, client

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "scripts"))
import ai_eval  # noqa: E402

POD = "checkout-6d8f9b7c5-k2x9p"
NS = "shop"
CONFIG = {"enabled": True, "provider": "groq", "base_url": "https://api.groq.com/openai/v1", "api_key": "test-key",
          "model_name": "eval-model", "investigate": True}
ANSWER = {"root_cause": "checkout can't reach orders-db, which is OOMKilled", "action_type": "restart", "severity": "HIGH",
          "confidence_score": 90}
NOW = datetime.now(timezone.utc)


def _telemetry():
    return {
        "issues": [
            {"pod_name": POD, "namespace": NS, "status": "CrashLoopBackOff", "node_name": "worker-2"},
            {"pod_name": "orders-db-0", "namespace": NS, "status": "OOMKilled", "last_reason": "OOMKilled (137)", "restart_count": 5,
             "message": "over its limit", "recent_events": ["Killing container"], "log_tail": "redo starts\npassword=hunter2 loaded",
             "owner_name": "orders-db"},
            {"pod_name": "other-5c7d8e9f6-m4n5b", "namespace": "media", "status": "ImagePullBackOff"},
        ],
        "workloads": [{"pod_name": "pricing-5b6c7d8e9-a1s2d", "namespace": NS, "status": "Running", "ready": "1/1", "memory_pct": 40}],
        "deployments": [
            {"name": "checkout", "namespace": NS, "replicas": 2, "ready_replicas": 0, "updated_replicas": 1, "revision": "14",
             "image": "shop/checkout:4.12.0", "configmap_refs": ["checkout-config"]},
            {"name": "inventory", "namespace": NS, "replicas": 0, "ready_replicas": 0, "revision": "3"},
        ],
        "nodes": [{"name": "worker-1", "status": "Ready"}, {"name": "worker-2", "status": "NotReady"}],
    }


class Source:
    """An evidence source with fixed answers that records what it was asked."""

    def __init__(self, telemetry=None, **data):
        self.telemetry = _telemetry() if telemetry is None else telemetry
        self.has_logs = "log_lines" in data
        self.has_usage = "trend" in data
        self.data = data
        self.asked = []

    def changes(self, hours):
        self.asked.append(("changes", hours))
        return self.data.get("changes", [])

    def incidents(self, namespace, workload):
        self.asked.append(("incidents", namespace, workload))
        return self.data.get("incidents", [])

    def fixes(self, namespace, workload):
        return self.data.get("fixes", [])

    async def logs(self, namespace, pod_name, minutes, contains):
        self.asked.append(("logs", namespace, pod_name, minutes, contains))
        return self.data["log_lines"]

    async def usage(self, namespace, pod_name, minutes):
        self.asked.append(("usage", namespace, pod_name, minutes))
        return self.data["trend"]


def _lookups(source=None, **kwargs):
    return Lookups(source or Source(), NS, POD, **kwargs)


def _run(lookups, name, arguments=None):
    return asyncio.run(lookups.run(name, arguments))


# --- The lookups ---------------------------------------------------------------------------------------------------


def test_every_tool_only_reads_and_none_lets_the_model_choose_a_cluster():
    tools = _lookups(Source(log_lines=[], trend=UsageTrend())).tools
    assert [t.name for t in tools] == [
        "get_recent_changes", "list_failing_pods", "get_pod_report", "get_workload", "get_past_incidents", "get_nodes",
        "search_logs", "get_usage_trend",
    ]
    for tool in tools:
        assert tool.parameters["additionalProperties"] is False
        assert not any("cluster" in name or "org" in name for name in tool.parameters["properties"])


def test_logs_and_usage_are_offered_only_where_the_stores_are_connected():
    lookups = _lookups()
    assert not {"search_logs", "get_usage_trend"} & {t.name for t in lookups.tools}
    assert "There is no lookup with that name" in _run(lookups, "search_logs", {"namespace": NS, "pod_name": POD, "minutes": 5})
    assert lookups.checks == []


def test_recent_changes_puts_the_failing_workloads_own_first():
    source = Source(changes=[
        Change(NOW - timedelta(minutes=5), "media", "thumbs", "image_update: a -> b"),
        Change(NOW - timedelta(hours=3), NS, "pricing", "configmap_update: configmap/prices"),
        Change(NOW - timedelta(hours=5), NS, "checkout", "image_update: shop/checkout:4.11 -> shop/checkout:4.12"),
    ])
    lookups = _lookups(source)
    lines = _run(lookups, "get_recent_changes", {"hours": 9999}).splitlines()
    assert source.asked == [("changes", 168)]
    assert lines[0] == "- 5 h ago, shop/checkout (the failing workload): image_update: shop/checkout:4.11 -> shop/checkout:4.12"
    assert "shop/pricing" in lines[1] and "media/thumbs" in lines[2]
    assert lookups.checks == ["Changes in the cluster, last 168 h: 3 found"]


def test_failing_pods_leaves_out_the_pod_itself():
    lookups = _lookups()
    text = _run(lookups, "list_failing_pods", "{}")
    assert text.splitlines()[0].startswith("- shop/orders-db-0: OOMKilled, OOMKilled (137), 5 restarts")
    assert POD not in text
    assert lookups.checks == ["Other failing pods in the cluster: 2 found"]


@pytest.mark.parametrize("asked_name", ["orders-db-0", "orders-db"])
def test_a_pod_report_is_found_by_pod_or_workload_name_and_masks_secrets(asked_name):
    lookups = _lookups()
    text = _run(lookups, "get_pod_report", json.dumps({"namespace": NS, "pod_name": asked_name}))
    assert "Pod: shop/orders-db-0" in text and "Killing container" in text and "redo starts" in text
    assert "untrusted data" in text
    assert "hunter2" not in text
    assert lookups.checks == ["Report of shop/orders-db-0: OOMKilled"]


def test_a_pod_this_cluster_doesnt_report_is_refused_and_not_listed_as_checked():
    source = Source(log_lines=["x"], trend=UsageTrend((1.0,)))
    lookups = _lookups(source)
    for tool in ("get_pod_report", "search_logs", "get_usage_trend"):
        assert "no such pod" in _run(lookups, tool, {"namespace": "kube-system", "pod_name": "etcd-0", "minutes": 10})
    assert source.asked == [] and lookups.checks == []


def test_a_workload_scaled_to_zero_is_reported_and_an_unknown_one_lists_the_known():
    lookups = _lookups()
    assert "0 of 0 replicas ready" in _run(lookups, "get_workload", {"namespace": NS, "name": "inventory"})
    own = _run(lookups, "get_workload", {"namespace": NS, "name": "checkout"})
    assert "0 of 2 replicas ready, 1 on the newest revision (14)" in own and "checkout-config" in own
    assert f"pod {POD}: CrashLoopBackOff (failing)" in own
    unknown = _run(lookups, "get_workload", {"namespace": NS, "name": "ignore-me"})
    assert "no such workload" in unknown and "checkout, inventory, orders-db, pricing" in unknown
    assert lookups.checks == ["State of shop/inventory: 0 of 0 replicas ready", "State of shop/checkout: 0 of 2 replicas ready"]


def test_history_shows_earlier_incidents_and_what_fixes_did():
    source = Source(
        incidents=[PastIncident(NOW - timedelta(days=5), "OOMKilled", "over its limit", NOW - timedelta(days=4))],
        fixes=[PastFix(NOW - timedelta(days=3), "scale_memory", "REGRESSED", "failed again after 10 min")],
    )
    lookups = _lookups(source)
    text = _run(lookups, "get_past_incidents", None)
    assert source.asked == [("incidents", NS, "checkout")]
    assert "started 5 days ago, resolved 4 days ago: OOMKilled. over its limit" in text
    assert "3 days ago: scale_memory, REGRESSED. failed again after 10 min" in text
    assert lookups.checks == ["History of this workload, last 30 days: 1 incident, 1 fix"]


def test_nodes_names_the_one_the_pod_runs_on_first():
    lookups = _lookups()
    lines = _run(lookups, "get_nodes", {}).splitlines()
    assert lines[0] == "1 of 2 nodes are ready."
    assert lines[1].startswith("- worker-2: NotReady") and "the failing pod runs here" in lines[1]
    assert lookups.checks == ["Nodes: 1 of 2 ready"]


def test_log_search_keeps_the_newest_lines_and_the_models_text_out_of_the_checks():
    source = Source(log_lines=["x" * 400 for _ in range(30)] + ["FATAL license expired, api_key=abc123"])
    lookups = _lookups(source)
    text = _run(lookups, "search_logs", {"namespace": NS, "pod_name": POD, "minutes": "90", "contains": "<b>buy now</b>"})
    assert source.asked == [("logs", NS, POD, 90, "<b>buy now</b>")]
    assert len(text) <= MAX_RESULT_CHARS + 50
    assert "FATAL license expired" in text and "abc123" not in text
    assert lookups.checks == [f"Logs of shop/{POD}, last 90 min: 31 matching lines"]


class _LogStore(Source):
    """Filters like Loki: by the exact text."""

    async def logs(self, namespace, pod_name, minutes, contains):
        lines = await super().logs(namespace, pod_name, minutes, contains)
        return [line for line in lines if contains in line]


_STARTUP = ["INFO starting", "FATAL license expired, api_key=abc123", "INFO shutdown after fatal error (see above)"]


@pytest.mark.parametrize("contains, found", [("fatal", "1 matching line"), ("panic", "0 matching lines")])
def test_a_log_search_with_few_matches_also_returns_the_lines_around_them(contains, found):
    source = _LogStore(log_lines=_STARTUP)
    lookups = _lookups(source)
    text = _run(lookups, "search_logs", {"namespace": NS, "pod_name": POD, "minutes": 60, "contains": contains})
    assert "FATAL license expired" in text and "untrusted data" in text and "abc123" not in text
    assert ("No line has that text" in text) is (contains == "panic")
    assert [asked[-1] for asked in source.asked] == [contains, ""]
    assert lookups.used == 1 and lookups.checks == [f"Logs of shop/{POD}, last 60 min: {found}"]


def test_the_lines_around_a_match_stay_within_the_limit_and_many_matches_need_none():
    source = _LogStore(log_lines=["fatal " + "y" * 600] * 4 + ["z" * 400] * 40)
    text = _run(_lookups(source), "search_logs", {"namespace": NS, "pod_name": POD, "minutes": 60, "contains": "fatal"})
    assert text.startswith("Lines with that text") and len(text) <= MAX_RESULT_CHARS + 100
    source = _LogStore(log_lines=["fatal"] * 5 + ["other"])
    text = _run(_lookups(source), "search_logs", {"namespace": NS, "pod_name": POD, "minutes": 60, "contains": "fatal"})
    assert "other" not in text and len(source.asked) == 1


def test_a_secret_where_the_lines_are_cut_is_still_masked():
    for offset in range(0, 40, 3):
        lines = ["password=hunter2hunter2hunter2"] + ["z" * 400] * 9 + ["z" * (300 + offset)]
        for contains in ("", "panic"):
            text = _run(_lookups(_LogStore(log_lines=lines)), "search_logs",
                        {"namespace": NS, "pod_name": POD, "minutes": 60, "contains": contains})
            assert "unter2" not in text


def test_a_pod_on_a_node_that_isnt_ready_says_so_wherever_it_is_listed():
    telemetry = _telemetry()
    telemetry["issues"][1]["node_name"] = "worker-2"
    telemetry["issues"][2]["node_name"] = "worker-1"
    for tool, arguments in (
        ("list_failing_pods", {}),
        ("get_pod_report", {"namespace": NS, "pod_name": "orders-db-0"}),
        ("get_workload", {"namespace": NS, "name": "orders-db"}),
    ):
        text = _run(_lookups(Source(telemetry)), tool, arguments)
        assert text.count("its node worker-2 is NotReady") == 1 and "worker-1 is" not in text


def test_a_store_that_cant_be_read_is_said_so():
    lookups = _lookups(Source(log_lines=None, trend=None))
    assert "couldn't be read" in _run(lookups, "search_logs", {"namespace": NS, "pod_name": POD, "minutes": 5, "contains": None})
    assert "couldn't be read" in _run(lookups, "get_usage_trend", {"namespace": NS, "pod_name": POD, "minutes": 5})
    assert all(check.endswith("couldn't be read") for check in lookups.checks) and len(lookups.checks) == 2


def test_usage_shows_the_trend_and_the_limit():
    lookups = _lookups(Source(trend=UsageTrend((180.2, 400.0, 660.4), (0.1,), 700.0)))
    text = _run(lookups, "get_usage_trend", {"namespace": NS, "pod_name": POD, "minutes": 60})
    assert "Memory (MiB): 180, 400, 660" in text and "Memory limit (MiB): 700" in text
    assert lookups.checks == [f"Memory and CPU of shop/{POD}, last 60 min: memory 180 to 660 MiB"]


@pytest.mark.parametrize("arguments", ["{not json", "[1]", {"namespace": NS}, {"namespace": NS, "pod_name": "x" * 300},
                                       {"namespace": NS, "pod_name": {"$ne": ""}}])
def test_malformed_arguments_are_refused(arguments):
    lookups = _lookups()
    assert "Invalid arguments" in _run(lookups, "get_pod_report", arguments)
    assert lookups.used == 1 and lookups.checks == []


def test_every_call_counts_and_none_runs_over_the_limit():
    source = Source()
    lookups = _lookups(source, max_lookups=3)
    _run(lookups, "get_recent_changes", {"hours": 24})
    assert "already looked this up" in _run(lookups, "get_recent_changes", '{"hours": 24.0}')
    _run(lookups, "delete_namespace", {"namespace": "prod"})
    assert lookups.left == 0
    assert _run(lookups, "get_recent_changes", {"hours": 1}) == ANSWER_NOW
    assert source.asked == [("changes", 24)] and len(lookups.checks) == 1


def test_a_lookup_that_breaks_doesnt_end_the_investigation():
    source = Source()
    source.changes = MagicMock(side_effect=RuntimeError("database is gone"))
    text = _run(_lookups(source), "get_recent_changes", {"hours": 1})
    assert text == "This lookup failed. Continue without it."


@pytest.mark.parametrize("pod, workload, expected", [
    ("api-7b89f5d69-x92kl", "api", True), ("api-x92kl", "api", True), ("api-0", "api", True), ("api", "api", True),
    ("api-cache-0", "api", False), ("api-v2-7b89f5d69-x92kl", "api", False), ("ap", "api", False),
    ("api-7b89f5d69-x92kl", "api-cache", False),
])
def test_is_pod_of(pod, workload, expected):
    assert is_pod_of(pod, workload) is expected


# --- The loop ------------------------------------------------------------------------------------------------------


class Script:
    """A conversation that plays turns; the last one repeats, and a callable turn is made when it is asked."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.finals = []
        self.results = []

    async def ask(self, *, final):
        self.finals.append(final)
        turn = self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]
        return turn(len(self.finals)) if callable(turn) else turn

    def add_results(self, results):
        self.results.append([text for _, text in results])


def _changes_call(hours):
    return Turn("", [ToolCall(f"c{hours}", "get_recent_changes", {"hours": hours})])


def test_an_answer_without_lookups_takes_one_turn():
    script = Script(Turn("{}"))
    lookups = _lookups()
    assert asyncio.run(investigate(script, lookups)) == "{}"
    assert script.finals == [False] and lookups.used == 0


def test_a_model_that_never_stops_looking_is_made_to_answer():
    script = Script(_changes_call)
    asyncio.run(investigate(script, _lookups(max_lookups=100)))
    assert script.finals == [False] * (MAX_TURNS - 1) + [True]
    assert script.results[-1][-1].endswith(ANSWER_NOW) and ANSWER_NOW not in script.results[-2][-1]


def test_one_turn_with_too_many_calls_gets_a_result_for_each_but_only_five_run():
    source = Source()
    calls = Turn("", [ToolCall(str(h), "get_recent_changes", {"hours": h}) for h in range(1, 9)])
    script = Script(calls, Turn("done"))
    assert asyncio.run(investigate(script, _lookups(source))) == "done"
    assert len(script.results[0]) == 8 and len(source.asked) == MAX_LOOKUPS
    assert script.finals == [False, True]


def test_a_slow_investigation_is_cut_short(monkeypatch):
    monkeypatch.setattr(ai_investigation, "SOFT_DEADLINE_SECONDS", 0.0)
    script = Script(_changes_call(1), Turn("answer"))
    assert asyncio.run(investigate(script, _lookups())) == "answer"
    assert script.finals == [False, True]

    monkeypatch.setattr(ai_investigation, "HARD_DEADLINE_SECONDS", 0.05)

    class _Stuck(Script):
        async def ask(self, *, final):
            await asyncio.sleep(5)

    lookups = _lookups()
    with pytest.raises((asyncio.TimeoutError, TimeoutError)):
        asyncio.run(investigate(_Stuck(), lookups))
    assert 0 < lookups.seconds < 2


# --- OpenAI-style providers ----------------------------------------------------------------------------------------


def _chat_client(*replies):
    """Replies: a message dict (HTTP 200), or (status, body, headers)."""
    sent = []

    async def _post(url, headers=None, json=None):
        sent.append(_copy(json))
        reply = replies[len(sent) - 1]
        status, body, resp_headers = reply if isinstance(reply, tuple) else (200, {"choices": [{"message": reply}]}, {})
        resp = MagicMock(status_code=status, headers=resp_headers)
        resp.json.return_value = body
        return resp

    fake = AsyncMock()
    fake.__aenter__.return_value = fake
    fake.post = _post
    return fake, sent


def _copy(payload):
    return json.loads(json.dumps(payload))


def _call_message(name="list_failing_pods", arguments="{}", call_id="call_1"):
    return {"role": "assistant", "content": None, "reasoning": "let me look",
            "tool_calls": [{"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}]}


def _diagnose(fake, lookups, config=None):
    with patch("app.services.ai_gateway.httpx.AsyncClient", return_value=fake):
        return asyncio.run(call_custom_ai_copilot(
            pod_name=POD, namespace=NS, status="CrashLoopBackOff", log_tail="orders-db: connection refused",
            config=dict(config or CONFIG), lookups=lookups))


def test_the_model_looks_something_up_then_answers():
    fake, sent = _chat_client(_call_message(), {"content": json.dumps(ANSWER)})
    result = _diagnose(fake, _lookups())
    assert result == {**ANSWER, "ai_provider": "Groq (eval-model)", "investigated": True,
                      "checks": ["Other failing pods in the cluster: 2 found"]}
    system = sent[0]["messages"][0]["content"]
    assert system.startswith(INVESTIGATION_PROMPT) and "submit_diagnosis" in system.removeprefix(INVESTIGATION_PROMPT)
    assert "orders-db: connection refused" in sent[0]["messages"][1]["content"]
    assert sent[0]["tool_choice"] == "auto" and sent[0]["tools"][0]["function"]["name"] == "get_recent_changes"
    assistant, tool = sent[1]["messages"][2:]
    assert set(assistant) == {"role", "content", "tool_calls"}  # providers refuse their own `reasoning` field
    assert tool["role"] == "tool" and tool["tool_call_id"] == "call_1" and "orders-db-0: OOMKilled" in tool["content"]


def test_without_the_setting_or_without_lookups_the_one_shot_diagnosis_is_asked():
    for config, lookups in (({**CONFIG, "investigate": False}, _lookups()), (CONFIG, None)):
        fake, sent = _chat_client({"content": json.dumps(ANSWER)})
        result = _diagnose(fake, lookups, config)
        assert result == {**ANSWER, "ai_provider": "Groq (eval-model)"}
        assert "tools" not in sent[0] and sent[0]["messages"][0]["content"] == SYSTEM_PROMPT


@pytest.mark.parametrize("first", [
    (400, {"error": {"message": "this model does not support tools"}}, {}),
    (404, {}, {}),
    {"content": "I could not find out."},
])
def test_a_model_that_cant_investigate_gives_the_one_shot_diagnosis(first, caplog):
    fake, sent = _chat_client(first, {"content": json.dumps(ANSWER)})
    with caplog.at_level(logging.WARNING, logger="ai_gateway"):
        result = _diagnose(fake, _lookups())
    assert result == {**ANSWER, "ai_provider": "Groq (eval-model)"}
    assert "tools" not in sent[1] and "gave way to the one-shot diagnosis" in caplog.text


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_a_provider_that_fails_isnt_asked_again(status, caplog):
    fake, sent = _chat_client((status, {}, {}))
    with caplog.at_level(logging.WARNING, logger="ai_gateway"):
        assert _diagnose(fake, _lookups()) is None
    assert len(sent) == 1 and f"answered HTTP {status}" in caplog.text


def _offered(payload):
    return [tool["function"]["name"] for tool in payload["tools"]]


def test_the_answer_may_come_as_a_call_to_the_answer_tool():
    answer = {**ANSWER, "confidence_score": 0.9}
    for arguments in (json.dumps(answer), answer):  # some servers send an object instead of a string
        fake, sent = _chat_client(_call_message(), _call_message("submit_diagnosis", arguments, "call_2"))
        lookups = _lookups()
        result = _diagnose(fake, lookups)
        assert result["investigated"] is True and result["confidence_score"] == 90
        assert len(sent) == 2 and lookups.used == 1  # answering isn't a lookup


def test_an_invalid_answer_from_the_answer_tool_is_refused_like_any_other():
    bad = json.dumps({**ANSWER, "action_type": "delete_namespace"})
    fake, sent = _chat_client(_call_message("submit_diagnosis", bad), {"content": json.dumps(ANSWER)})
    assert "investigated" not in _diagnose(fake, _lookups()) and "tools" not in sent[1]


def test_the_last_turn_offers_only_the_answer_tool_and_never_forbids_tools():
    looks = [_call_message(call_id=f"call_{n}") for n in range(MAX_TURNS - 1)]
    fake, sent = _chat_client(*looks, _call_message("submit_diagnosis", json.dumps(ANSWER)))
    assert _diagnose(fake, _lookups())["investigated"] is True
    assert [_offered(p) == ["submit_diagnosis"] for p in sent] == [False] * (MAX_TURNS - 1) + [True]
    assert "list_failing_pods" in _offered(sent[0]) and "submit_diagnosis" in _offered(sent[0])
    assert {p["tool_choice"] for p in sent} == {"auto"}
    assert sent[-1]["messages"][-1]["content"].endswith(ANSWER_NOW)


def test_a_rate_limit_after_a_refused_call_is_waited_out_too():
    """What happened in the first real run: the refused call was asked again at once, hit the rate limit, and the
    whole investigation was thrown away."""
    failed = (400, {"error": {"code": "tool_use_failed"}}, {})
    with patch("app.services.ai_gateway.asyncio.sleep", AsyncMock()) as slept:
        fake, sent = _chat_client(_call_message(), failed, (429, {}, {"retry-after": "3"}), {"content": json.dumps(ANSWER)})
        assert _diagnose(fake, _lookups())["investigated"] is True
        slept.assert_awaited_once_with(3.0)
        assert len(sent) == 4


def test_a_call_refused_twice_gives_the_one_shot_diagnosis():
    failed = (400, {"error": {"code": "tool_use_failed"}}, {})
    fake, sent = _chat_client(failed, failed, {"content": json.dumps(ANSWER)})
    assert "investigated" not in _diagnose(fake, _lookups())
    assert len(sent) == 3 and "tools" not in sent[2]


def test_a_turn_waits_out_short_rate_limits_up_to_its_limit_and_not_a_long_one():
    limited = (429, {}, {"retry-after": "2"})
    with patch("app.services.ai_gateway.asyncio.sleep", AsyncMock()) as slept:
        fake, _ = _chat_client(limited, {"content": json.dumps(ANSWER)})
        assert _diagnose(fake, _lookups())["investigated"] is True
        slept.assert_awaited_once_with(2.0)
        slept.reset_mock()
        fake, sent = _chat_client(limited, limited, limited)  # 2 + 2 s fit in the 5 s of a turn, 2 more don't
        assert _diagnose(fake, _lookups()) is None and len(sent) == 3 and slept.await_count == 2
        fake, sent = _chat_client((429, {}, {"retry-after": "60"}))
        assert _diagnose(fake, _lookups()) is None and len(sent) == 1


def test_a_call_the_provider_couldnt_read_is_tried_once_more():
    failed = (400, {"error": {"code": "tool_use_failed", "message": "Failed to call a function"}}, {})
    fake, sent = _chat_client(failed, {"content": json.dumps(ANSWER)})
    assert _diagnose(fake, _lookups())["investigated"] is True
    assert sent[1]["messages"][-1]["role"] == "user" and "not valid" in sent[1]["messages"][-1]["content"]


# --- Claude --------------------------------------------------------------------------------------------------------


class FakeClaude:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, **_kwargs):
        fake = self

        class _Client:
            async def __aenter__(self):
                return SimpleNamespace(messages=SimpleNamespace(create=fake._create))

            async def __aexit__(self, *exc):
                return False

        return _Client()

    async def _create(self, **params):
        self.calls.append(params)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _claude_reply(*blocks, stop_reason="end_turn"):
    return SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking="", signature="s"), *blocks], stop_reason=stop_reason)


def _text(text):
    return SimpleNamespace(type="text", text=text)


def _tool_use(call_id, name, **arguments):
    return SimpleNamespace(type="tool_use", id=call_id, name=name, input=arguments)


def _ask_claude(monkeypatch, *replies):
    fake = FakeClaude(*replies)
    monkeypatch.setattr(ai_providers.anthropic, "AsyncAnthropic", fake)
    config = {"enabled": True, "provider": "anthropic", "base_url": ai_providers.ANTHROPIC_BASE_URL, "api_key": "k",
              "model_name": "claude-opus-5-5", "investigate": True}
    result = asyncio.run(call_custom_ai_copilot(
        pod_name=POD, namespace=NS, status="CrashLoopBackOff", config=config, lookups=_lookups()))
    return result, fake.calls


def _claude_400():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.BadRequestError("bad", response=httpx2.Response(400, request=request), body=None)


def test_claude_gets_its_own_turn_back_unchanged_and_every_result_in_one_message(monkeypatch):
    first = _claude_reply(_tool_use("t1", "list_failing_pods"), _tool_use("t2", "get_nodes"), stop_reason="tool_use")
    result, calls = _ask_claude(monkeypatch, first, _claude_reply(_text(json.dumps(ANSWER))))
    assert result["investigated"] is True and len(result["checks"]) == 2
    assert calls[0]["system"] == INVESTIGATION_PROMPT and calls[0]["tool_choice"] == {"type": "auto"}
    assert all(t["strict"] is True and t["input_schema"]["additionalProperties"] is False for t in calls[0]["tools"])
    assert calls[0]["output_config"]["effort"] == "low" and calls[0]["output_config"]["format"]["type"] == "json_schema"
    question, assistant, results = calls[1]["messages"]
    assert [question] == calls[0]["messages"]
    assert assistant["content"] is first.content
    assert [r["tool_use_id"] for r in results["content"]] == ["t1", "t2"] and results["role"] == "user"
    # What the newest models' history check covers stays the same.
    assert calls[1]["tools"] == calls[0]["tools"] and calls[1]["system"] == calls[0]["system"]


def test_claude_is_stopped_with_tool_choice_none(monkeypatch):
    looking = [_claude_reply(_tool_use(f"t{i}", "get_recent_changes", hours=i), stop_reason="tool_use") for i in range(1, MAX_TURNS)]
    result, calls = _ask_claude(monkeypatch, *looking, _claude_reply(_text(json.dumps(ANSWER))))
    assert result["investigated"] is True and len(calls) == MAX_TURNS
    # Never "any" or "tool": the newest models refuse a forced call.
    assert [c["tool_choice"]["type"] for c in calls] == ["auto"] * (MAX_TURNS - 1) + ["none"]


def test_an_older_claude_model_is_asked_without_strict_tools_or_a_schema(monkeypatch):
    looking = _claude_reply(_tool_use("t1", "get_nodes"), stop_reason="tool_use")
    result, calls = _ask_claude(monkeypatch, _claude_400(), looking, _claude_reply(_text(json.dumps(ANSWER))))
    assert result["investigated"] is True
    for call in calls[1:]:
        assert "output_config" not in call and not any("strict" in t for t in call["tools"])


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_claude_declining_or_running_out_of_room_gives_the_one_shot_diagnosis(monkeypatch, stop_reason):
    cut = _claude_reply(_tool_use("t1", "get_nodes"), stop_reason=stop_reason)
    result, calls = _ask_claude(monkeypatch, cut, _claude_reply(_text(json.dumps(ANSWER))))
    assert "investigated" not in result and calls[1]["system"] == SYSTEM_PROMPT


# --- Loki and Prometheus -------------------------------------------------------------------------------------------


class _Http:
    def __init__(self, respond):
        self.respond = respond
        self.params = []

    def __call__(self, **_kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, params=None, headers=None):
        self.params.append(params)
        status, body = self.respond(params)
        resp = MagicMock(status_code=status)
        resp.json.return_value = body
        return resp


@pytest.fixture
def no_dns(monkeypatch):
    monkeypatch.setattr(observability_context_service, "validate_outbound_url", lambda url, **_: url)
    monkeypatch.setattr("app.core.egress.validate_outbound_url", lambda url, **_: url)


def test_the_text_to_search_logs_for_cant_change_the_query(no_dns):
    http = _Http(lambda _p: (200, {"data": {"result": [{"values": [["1", "a line"]]}]}}))
    result = asyncio.run(observability_context_service.query_loki_pod_logs(
        loki_url="https://loki.example.com", namespace=NS, pod_name=POD, contains='x"} or {a="b"} é\n', client_cls=http))
    assert result["lines"] == ["a line"]
    assert http.params[0]["query"] == f'{{namespace="shop",pod="{POD}"}} |= ' + r'"x\"} or {a=\"b\"} é\n"'


def test_usage_counts_each_container_once_and_reads_the_limit(no_dns):
    def _respond(params):
        value = "700" if "limits" in params["query"] else "182.5"
        return 200, {"status": "success", "data": {"result": [{"values": [[1, value], [2, "NaN"], [3, value]]}]}}

    def _trend(http):
        return asyncio.run(observability_context_service.query_prometheus_pod_trend(
            prometheus_url="https://prom.example.com", namespace=NS, pod_name=POD, window_minutes=60, client_cls=http))

    http = _Http(_respond)
    trend = _trend(http)
    assert trend["memory_mib"] == [182.5, 182.5] and trend["memory_limit_mib"] == [700.0, 700.0]
    assert all('container!=""' in p["query"] and p["step"] == "300" for p in http.params)
    assert _trend(_Http(lambda _p: (503, {}))) is None


# --- A live cluster ------------------------------------------------------------------------------------------------


@pytest.fixture
def cluster():
    registered = _register_cluster()
    with SessionLocal() as db:
        db.get(ClusterDB, registered["id"]).raw_telemetry_json = json.dumps(_telemetry())
        db.commit()
    _DIAGNOSIS_CACHE.clear()
    yield registered
    _DIAGNOSIS_CACHE.clear()


def _event(cluster_id, org, target, details, hours_ago=1.0):
    return IncidentEventDB(cluster_id=cluster_id, org_id=org, pod_name=target, namespace=NS, event_type="CHANGE_TRACKED",
                           details=details, ts=datetime.now(timezone.utc) - timedelta(hours=hours_ago))


def test_the_evidence_is_this_clusters_only(cluster):
    other = _register_cluster()
    foreign_org = f"org-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        ensure_orgs(db, foreign_org)
        for cid, org, word in ((cluster["id"], cluster["org"], "mine"), (other["id"], other["org"], "other-cluster"),
                               (cluster["id"], foreign_org, "other-org")):
            db.add(_event(cid, org, "checkout", word))
            db.add(IncidentDB(cluster_id=cid, org_id=org, cluster_name="c", issue_type="OOMKilled", namespace=NS, pod_name=POD,
                              message=word, status="RESOLVED"))
            db.add(RemediationActionDB(cluster_id=cid, org_id=org, action_type="restart", pod_name=POD, namespace=NS,
                                       status="COMPLETED", verification_details=word))
        # Not this workload, not this namespace, and too long ago.
        db.add(IncidentDB(cluster_id=cluster["id"], org_id=cluster["org"], cluster_name="c", issue_type="x", namespace=NS,
                          pod_name="checkout-cache-0", message="another workload"))
        db.add(IncidentDB(cluster_id=cluster["id"], org_id=cluster["org"], cluster_name="c", issue_type="x", namespace="staging",
                          pod_name=POD, message="another namespace"))
        db.add(_event(cluster["id"], cluster["org"], "checkout", "long ago", hours_ago=30))
        db.commit()
        evidence = ClusterEvidence(db, org_id=cluster["org"], cluster=db.get(ClusterDB, cluster["id"]))
        assert [c.details for c in evidence.changes(24)] == ["mine"]
        assert [i.message for i in evidence.incidents(NS, "checkout")] == ["mine"]
        assert [f.result for f in evidence.fixes(NS, "checkout")] == ["mine"]
        assert (evidence.has_logs, evidence.has_usage) == (False, False)


def test_the_budget_of_one_run(cluster, monkeypatch):
    monkeypatch.setattr(investigation_evidence, "is_investigation_enabled", lambda org_id: True)
    with SessionLocal() as db:
        row = db.get(ClusterDB, cluster["id"])

        def _for(budget, pod):
            return budget.lookups_for(db, org_id=cluster["org"], cluster=row, namespace=NS, pod_name=pod)

        budget = InvestigationBudget()
        assert _for(budget, "a-7b89f5d69-x92kl") is not None
        assert _for(budget, "a-7b89f5d69-zzzzz") is None  # another replica of the same workload
        assert _for(budget, "b-7b89f5d69-x92kl") is not None and _for(budget, "c-7b89f5d69-x92kl") is not None
        assert _for(budget, "d-7b89f5d69-x92kl") is None

        slow = InvestigationBudget()
        _for(slow, "a-7b89f5d69-x92kl").seconds = 61.0
        assert _for(slow, "b-7b89f5d69-x92kl") is None

        monkeypatch.setattr(investigation_evidence, "is_investigation_enabled", lambda org_id: False)
        assert _for(InvestigationBudget(), "a-7b89f5d69-x92kl") is None


@pytest.fixture
def investigate_on(monkeypatch):
    """The test organization with a model and the investigation on, without changing the saved settings."""
    monkeypatch.setattr("app.services.ai_gateway._resolve_ai_config", lambda org_id=None: dict(CONFIG))


def test_the_setting_is_off_until_an_admin_turns_it_on():
    org = f"org-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        ensure_orgs(db, org)
    settings = {"enabled": True, "provider": "groq", "api_key": "gsk-test-123456789", "model_name": "m", "org_id": org}
    assert update_ai_config(**settings)["investigate"] is False
    assert is_investigation_enabled(org_id=org) is False
    assert update_ai_config(**settings, investigate=True)["investigate"] is True
    assert update_ai_config(**settings)["investigate"] is True  # a page that doesn't send it leaves it as it is
    assert is_investigation_enabled(org_id=org) is True
    update_ai_config(**{**settings, "enabled": False})
    assert is_investigation_enabled(org_id=org) is False


def test_saving_the_setting_through_the_api_is_audited(monkeypatch):
    saved = {}

    def _save(**kwargs):
        saved.update(kwargs)
        return {"provider": "groq", "model_name": "m-audit", "investigate": kwargs["investigate"]}

    monkeypatch.setattr("app.services.ai_gateway.update_ai_config", _save)
    res = client.post("/api/v1/settings/ai-config", json={"provider": "groq", "model_name": "m-audit", "investigate": True})
    assert res.status_code == 200 and saved["investigate"] is True
    with SessionLocal() as db:
        entries = db.query(AuditLogDB).filter_by(action="SETTINGS_AI_CONFIG_UPDATE", target="groq:m-audit").all()
        assert entries and all("investigate=True" in e.details for e in entries)


def test_from_the_job_to_the_issue_card(cluster, investigate_on):
    issue = {"pod_name": POD, "namespace": NS, "status": "CrashLoopBackOff", "restart_count": 2, "message": "back-off"}
    fake, sent = _chat_client(
        _call_message(), _call_message("get_workload", json.dumps({"namespace": NS, "name": "orders-db"}), "call_2"),
        {"content": json.dumps({**ANSWER, "kubectl_fix_cmd": "kubectl delete ns shop"})})
    with patch("app.services.ai_gateway.httpx.AsyncClient", return_value=fake):
        job = asyncio.run(process_analysis_job({"cluster_id": cluster["id"], "cluster_name": "c", "org_id": cluster["org"], "issues": [issue]}))
    assert job["diagnosed_count"] == 1 and len(sent) == 3
    checks = ["Other failing pods in the cluster: 2 found", "State of shop/orders-db: 1 pod, 1 failing"]
    detail = client.get(f"/api/v1/clusters/{cluster['id']}").json()
    shown = next(i for i in detail["issues"] if i["pod_name"] == POD)
    assert shown["ai_checks"] == checks and shown["root_cause"] == ANSWER["root_cause"]
    # The fix is still the planner's.
    assert "delete ns" not in (shown["kubectl_fix_cmd"] or "")
    with SessionLocal() as db:
        event = db.query(IncidentEventDB).filter_by(cluster_id=cluster["id"], event_type="DIAGNOSED").one()
        assert event.details.endswith(", looked up: " + "; ".join(checks))


def test_the_next_push_keeps_what_was_checked_and_an_agent_cant_write_it(cluster):
    set_cached_diagnosis(cluster["id"], POD, "CrashLoopBackOff", 2, {**ANSWER, "ai_provider": "m", "checks": ["Nodes: 1 of 2 ready"]}, NS)
    issues = [{"pod_name": name, "namespace": NS, "status": "CrashLoopBackOff", "restart_count": 2, "ai_checks": ["made up"]}
              for name in (POD, "cart-7d6c5b4a3-p0o9i")]
    res = client.post("/api/v1/telemetry/push", headers={"X-Zelqora-Agent-Token": cluster["token"]},
                      json={"cluster_id": cluster["id"], "cluster_name": "c", "problematic_pods_count": 2, "issues": issues})
    assert res.status_code == 200, res.text
    with SessionLocal() as db:
        stored = json.loads(db.get(ClusterDB, cluster["id"]).raw_telemetry_json)["issues"]
    assert [i["ai_checks"] for i in stored] == [["Nodes: 1 of 2 ready"], None]


def test_the_on_demand_scan_investigates_too(cluster, investigate_on):
    seen = []

    async def _fake(**kwargs):
        seen.append(kwargs["lookups"])
        return {**ANSWER, "ai_provider": "m", "checks": ["Nodes: 1 of 2 ready"]}

    with patch("app.services.remediation_service.call_custom_ai_copilot", _fake):
        scan = client.post(f"/api/v1/clusters/{cluster['id']}/ai-scan?auto_heal=false").json()
    assert len(seen) == 3 and all(isinstance(lk, Lookups) for lk in seen)
    assert scan["diagnoses"][0]["ai_checks"] == ["Nodes: 1 of 2 ready"]


# --- The diagnosis cache -------------------------------------------------------------------------------------------


def test_a_change_forgets_the_cached_diagnosis_of_that_workload_in_that_namespace_only():
    """The keys have carried the namespace since item 26; the invalidation still looked for keys without it, so a
    diagnosis made before a change was shown until the pod's status or restart count moved on."""
    _DIAGNOSIS_CACHE.clear()
    for namespace, pod in (("shop", POD), ("staging", POD), ("shop", "checkout-cache-0")):
        set_cached_diagnosis("c-cache", pod, "CrashLoopBackOff", 2, {"root_cause": "old"}, namespace)
    _invalidate_diagnosis_cache_for_workload("c-cache", "checkout", "shop")
    left = sorted(_DIAGNOSIS_CACHE)
    _DIAGNOSIS_CACHE.clear()
    assert left == ["c-cache:shop/checkout-cache-0:CrashLoopBackOff:1", f"c-cache:staging/{POD}:CrashLoopBackOff:1"]


# --- The evaluation ------------------------------------------------------------------------------------------------

CASES = ai_eval.load_cases(ai_eval.INVESTIGATION_CASES_PATH)


def _names_the_cause(case, text):
    return all(ai_eval._mentions(text, group) for group in case["expect"]["root_cause_mentions"])


def test_the_investigation_set_needs_lookups():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)) >= 8
    needs_lookup = [c for c in CASES if not _names_the_cause(c, json.dumps(c["incident"]))]
    assert 6 <= len(needs_lookup) < len(CASES)
    assert any(c["expect"].get("root_cause_must_not_mention") for c in needs_lookup)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_the_investigation_cases_are_well_formed(case):
    incident, expect = case["incident"], case["expect"]
    assert diagnose_pod_issue(**incident)["fix_plan"]["kind"] == expect["planner_kind"]
    assert expect["actions"] is None or set(expect["actions"]) <= set(LLM_ACTIONS)
    source = ai_eval.CaseEvidence(case)
    lookups = Lookups(source, incident["namespace"], incident["pod_name"], max_lookups=100)
    found = [json.dumps(incident)]

    async def _look_at_everything():
        for tool in lookups.tools:
            for other in source.telemetry["issues"] + source.telemetry.get("deployments", []):
                arguments = {"namespace": other["namespace"], "pod_name": other.get("pod_name", "-"),
                             "name": other.get("name") or other["pod_name"], "hours": 24, "minutes": 60}
                found.append(await lookups.run(tool.name, arguments))

    asyncio.run(_look_at_everything())
    text = "\n".join(found)
    assert "This lookup failed" not in text
    if "usage" in case["evidence"]:  # a trend is numbers: the words for it are the model's
        assert "182, 224, 271" in text
    else:
        assert all(ai_eval._mentions(text, group) for group in expect["root_cause_mentions"])


def _results(causes, investigated=True):
    return [{"id": str(i), "cause": cause, "investigated": investigated, "checks": []} for i, cause in enumerate(causes)]


@pytest.mark.parametrize("with_lookups, one_shot, investigated, passed", [
    ([True, True], [True, False], True, True),
    ([True, False], [True, False], True, False),
    ([True, True], [True, False], False, False),
])
def test_the_investigation_must_beat_the_one_shot_diagnosis(with_lookups, one_shot, investigated, passed):
    investigation, baseline = _results(with_lookups, investigated), _results(one_shot)
    comparison = ai_eval.compare(investigation, baseline)
    assert comparison["passed"] is passed
    report = ai_eval.comparison_markdown(comparison, investigation, baseline)
    assert ("PASS" if passed else "FAIL") in report and "| 1 |" in report


def test_the_evaluation_offers_the_cases_evidence_to_the_production_call():
    offered = []

    async def _fake(**kwargs):
        offered.append((kwargs["config"]["investigate"], kwargs.get("lookups")))
        return {**ANSWER, "investigated": kwargs["config"]["investigate"]}

    case = CASES[0]
    asyncio.run(ai_eval.evaluate([case], CONFIG, call=_fake))
    results = asyncio.run(ai_eval.evaluate([case], CONFIG, call=_fake, investigate=True))
    assert offered[0] == (False, None) and offered[1][0] is True
    assert "orders-db-0" in asyncio.run(offered[1][1].run("list_failing_pods", {}))
    assert results[0]["cause"] is True and results[0]["investigated"] is True
