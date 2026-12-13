"""Issue #75, item 30: fixes from the review of what was merged after item 28.

The agent's Trivy Operator read is tested with the rest of that reader in test_v4_item13b_trivy_operator.py.
"""

import asyncio
import json
import math
from contextlib import asynccontextmanager

import pytest

from app.services import ai_gateway
from app.services.ai_providers import get_provider
from app.services.security_audit import run_cluster_security_audit, score_findings, security_grade

GOOD_ANSWER = {
    "root_cause": "The JVM ran out of heap: java.lang.OutOfMemoryError",
    "action_type": "scale_memory",
    "severity": "CRITICAL",
    "confidence_score": 90,
}
TEMPERATURE_REFUSED = {
    "error": {
        "message": "Unsupported value: 'temperature' does not support 0.1 with this model. Only the default (1) value is supported.",
        "type": "invalid_request_error",
        "param": "temperature",
        "code": "unsupported_value",
    }
}


class _Resp:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body
        self.text = json.dumps(body)

    def json(self):
        return self._body


def _answer(content):
    return _Resp(200, {"choices": [{"message": {"role": "assistant", "content": content}}]})


def _fake_provider(monkeypatch, respond):
    """Routes the gateway's HTTP calls to `respond(payload)`; returns the payloads sent and the client options."""
    sent, opened = [], []

    class _Client:
        async def post(self, url, headers=None, json=None):
            sent.append(dict(json))
            return respond(json)

    @asynccontextmanager
    async def fake_http(url, **kwargs):
        opened.append(kwargs)
        yield _Client()

    monkeypatch.setattr(ai_gateway, "validate_outbound_url", lambda url, **kw: url)
    monkeypatch.setattr(ai_gateway, "safe_async_http_client", fake_http)
    return sent, opened


def _reasoning_model(payload):
    """An OpenAI reasoning model (GPT-5, o-series): only the default temperature, and no `max_tokens`."""
    if "temperature" in payload:
        return _Resp(400, TEMPERATURE_REFUSED)
    if "max_tokens" in payload:
        return _Resp(400, {"error": {"message": "Unsupported parameter: 'max_tokens'.", "param": "max_tokens"}})
    return _answer(json.dumps(GOOD_ANSWER))


OPENAI_CFG = {"enabled": True, "provider": "openai", "base_url": "https://api.openai.com/v1", "api_key": "sk-test",
              "model_name": "gpt-5"}
GROQ_CFG = {"enabled": True, "provider": "groq", "base_url": "https://api.groq.com/openai/v1", "api_key": "gsk-test",
            "model_name": "openai/gpt-oss-120b"}


def _diagnose(cfg):
    return asyncio.run(
        ai_gateway.call_custom_ai_copilot(pod_name="api-1", namespace="prod", status="OOMKilled", config=dict(cfg))
    )


# --- OpenAI's reasoning models -------------------------------------------------------------------------------------


def test_a_reasoning_model_diagnoses_after_the_temperature_is_dropped(monkeypatch):
    sent, opened = _fake_provider(monkeypatch, _reasoning_model)
    diag = _diagnose(OPENAI_CFG)
    assert diag is not None and diag["action_type"] == "scale_memory"
    assert sent[0]["temperature"] == 0.1 and "temperature" not in sent[1]
    assert len(sent) == 2
    # It thinks before it answers: more time than the 6 seconds a fast provider gets.
    assert opened[0]["timeout"] == 30.0


def test_a_model_that_takes_the_temperature_is_asked_once_with_it(monkeypatch):
    sent, opened = _fake_provider(monkeypatch, lambda payload: _answer(json.dumps(GOOD_ANSWER)))
    assert _diagnose(GROQ_CFG) is not None
    assert len(sent) == 1 and sent[0]["temperature"] == 0.1
    assert opened[0]["timeout"] == 6.0


def test_another_bad_request_is_not_retried(monkeypatch):
    sent, _ = _fake_provider(monkeypatch, lambda payload: _Resp(400, {"error": {"message": "bad messages", "param": "messages"}}))
    assert _diagnose(OPENAI_CFG) is None
    assert len(sent) == 1


def test_the_key_test_passes_for_a_reasoning_model(monkeypatch):
    sent, opened = _fake_provider(monkeypatch, lambda payload: _reasoning_model(payload) if payload.get("temperature") is not None
                                  or "max_tokens" in payload else _answer(""))
    result = asyncio.run(
        ai_gateway.verify_ai_connection(api_key="sk-test", base_url="https://api.openai.com/v1", model_name="gpt-5",
                                        provider="openai")
    )
    assert result["success"] is True
    assert "max_tokens" not in sent[-1] and sent[-1]["max_completion_tokens"] == 256
    assert opened[0]["timeout"] == 30.0


@pytest.mark.parametrize("provider, field", [("openai", "max_completion_tokens"), ("azure_openai", "max_completion_tokens"),
                                             ("groq", "max_tokens"), ("ollama", "max_tokens"),
                                             ("openai_compatible", "max_tokens")])
def test_the_token_limit_has_the_name_the_providers_models_accept(provider, field):
    payload = ai_gateway._chat_payload(get_provider(provider), "m", [], temperature=0.2, max_tokens=900)
    assert payload[field] == 900
    assert len({"max_tokens", "max_completion_tokens"} & set(payload)) == 1


def test_an_empty_chat_answer_falls_back_to_the_built_in_copilot(monkeypatch):
    # A reasoning model can spend its whole token limit thinking and answer nothing.
    _fake_provider(monkeypatch, lambda payload: _answer(""))
    monkeypatch.setattr(ai_gateway, "_resolve_ai_config", lambda org_id=None: dict(OPENAI_CFG))
    reply = asyncio.run(ai_gateway.call_copilot_chat([{"role": "user", "content": "why is api failing?"}]))
    assert reply["provider"] == "Built-in SRE Reasoning Engine"
    assert reply["content"].strip()


def test_a_chat_answer_from_a_reasoning_model_is_returned(monkeypatch):
    sent, _ = _fake_provider(monkeypatch, lambda payload: _Resp(400, TEMPERATURE_REFUSED) if "temperature" in payload
                             else _answer("The pod ran out of memory."))
    monkeypatch.setattr(ai_gateway, "_resolve_ai_config", lambda org_id=None: dict(OPENAI_CFG))
    reply = asyncio.run(ai_gateway.call_copilot_chat([{"role": "user", "content": "why is api failing?"}]))
    assert reply["content"] == "The pod ran out of memory."
    assert sent[-1]["max_completion_tokens"] == 4096


# --- The security score --------------------------------------------------------------------------------------------


def _finding(check_id, severity, standard="Pod Security Standards (Baseline)", category=None):
    return {"check_id": check_id, "severity": severity, "standard": standard, "category": category or check_id}


def test_a_check_repeated_on_many_pods_counts_once_with_its_breadth():
    one = score_findings([_finding("ZQ-RESOURCE-LIMITS", "MEDIUM")])[0]
    hundred = score_findings([_finding("ZQ-RESOURCE-LIMITS", "MEDIUM")] * 100)
    assert one == round(100 * math.exp(-2 / 100)) == 98
    # x3 for a hundred resources, not x100.
    assert hundred[0] == round(100 * math.exp(-6 / 100)) == 94
    assert hundred[1] == [{"check_id": "ZQ-RESOURCE-LIMITS", "standard": "Pod Security Standards (Baseline)",
                           "title": "ZQ-RESOURCE-LIMITS", "severity": "MEDIUM", "affected": 100, "penalty": 6.0}]


def test_a_typical_cluster_no_longer_sits_at_the_floor():
    # Before: 50 medium findings scored 20 (C), as did any worse cluster.
    findings = (
        [_finding("PSS-RUN-AS-NON-ROOT", "MEDIUM")] * 40
        + [_finding("ZQ-RESOURCE-LIMITS", "MEDIUM")] * 30
        + [_finding("PSS-PRIVILEGED", "CRITICAL")] * 2
    )
    score, breakdown = score_findings(findings)
    assert 60 <= score < 80
    assert breakdown[0]["check_id"] == "PSS-PRIVILEGED"
    # A worse cluster scores lower; fixing a check scores higher.
    assert score_findings(findings + [_finding("PSS-HOST-NET", "CRITICAL")])[0] < score
    assert score_findings([f for f in findings if f["check_id"] != "PSS-PRIVILEGED"])[0] > score


def test_the_same_check_id_under_another_standard_is_another_check():
    score, breakdown = score_findings([_finding("X", "HIGH", standard="A"), _finding("X", "HIGH", standard="B")])
    assert len(breakdown) == 2 and score == round(100 * math.exp(-10 / 100))


def test_a_check_counts_at_its_worst_severity():
    _, breakdown = score_findings([_finding("X", "LOW"), _finding("X", "HIGH")])
    assert breakdown[0]["severity"] == "HIGH" and breakdown[0]["affected"] == 2


def test_the_score_never_drops_below_zero_and_the_breakdown_is_capped():
    findings = [_finding(f"C{i}", "CRITICAL") for i in range(300)]
    score, breakdown = score_findings(findings)
    assert score == 0 and len(breakdown) == 20


@pytest.mark.parametrize("score, grade", [(100, "A"), (90, "A"), (89, "B"), (80, "B"), (79, "C"), (70, "C"), (69, "D"),
                                          (60, "D"), (59, "F"), (0, "F")])
def test_grades_follow_the_usual_scale(score, grade):
    assert security_grade(score) == grade


def test_an_empty_fleet_scores_100_with_no_breakdown():
    audit = run_cluster_security_audit([])
    assert (audit["security_score"], audit["security_grade"], audit["score_breakdown"]) == (100, "A", [])
