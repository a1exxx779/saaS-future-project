import asyncio
import json
import logging
import time
from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from app.agent.push_agent import infer_deployment_name
from app.core.egress import safe_async_http_client, validate_outbound_url
from app.core.observability import metrics_registry
from app.db.models import (
    get_persisted_setting_raw,
    load_org_setting,
    load_persisted_setting_with_raw,
    save_org_setting,
    save_persisted_setting,
    sync_persisted_setting,
)
from app.services import ai_investigation
from app.services.ai_diagnosis import (
    DIAGNOSIS_JSON_SCHEMA,
    SYSTEM_PROMPT,
    build_user_prompt,
    diagnosis_from_llm,
    parse_llm_diagnosis,
)
from app.services.ai_investigation import INVESTIGATION_PROMPT, Lookups, ToolCall, ToolSpec, Turn, investigate
from app.services.ai_providers import (
    ANTHROPIC_API,
    ClaudeConversation,
    ProviderHTTPError,
    ProviderSpec,
    claude_complete,
    claude_messages,
    claude_models,
    get_provider,
    infer_provider,
    openai_style_headers,
    resolve_base_url,
    stored_provider,
)
from app.services.fix_planner import plan_fix

logger = logging.getLogger("ai_gateway")

# Enterprise AI gateway configuration (backed by SystemSettingDB + O(1) in-memory cache)
_DEFAULT_AI_CONFIG: Dict[str, Any] = {
    "enabled": False,
    "provider": "groq",
    "base_url": "https://api.groq.com/openai/v1",
    "api_key": "",
    "model_name": "openai/gpt-oss-120b",
    "auto_heal": True,
    # The AI investigation (v4 item 21): more requests to the customer's provider per diagnosis, so it is opt-in.
    "investigate": False,
}
_AI_CONFIG: Dict[str, Any]
_LAST_SYNCED_AI_JSON: Optional[str]
_AI_CONFIG, _LAST_SYNCED_AI_JSON = load_persisted_setting_with_raw("ai_config", _DEFAULT_AI_CONFIG)


def _sync_ai_config_from_db() -> None:
    global _LAST_SYNCED_AI_JSON
    _LAST_SYNCED_AI_JSON = sync_persisted_setting("ai_config", _DEFAULT_AI_CONFIG, _AI_CONFIG, _LAST_SYNCED_AI_JSON)


def infer_action_type_from_issue(
    status: str = "",
    last_reason: Optional[str] = None,
    message: Optional[str] = None,
    kubectl_fix_cmd: Optional[str] = None,
) -> str:
    """Deterministically maps a Kubernetes failure signature or kubectl fix command to an agent action_type."""
    cmd_lower = (kubectl_fix_cmd or "").lower()
    if "set resources" in cmd_lower or "limits=memory" in cmd_lower:
        return "scale_memory"
    if "rollout undo" in cmd_lower:
        return "rollback"
    if "finalizers" in cmd_lower:
        return "clear_finalizers"
    if "coredns" in cmd_lower:
        return "coredns_reload"
    if "delete pod" in cmd_lower:
        return "delete"

    st = (status or "").strip()
    lr = str(last_reason or "")
    msg = str(message or "")
    if st in ["OOMKilled"] or "137" in lr or "OOM" in msg:
        return "scale_memory"
    if st in ["ImagePullBackOff", "ErrImagePull", "InvalidImageName"]:
        return "rollback"
    if st in ["Terminating"] or "finalizer" in msg.lower():
        return "clear_finalizers"
    return "restart"


def _resolve_ai_config(org_id: Optional[str] = None) -> Dict[str, Any]:
    """Resolves the effective AI config for an organization without leaking keys across tenants."""
    clean_org = (org_id or "").strip()
    if clean_org and clean_org != "org-default":
        org_cfg = load_org_setting(clean_org, "ai_config", _DEFAULT_AI_CONFIG)
        if org_cfg is not None:
            return org_cfg
        return dict(_DEFAULT_AI_CONFIG)
    _sync_ai_config_from_db()
    if clean_org == "org-default":
        org_cfg = load_org_setting("org-default", "ai_config", _DEFAULT_AI_CONFIG)
        if org_cfg is not None and not _AI_CONFIG.get("enabled"):
            return org_cfg
    return _AI_CONFIG


def is_custom_ai_ready(config: Optional[Dict[str, Any]] = None, org_id: Optional[str] = None) -> bool:
    """Returns True when custom AI copilot is enabled with an API key or configured in air-gapped Ollama mode."""
    cfg = config if config is not None else _resolve_ai_config(org_id)
    if not cfg.get("enabled"):
        return False
    if stored_provider(cfg.get("provider")).local:
        return bool((cfg.get("base_url") or "").strip())
    return bool((cfg.get("api_key") or "").strip())


def is_investigation_enabled(config: Optional[Dict[str, Any]] = None, org_id: Optional[str] = None) -> bool:
    """True when the organization's model may look evidence up before it answers (off unless an admin turned it on)."""
    cfg = config if config is not None else _resolve_ai_config(org_id)
    return bool(cfg.get("investigate")) and is_custom_ai_ready(config=cfg)


def get_ai_config(org_id: Optional[str] = None) -> Dict[str, Any]:
    """Returns the current enterprise AI configuration (with masked API key) scoped to org_id."""
    cfg = _resolve_ai_config(org_id)
    masked_key = ""
    if cfg.get("api_key"):
        key = cfg["api_key"]
        masked_key = f"{key[:7]}...{key[-4:]}" if len(key) > 11 else "••••••••"
    is_ollama = (cfg.get("provider") or "").strip().lower() == "ollama"
    return {
        "enabled": cfg["enabled"],
        "provider": cfg["provider"],
        "base_url": cfg["base_url"],
        "api_key_configured": bool(cfg.get("api_key")) or is_ollama,
        "ready": is_custom_ai_ready(config=cfg),
        "ollama_local_mode": is_ollama,
        "masked_api_key": masked_key,
        "model_name": cfg["model_name"],
        "auto_heal": cfg.get("auto_heal", True),
        "investigate": bool(cfg.get("investigate", False)),
    }


def update_ai_config(
    enabled: bool,
    provider: str = "groq",
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    model_name: Optional[str] = None,
    auto_heal: Optional[bool] = None,
    org_id: Optional[str] = None,
    investigate: Optional[bool] = None,
) -> Dict[str, Any]:
    """Updates and persists the enterprise AI gateway settings with SSRF & tenant isolation defenses.

    Raises ValueError for an unknown provider, a URL the provider can't use, or a missing model name. Without a base
    URL or model the provider's own are used (Claude always uses `ANTHROPIC_BASE_URL`).
    """
    from urllib.parse import urlparse

    spec = get_provider(provider or "groq")
    clean_provider = spec.id
    new_base = resolve_base_url(spec, base_url)
    validate_outbound_url(new_base, allow_local_ollama=spec.local)
    new_model = (model_name or "").strip() or spec.default_model
    if not new_model:
        raise ValueError(f"{spec.label} needs a model name.")

    if org_id:
        loaded_org_cfg = load_org_setting(org_id, "ai_config", _DEFAULT_AI_CONFIG)
        if loaded_org_cfg is not None:
            target_cfg = dict(loaded_org_cfg)
        elif org_id == "org-default":
            target_cfg = dict(_AI_CONFIG)
        else:
            target_cfg = dict(_DEFAULT_AI_CONFIG)
    else:
        target_cfg = _AI_CONFIG

    old_base = target_cfg.get("base_url", "")
    has_new_api_key = bool(
        api_key is not None
        and api_key.strip() != ""
        and "..." not in api_key
        and "••" not in api_key
        and "****" not in api_key
    )

    # SSRF Protection: If base_url domain changes, require explicit new API key re-entry
    if old_base and new_base != old_base:
        if urlparse(old_base).netloc.lower() != urlparse(new_base).netloc.lower():
            if not has_new_api_key:
                logger.warning(
                    f"SSRF Guard: AI base_url target changed from '{old_base}' to '{new_base}' without a new API key. "
                    "Clearing existing API key to prevent credential exfiltration."
                )
                target_cfg["api_key"] = ""

    target_cfg["enabled"] = enabled
    target_cfg["provider"] = clean_provider
    target_cfg["base_url"] = new_base
    if has_new_api_key and api_key is not None:
        target_cfg["api_key"] = api_key.strip()
    target_cfg["model_name"] = new_model
    if auto_heal is not None:
        target_cfg["auto_heal"] = bool(auto_heal)
    if investigate is not None:
        target_cfg["investigate"] = bool(investigate)

    global _LAST_SYNCED_AI_JSON
    if org_id:
        save_org_setting(org_id, "ai_config", target_cfg)
        if org_id == "org-default":
            _AI_CONFIG.update(target_cfg)
            saved_default = save_persisted_setting("ai_config", _AI_CONFIG)
            if isinstance(saved_default, str):
                _LAST_SYNCED_AI_JSON = saved_default
        return get_ai_config(org_id=org_id)

    saved_raw = save_persisted_setting("ai_config", _AI_CONFIG)
    if isinstance(saved_raw, str):
        _LAST_SYNCED_AI_JSON = saved_raw
    else:
        _LAST_SYNCED_AI_JSON = get_persisted_setting_raw("ai_config")
    return get_ai_config()


async def fetch_available_models(
    api_key: Optional[str] = "",
    base_url: str = "https://api.groq.com/openai/v1",
    provider: str = "groq",
) -> Dict[str, Any]:
    """Dynamically queries the AI provider's /models endpoint to list all available active models."""
    spec = stored_provider(provider or "groq")
    if spec.api == ANTHROPIC_API:
        return await _fetch_claude_models(spec, api_key)
    cleaned_base = (base_url or spec.base_url).rstrip("/")
    validate_outbound_url(cleaned_base, allow_local_ollama=spec.local)
    endpoint = f"{cleaned_base}/models"

    headers = openai_style_headers(spec, api_key)

    try:
        async with safe_async_http_client(
            endpoint,
            timeout=8.0,
            allow_local_ollama=spec.local,
            client_cls=httpx.AsyncClient,
        ) as client:
            resp = await client.get(endpoint, headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                raw_models = data.get("data", [])
                model_ids: List[str] = []

                for m in raw_models:
                    m_id = m.get("id") if isinstance(m, dict) else str(m)
                    if m_id and not any(skip in m_id.lower() for skip in ["whisper", "guard", "embedding", "embed", "tts", "moderation"]):
                        model_ids.append(m_id)

                model_ids.sort()

                # Prioritize top chat models
                priority_order = ["gpt-oss", "qwen", "compound", "llama", "gpt-4", "claude", "mistral", "deepseek"]
                sorted_models = sorted(
                    model_ids,
                    key=lambda mid: next((i for i, p in enumerate(priority_order) if p in mid.lower()), 99)
                )

                return {
                    "success": True,
                    "provider": provider,
                    "models": sorted_models,
                    "total_models": len(sorted_models),
                    "recommended_model": sorted_models[0] if sorted_models else "openai/gpt-oss-120b",
                }
            else:
                return {
                    "success": False,
                    "status_code": resp.status_code,
                    "models": _get_fallback_models_for_provider(provider),
                    "message": f"Provider returned HTTP {resp.status_code}: {resp.text[:120]}",
                }
    except Exception as ex:
        return {
            "success": False,
            "models": _get_fallback_models_for_provider(provider),
            "message": f"Failed to fetch live models: {str(ex)}",
        }


def _get_fallback_models_for_provider(provider: str) -> List[str]:
    """Returns curated fallback models by provider if /models is unreachable."""
    return list(stored_provider(provider).fallback_models)


# OpenAI's reasoning models think before they answer, and that thinking counts against the token limit: providers
# that serve them get more time and room (`ProviderSpec.reasoning_models`).
_REASONING_TIMEOUT = 30.0


def _chat_payload(
    spec: ProviderSpec, model: str, messages: List[Dict[str, Any]], *, temperature: float, max_tokens: Optional[int] = None
) -> Dict[str, Any]:
    """An OpenAI-style chat completion request, with the token limit under the name the provider's models accept."""
    payload: Dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
    if max_tokens is not None:
        payload["max_completion_tokens" if spec.reasoning_models else "max_tokens"] = max_tokens
    return payload


def _refused_temperature(resp: httpx.Response) -> bool:
    """True when the provider answered 400 because the model accepts only the default temperature."""
    if resp.status_code != 400:
        return False
    try:
        error = (resp.json() or {}).get("error")
    except (ValueError, AttributeError):
        return False
    if not isinstance(error, dict):
        return False
    return error.get("param") == "temperature" or "temperature" in str(error.get("message") or "").lower()


async def _post_chat(
    client: httpx.AsyncClient, endpoint: str, headers: Dict[str, str], payload: Dict[str, Any]
) -> httpx.Response:
    """Sends a chat completion; a model that accepts only the default temperature (the reasoning models) is asked
    again without one, and `payload` keeps it out of any retry."""
    resp = await client.post(endpoint, headers=headers, json=payload)
    if "temperature" in payload and _refused_temperature(resp):
        payload.pop("temperature")
        resp = await client.post(endpoint, headers=headers, json=payload)
    return resp


def _reply_text(resp: httpx.Response) -> str:
    """The answer of a chat completion; empty when the model used its whole token limit thinking."""
    return str(resp.json()["choices"][0]["message"].get("content") or "").strip()


async def _fetch_claude_models(spec: ProviderSpec, api_key: Optional[str]) -> Dict[str, Any]:
    """The Claude models the key can use, the provider's default first (a 404 recovery picks the first)."""
    try:
        model_ids = await claude_models(api_key or "")
    except ProviderHTTPError as exc:
        return {
            "success": False,
            "status_code": exc.status_code,
            "models": list(spec.fallback_models),
            "message": f"Provider returned HTTP {exc.status_code}.",
        }
    except Exception as ex:
        return {
            "success": False,
            "models": list(spec.fallback_models),
            "message": f"Failed to fetch live models: {str(ex)}",
        }
    if spec.default_model in model_ids:
        model_ids = [spec.default_model] + [m for m in model_ids if m != spec.default_model]
    return {
        "success": True,
        "provider": spec.id,
        "models": model_ids,
        "total_models": len(model_ids),
        "recommended_model": model_ids[0] if model_ids else spec.default_model,
    }


async def verify_ai_connection(
    api_key: Optional[str] = "",
    base_url: str = "https://api.groq.com/openai/v1",
    model_name: str = "openai/gpt-oss-120b",
    provider: Optional[str] = None,
) -> Dict[str, Any]:
    """Tests connectivity and latency to the customer's private LLM endpoint with automatic model fallback.

    Without a provider it is taken from the base URL.
    """
    from urllib.parse import urlparse

    spec = get_provider(provider or infer_provider(base_url))
    if spec.api == ANTHROPIC_API:
        return await _verify_claude(spec, api_key or "", model_name or spec.default_model)
    clean_provider = spec.id
    cleaned_base = (base_url or spec.base_url or "https://api.groq.com/openai/v1").rstrip("/")
    parsed_base = urlparse(cleaned_base)
    is_local_ollama_port = (
        parsed_base.port == 11434
        and (parsed_base.hostname or "").lower() in ("localhost", "127.0.0.1", "::1")
    )
    validate_outbound_url(cleaned_base, allow_local_ollama=(spec.local or is_local_ollama_port))
    endpoint = f"{cleaned_base}/chat/completions"

    headers = openai_style_headers(spec, api_key)

    target_model = model_name or "openai/gpt-oss-120b"
    payload = _chat_payload(
        spec,
        target_model,
        [
            {"role": "system", "content": "You are ZELQORA Fleet Intelligence Copilot. Respond with 'PONG' to verify connection."},
            {"role": "user", "content": "PING"},
        ],
        temperature=0.0,
        # Only the status is checked; a reasoning model needs room to think before it answers at all.
        max_tokens=256 if spec.reasoning_models else 10,
    )

    start_t = time.perf_counter()
    try:
        async with safe_async_http_client(
            endpoint,
            timeout=_REASONING_TIMEOUT if spec.reasoning_models else 10.0,
            allow_local_ollama=(spec.local or is_local_ollama_port),
            client_cls=httpx.AsyncClient,
        ) as client:
            resp = await _post_chat(client, endpoint, headers, payload)
            elapsed_ms = round((time.perf_counter() - start_t) * 1000, 1)

            if resp.status_code == 200:
                return {
                    "success": True,
                    "latency_ms": elapsed_ms,
                    "model": target_model,
                    "message": f"Successfully verified connection to {target_model} ({elapsed_ms}ms latency).",
                }
            elif resp.status_code == 404:
                # Model was deprecated or not found -> Auto-discover active models
                models_info = await fetch_available_models(
                    api_key,
                    cleaned_base,
                    provider="ollama" if is_local_ollama_port else clean_provider,
                )
                available = models_info.get("models", [])
                if available:
                    rec = available[0]
                    # Attempt verification with recommended active model
                    payload["model"] = rec
                    retry_resp = await _post_chat(client, endpoint, headers, payload)
                    retry_ms = round((time.perf_counter() - start_t) * 1000, 1)
                    if retry_resp.status_code == 200:
                        return {
                            "success": True,
                            "latency_ms": retry_ms,
                            "model": rec,
                            "auto_switched": True,
                            "message": f"Model '{target_model}' was deprecated. Auto-switched to active model '{rec}' ({retry_ms}ms latency).",
                            "available_models": available,
                        }
                return {
                    "success": False,
                    "status_code": 404,
                    "latency_ms": elapsed_ms,
                    "available_models": available,
                    "message": f"Model '{target_model}' not found. Available models: {', '.join(available[:4])}",
                }
            else:
                return {
                    "success": False,
                    "status_code": resp.status_code,
                    "latency_ms": elapsed_ms,
                    "message": f"AI provider returned HTTP {resp.status_code}: {resp.text[:150]}",
                }
    except Exception as ex:
        elapsed_ms = round((time.perf_counter() - start_t) * 1000, 1)
        return {
            "success": False,
            "latency_ms": elapsed_ms,
            "message": f"Connection failed: {str(ex)}",
        }


_CLAUDE_PING_SYSTEM = "You are ZELQORA Fleet Intelligence Copilot. Respond with 'PONG' to verify connection."
# Claude thinks before it answers (the newest models always do), so its calls get more time and room than the
# OpenAI-style ones; the requests ask for low effort to keep them short.
_CLAUDE_TIMEOUT = 20.0
_CLAUDE_DIAGNOSIS_MAX_TOKENS = 4096
_CLAUDE_CHAT_MAX_TOKENS = 4096


async def _verify_claude(spec: ProviderSpec, api_key: str, model: str) -> Dict[str, Any]:
    """verify_ai_connection for Claude: one short call; on an unknown model, the default or newest one."""
    ping = [{"role": "user", "content": "PING"}]
    start_t = time.perf_counter()

    def _ms() -> float:
        return round((time.perf_counter() - start_t) * 1000, 1)

    try:
        try:
            await claude_complete(api_key, model, _CLAUDE_PING_SYSTEM, ping, max_tokens=256, timeout=_CLAUDE_TIMEOUT)
            return {
                "success": True,
                "latency_ms": _ms(),
                "model": model,
                "message": f"Successfully verified connection to {model} ({_ms()}ms latency).",
            }
        except ProviderHTTPError as exc:
            if exc.status_code != 404:
                raise
        elapsed_ms = _ms()
        available = (await _fetch_claude_models(spec, api_key)).get("models", [])
        if available:
            rec = available[0]
            try:
                await claude_complete(api_key, rec, _CLAUDE_PING_SYSTEM, ping, max_tokens=256, timeout=_CLAUDE_TIMEOUT)
                return {
                    "success": True,
                    "latency_ms": _ms(),
                    "model": rec,
                    "auto_switched": True,
                    "message": f"Model '{model}' was not found. Auto-switched to active model '{rec}' ({_ms()}ms latency).",
                    "available_models": available,
                }
            except ProviderHTTPError:
                pass
        return {
            "success": False,
            "status_code": 404,
            "latency_ms": elapsed_ms,
            "available_models": available,
            "message": f"Model '{model}' not found. Available models: {', '.join(available[:4])}",
        }
    except ProviderHTTPError as exc:
        return {
            "success": False,
            "status_code": exc.status_code,
            "latency_ms": _ms(),
            "message": f"AI provider returned HTTP {exc.status_code}.",
        }
    except Exception as ex:
        return {"success": False, "latency_ms": _ms(), "message": f"Connection failed: {str(ex)}"}


def _validated_diagnosis(content: str, provider_name: str, namespace: str, pod_name: str) -> Optional[Dict[str, Any]]:
    diagnosis, problem = parse_llm_diagnosis(content)
    if diagnosis is None:
        # Not shown to users: the built-in diagnosis is used instead. The eval set measures how often this happens.
        logger.warning("Rejected the AI diagnosis from %s for %s/%s: %s", provider_name, namespace, pod_name, problem)
        metrics_registry.inc_error("ai_diagnosis_invalid")
        return None
    return diagnosis_from_llm(diagnosis, provider_name)


def _log_provider_status(status_code: int, namespace: str, pod_name: str) -> None:
    # Only the status: an error body can echo the prompt, which carries the workload's logs.
    # backend/scripts/ai_eval.py reads this message to stop on a refused key.
    logger.warning(
        "The AI provider answered HTTP %s for %s/%s; using the built-in diagnosis.", status_code, namespace, pod_name
    )


async def _claude_diagnosis(
    cfg: Dict[str, Any], spec: ProviderSpec, user_prompt: str, namespace: str, pod_name: str
) -> Optional[Dict[str, Any]]:
    """call_custom_ai_copilot for Claude: the answer is constrained to DIAGNOSIS_JSON_SCHEMA, then validated."""
    api_key = cfg.get("api_key") or ""
    model = cfg.get("model_name") or spec.default_model
    label = f"{spec.label} ({model})"
    prompt = [{"role": "user", "content": user_prompt}]

    async def _ask(model_id: str):
        return await claude_complete(
            api_key,
            model_id,
            SYSTEM_PROMPT,
            prompt,
            max_tokens=_CLAUDE_DIAGNOSIS_MAX_TOKENS,
            timeout=_CLAUDE_TIMEOUT,
            json_schema=DIAGNOSIS_JSON_SCHEMA,
        )

    try:
        try:
            reply = await _ask(model)
        except ProviderHTTPError as exc:
            if exc.status_code != 404:
                raise
            # The model was retired or misspelt: use the default or newest one for this call.
            available = (await _fetch_claude_models(spec, api_key)).get("models") or []
            if not available:
                raise
            model = available[0]
            label = f"{spec.label} ({model}) [Auto-Recovered]"
            reply = await _ask(model)
    except ProviderHTTPError as exc:
        _log_provider_status(exc.status_code, namespace, pod_name)
        return None
    except Exception as ex:
        logger.warning(f"Custom AI call tripped circuit breaker ({ex}), falling back to heuristic.")
        return None

    if reply.stop_reason == "refusal" or not reply.text.strip():
        logger.warning(
            "%s gave no diagnosis for %s/%s (stop reason %s); using the built-in diagnosis.",
            label,
            namespace,
            pod_name,
            reply.stop_reason,
        )
        return None
    return _validated_diagnosis(reply.text, label, namespace, pod_name)


async def _claude_chat(
    cfg: Dict[str, Any], spec: ProviderSpec, system_prompt: str, messages: List[Dict[str, str]]
) -> Optional[Dict[str, Any]]:
    """call_copilot_chat for Claude. None (the built-in copilot answers) when the call fails or Claude declines."""
    turns = claude_messages(messages[-10:])
    if not turns:
        return None
    model = cfg.get("model_name") or spec.default_model
    try:
        reply = await claude_complete(
            cfg.get("api_key") or "",
            model,
            system_prompt,
            turns,
            max_tokens=_CLAUDE_CHAT_MAX_TOKENS,
            timeout=_CLAUDE_TIMEOUT,
        )
    except ProviderHTTPError as exc:
        logger.warning(f"Custom AI chat returned HTTP {exc.status_code}, falling back to built-in copilot.")
        return None
    except Exception as ex:
        logger.warning(f"Custom AI chat error ({ex}), falling back to built-in copilot.")
        return None
    if reply.stop_reason == "refusal" or not reply.text.strip():
        logger.warning(f"Custom AI chat gave no answer (stop reason {reply.stop_reason}), falling back to built-in copilot.")
        return None
    return {
        "role": "assistant",
        "content": reply.text,
        "provider": f"{spec.label} ({model})",
        "model": model,
    }


class _UseOneShot(Exception):
    """The investigation gave no usable answer, but the provider works: the one-shot diagnosis is asked instead."""


# Statuses that are about the request rather than the key, the rate limit or the provider: a model without tool
# support, an unknown model (the one-shot diagnosis finds another), a history too long for the model.
_INVESTIGATION_UNSUPPORTED = {400, 404, 413, 422}
# Turns carry more text than the one-shot diagnosis, and the model thinks about what to look up.
_INVESTIGATION_TIMEOUT = 20.0

# OpenAI-style models answer through this tool. Some (gpt-oss on Groq) otherwise send the answer as a call to a tool
# that doesn't exist, or call one although `tool_choice` is "none", and the provider refuses the whole request. So the
# last turn offers only this tool instead of forbidding tools. An answer given as text is accepted too, and the server
# validates either one.
SUBMIT_DIAGNOSIS = ToolSpec(
    "submit_diagnosis",
    "Give your final answer. Call it once, on its own, when you know the cause or no lookups are left.",
    {
        **DIAGNOSIS_JSON_SCHEMA,
        # Models also write 0.9; a provider that checks arguments against the schema would refuse it as an integer.
        "properties": {**DIAGNOSIS_JSON_SCHEMA["properties"], "confidence_score": {"type": "number"}},
    },
)
_ANSWER_WITH_TOOL = (
    f"\nGive this object by calling the {SUBMIT_DIAGNOSIS.name} tool with these fields as its arguments, not as text."
)
_INVALID_CALL = f"That call was not valid. Call only the tools offered, and answer with {SUBMIT_DIAGNOSIS.name}."
_MAX_TRIES_PER_TURN = 6


def _failed_tool_call(resp: httpx.Response) -> bool:
    """True when the provider refused the model's own malformed call (Groq answers 400 `tool_use_failed`)."""
    if resp.status_code != 400:
        return False
    try:
        error = (resp.json() or {}).get("error")
    except (ValueError, AttributeError):
        return False
    return isinstance(error, dict) and error.get("code") == "tool_use_failed"


def _rate_limit_wait(resp: httpx.Response) -> Optional[float]:
    """How many seconds the provider asks to wait, or None when it isn't a rate limit or doesn't say."""
    if resp.status_code != 429:
        return None
    try:
        return max(0.0, float(resp.headers.get("retry-after") or ""))
    except (ValueError, TypeError):
        return None


class _ChatConversation:
    """An investigation over OpenAI-style chat completions (`ai_investigation.Conversation`)."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        headers: Dict[str, str],
        payload: Dict[str, Any],
        tools: Sequence[ToolSpec],
    ):
        self._client = client
        self._endpoint = endpoint
        self._headers = headers
        self._payload = payload
        self._messages: List[Dict[str, Any]] = payload["messages"]
        payload["tools"] = [
            {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
            for t in (*tools, SUBMIT_DIAGNOSIS)
        ]
        payload["tool_choice"] = "auto"

    async def _post(self) -> httpx.Response:
        """One turn's answer: a short rate limit is waited out, and a call the provider refused is tried once more."""
        waited, corrected = 0.0, False
        for _ in range(_MAX_TRIES_PER_TURN):
            resp = await _post_chat(self._client, self._endpoint, self._headers, self._payload)
            wait = _rate_limit_wait(resp)
            if wait is not None and waited + wait <= ai_investigation.MAX_RATE_LIMIT_WAIT_SECONDS:
                waited += wait
                await asyncio.sleep(wait)
            elif _failed_tool_call(resp) and not corrected:
                corrected = True
                self._messages.append({"role": "user", "content": _INVALID_CALL})
            else:
                break
        if resp.status_code != 200:
            raise ProviderHTTPError(resp.status_code)
        return resp

    async def ask(self, *, final: bool) -> Turn:
        if final:
            self._payload["tools"] = self._payload["tools"][-1:]  # SUBMIT_DIAGNOSIS
        resp = await self._post()
        message = resp.json()["choices"][0]["message"]
        content = str(message.get("content") or "")
        calls = [
            ToolCall(str(c.get("id") or ""), str((c.get("function") or {}).get("name") or ""), (c.get("function") or {}).get("arguments"))
            for c in (message.get("tool_calls") or [])
            if isinstance(c, dict)
        ]
        answer = next((call for call in calls if call.name == SUBMIT_DIAGNOSIS.name), None)
        if answer is not None:
            return Turn(text=answer.arguments if isinstance(answer.arguments, str) else json.dumps(answer.arguments))
        # Only these fields go back: providers refuse the others they send (Groq's `reasoning`).
        turn: Dict[str, Any] = {"role": "assistant", "content": content}
        if calls:
            turn["tool_calls"] = message["tool_calls"]
        self._messages.append(turn)
        return Turn(text=content.strip(), calls=calls)

    def add_results(self, results: Sequence[Tuple[ToolCall, str]]) -> None:
        self._messages.extend({"role": "tool", "tool_call_id": call.id, "content": text} for call, text in results)


async def _investigated_diagnosis(
    cfg: Dict[str, Any], spec: ProviderSpec, user_prompt: str, namespace: str, pod_name: str, lookups: Lookups
) -> Optional[Dict[str, Any]]:
    """The diagnosis of a model that may look evidence up first. None when the provider fails (the built-in diagnosis
    is used); raises _UseOneShot when only the investigation didn't work."""
    model = cfg.get("model_name") or spec.default_model
    try:
        if spec.api == ANTHROPIC_API:
            label = f"{spec.label} ({model})"
            answer = await investigate(
                ClaudeConversation(
                    cfg.get("api_key") or "",
                    model,
                    INVESTIGATION_PROMPT,
                    user_prompt,
                    lookups.tools,
                    max_tokens=_CLAUDE_DIAGNOSIS_MAX_TOKENS,
                    timeout=_CLAUDE_TIMEOUT,
                    json_schema=DIAGNOSIS_JSON_SCHEMA,
                ),
                lookups,
            )
        else:
            label = f"{cfg.get('provider', 'openai').title()} ({model})"
            cleaned_base = cfg["base_url"].rstrip("/")
            validate_outbound_url(cleaned_base, allow_local_ollama=spec.local)
            endpoint = f"{cleaned_base}/chat/completions"
            payload = _chat_payload(
                spec,
                model,
                [
                    {"role": "system", "content": INVESTIGATION_PROMPT + _ANSWER_WITH_TOOL},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.1,
            )
            async with safe_async_http_client(
                endpoint,
                timeout=_REASONING_TIMEOUT if spec.reasoning_models else _INVESTIGATION_TIMEOUT,
                allow_local_ollama=spec.local,
                client_cls=httpx.AsyncClient,
            ) as client:
                headers = openai_style_headers(spec, cfg.get("api_key"))
                answer = await investigate(_ChatConversation(client, endpoint, headers, payload, lookups.tools), lookups)
    except ProviderHTTPError as exc:
        if exc.status_code in _INVESTIGATION_UNSUPPORTED:
            raise _UseOneShot(f"HTTP {exc.status_code}") from None
        _log_provider_status(exc.status_code, namespace, pod_name)
        return None
    except Exception as ex:
        reason = "took too long" if isinstance(ex, (asyncio.TimeoutError, TimeoutError)) else ex
        logger.warning(f"AI investigation tripped circuit breaker ({reason}), falling back to heuristic.")
        return None

    result = _validated_diagnosis(answer, label, namespace, pod_name)
    if result is None:
        raise _UseOneShot("no valid answer")
    return {**result, "investigated": True, "checks": list(lookups.checks)}


async def call_custom_ai_copilot(
    pod_name: str,
    namespace: str,
    status: str,
    last_reason: Optional[str] = None,
    message: Optional[str] = None,
    container_name: Optional[str] = None,
    log_tail: Optional[str] = None,
    recent_events: Optional[List[str]] = None,
    restart_count: Optional[int] = None,
    org_id: Optional[str] = None,
    observability_context: Optional[Dict[str, Any]] = None,
    config: Optional[Dict[str, Any]] = None,
    lookups: Optional[Lookups] = None,
) -> Optional[Dict[str, Any]]:
    """Asks the org's model why a pod fails. Returns the validated diagnosis, or None (the caller then uses the built-in
    one) when no model is configured, the call fails, or the answer doesn't match `LlmDiagnosis`.

    `config` replaces the org's AI settings; the evaluation (`backend/scripts/ai_eval.py`) passes the model it scores.
    With `lookups`, and when the organization turned the investigation on, the model may look evidence up first; the
    result then has `investigated` and `checks` (what was looked up).
    """
    cfg = config if config is not None else _resolve_ai_config(org_id)
    if not is_custom_ai_ready(config=cfg):
        return None

    spec = stored_provider(cfg.get("provider"))
    user_prompt = build_user_prompt(
        pod_name,
        namespace,
        status,
        last_reason=last_reason,
        message=message,
        container_name=container_name,
        log_tail=log_tail,
        recent_events=recent_events,
        restart_count=restart_count,
        observability_context=observability_context,
    )
    if lookups is not None and is_investigation_enabled(config=cfg):
        try:
            return await _investigated_diagnosis(cfg, spec, user_prompt, namespace, pod_name, lookups)
        except _UseOneShot as exc:
            logger.warning("The AI investigation of %s/%s gave way to the one-shot diagnosis: %s", namespace, pod_name, exc)
            metrics_registry.inc_error("ai_investigation_fallback")
    if spec.api == ANTHROPIC_API:
        return await _claude_diagnosis(cfg, spec, user_prompt, namespace, pod_name)

    cleaned_base = cfg["base_url"].rstrip("/")
    validate_outbound_url(cleaned_base, allow_local_ollama=spec.local)
    endpoint = f"{cleaned_base}/chat/completions"
    headers = openai_style_headers(spec, cfg.get("api_key"))
    payload = _chat_payload(
        spec,
        cfg["model_name"],
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.1,
    )

    prov_label = cfg.get("provider", "openai").title()

    def _diagnosis(resp: httpx.Response, provider_name: str) -> Optional[Dict[str, Any]]:
        return _validated_diagnosis(_reply_text(resp), provider_name, namespace, pod_name)

    req_timeout = 12.0 if spec.local else (_REASONING_TIMEOUT if spec.reasoning_models else 6.0)
    try:
        async with safe_async_http_client(
            endpoint,
            timeout=req_timeout,
            allow_local_ollama=spec.local,
            client_cls=httpx.AsyncClient,
        ) as client:
            resp = await _post_chat(client, endpoint, headers, payload)
            if resp.status_code == 200:
                return _diagnosis(resp, f"{prov_label} ({cfg['model_name']})")
            elif resp.status_code == 404:
                # Auto-heal deprecated model
                models_info = await fetch_available_models(
                    cfg.get("api_key"), cleaned_base, provider=cfg.get("provider", "groq")
                )
                if models_info.get("models"):
                    cfg["model_name"] = models_info["models"][0]
                    payload["model"] = cfg["model_name"]
                    retry_resp = await _post_chat(client, endpoint, headers, payload)
                    if retry_resp.status_code == 200:
                        return _diagnosis(retry_resp, f"{prov_label} ({cfg['model_name']}) [Auto-Recovered]")
                    resp = retry_resp
            _log_provider_status(resp.status_code, namespace, pod_name)
            return None
    except Exception as ex:
        logger.warning(f"Custom AI call tripped circuit breaker ({ex}), falling back to heuristic.")
        return None

    return None


async def call_copilot_chat(
    messages: list[Dict[str, str]],
    fleet_context: Optional[Dict[str, Any]] = None,
    db: Optional[Any] = None,
    org_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Handles multi-turn conversational chat with live fleet grounding, enterprise SRE instructions, and human-in-the-loop remediation formatting."""
    fleet_ctx = fleet_context or {}
    total_clusters = fleet_ctx.get("total_clusters", 0)
    total_pods = fleet_ctx.get("total_pods", 0)
    # Pods from a client-supplied context have no plan yet: plan them from what they report.
    crashing_pods = [
        p if p.get("fix_plan") else {**p, "fix_plan": plan_fix(p)}
        for p in (fleet_ctx.get("crashing_pods") or [])
        if isinstance(p, dict)
    ]
    clusters_summary = fleet_ctx.get("clusters_summary", "")

    # Aggregate & cluster incident signatures for optimal token efficiency & rapid inference
    if crashing_pods:
        sig_counts: Dict[str, int] = defaultdict(int)
        pod_samples: Dict[str, List[str]] = defaultdict(list)
        for p in crashing_pods:
            p_name = p.get("pod_name", "workload")
            base_name = "-".join(p_name.split("-")[:-2]) if p_name.count("-") >= 2 else p_name
            ns = p.get("namespace", "default")
            status = p.get("status", "Error")
            sig_key = f"{base_name} ({status}) in ns '{ns}'"
            sig_counts[sig_key] += 1
            if len(pod_samples[sig_key]) < 2:
                pod_samples[sig_key].append(p_name)

        sig_summaries = []
        for sig_key, count in sig_counts.items():
            sample_str = ", ".join(pod_samples[sig_key])
            if count > 1:
                sig_summaries.append(f"{count}x {sig_key} [e.g. {sample_str}]")
            else:
                sig_summaries.append(f"{sig_key} [{sample_str}]")

        incidents_display = ", ".join(sig_summaries[:8])
        if len(sig_summaries) > 8:
            incidents_display += f" and {len(sig_summaries) - 8} more incident groups"
    else:
        incidents_display = "None (Fleet healthy)"

    # Build comprehensive enterprise SRE knowledge and grounding prompt
    system_prompt = (
        "You are ZELQORA Autonomous SRE Copilot, a senior Principal Kubernetes Site Reliability Engineer.\n"
        "You have direct real-time telemetry visibility into the user's live infrastructure:\n"
        f"- Connected Clusters: {total_clusters}\n"
        f"- Monitored Pods: {total_pods}\n"
        f"- Active Incidents: {len(crashing_pods)} failing workloads ({incidents_display})\n"
        f"- Fleet Status: {clusters_summary or 'All clusters operational'}\n\n"
        "OPERATING DIRECTIVES & REMEDIATION MATRIX:\n"
        "1. GROUNDING & ACCURACY: Never hallucinate cluster state. Base all responses on the telemetry above.\n"
        "2. REMEDIATION FORMATTING: Whenever suggesting a fix for a broken workload, ALWAYS format the exact command in a clean bash code block (```bash\nkubectl ...\n```). The user interface will automatically convert this into an interactive '1-Click Self-Heal' approval card for the engineer.\n"
        "3. DYNAMIC K8s REMEDIATION PLAYBOOK:\n"
        "   - OOMKilled (Exit 137 / Out of Memory): raise the memory limit of the crashing container by 50% of its current value: `kubectl set resources deployment/<deployment-name> -n <namespace> -c <container> --limits=memory=<current limit x 1.5>`.\n"
        "   - CrashLoopBackOff right after a new version rolled out: `kubectl rollout undo deployment/<deployment-name> -n <namespace>`. Otherwise explain the error from the logs; a restart (`kubectl rollout restart deployment/<deployment-name> -n <namespace>`) only helps if the cause was temporary, so say so.\n"
        "   - ImagePullBackOff / ErrImagePull with a wrong tag: `kubectl rollout undo deployment/<deployment-name> -n <namespace>`. If the registry refused the login, the fix is the image pull secret, not a rollback.\n"
        "   - Pending, CreateContainerConfigError, failing health checks: no restart helps. Explain the cause (missing secret, no node capacity, bad probe) and suggest `kubectl describe pod`.\n"
        "4. KNOWN FACTS ONLY: Don't invent service dependencies or topology that isn't in the telemetry above.\n"
        "5. PREFER ROLLING, NON-DESTRUCTIVE FIXES: Never suggest raw destructive commands (like `kubectl delete namespace`). Prefer rolling updates. Do not promise zero downtime: a deployment with a single replica can briefly drop requests during a restart.\n"
        "6. TONE & STYLE: Professional, concise, authoritative, and direct. Explain the root cause in 2 sentences, then provide the exact fix."
    )

    # 1. Try Custom Enterprise AI / Local Ollama if configured
    cfg = _resolve_ai_config(org_id)
    spec = stored_provider(cfg.get("provider"))
    ai_ready = is_custom_ai_ready(config=cfg)
    if ai_ready and spec.api == ANTHROPIC_API:
        claude_reply = await _claude_chat(cfg, spec, system_prompt, messages)
        if claude_reply is not None:
            return claude_reply
    elif ai_ready:
        prov_label = (cfg.get("provider") or "openai").strip().lower()
        cleaned_base = cfg["base_url"].rstrip("/")
        validate_outbound_url(cleaned_base, allow_local_ollama=spec.local)
        endpoint = f"{cleaned_base}/chat/completions"
        headers = openai_style_headers(spec, cfg.get("api_key"))

        chat_payload_messages = [{"role": "system", "content": system_prompt}]
        for m in messages[-10:]:
            chat_payload_messages.append({"role": m.get("role", "user"), "content": m.get("content", "")})

        payload = _chat_payload(
            spec,
            cfg["model_name"],
            chat_payload_messages,
            temperature=0.2,
            # A reasoning model's thinking counts against the limit too.
            max_tokens=4096 if spec.reasoning_models else 900,
        )

        chat_timeout = 12.0 if spec.local else (_REASONING_TIMEOUT if spec.reasoning_models else 8.0)
        provider_display = f"{prov_label.title()} ({cfg['model_name']})"
        try:
            async with safe_async_http_client(
                endpoint,
                timeout=chat_timeout,
                allow_local_ollama=spec.local,
                client_cls=httpx.AsyncClient,
            ) as client:
                resp = await _post_chat(client, endpoint, headers, payload)
                content = _reply_text(resp) if resp.status_code == 200 else ""
                if content:
                    return {
                        "role": "assistant",
                        "content": content,
                        "provider": provider_display,
                        "model": cfg["model_name"],
                    }
                elif resp.status_code == 404:
                    # Model not found or deprecated -> Auto-recover with active model
                    logger.info(f"Model {cfg['model_name']} not found (404). Auto-discovering active models...")
                    models_info = await fetch_available_models(cfg.get("api_key") or "", cleaned_base, prov_label)
                    available = models_info.get("models", [])
                    if available:
                        active_model = available[0]
                        cfg["model_name"] = active_model
                        payload["model"] = active_model
                        retry_resp = await _post_chat(client, endpoint, headers, payload)
                        content = _reply_text(retry_resp) if retry_resp.status_code == 200 else ""
                        if content:
                            return {
                                "role": "assistant",
                                "content": content,
                                "provider": f"{prov_label.title()} ({active_model}) [Auto-Recovered]",
                                "model": active_model,
                            }
                elif resp.status_code == 200:
                    logger.warning("Custom AI chat returned an empty answer, falling back to built-in copilot.")
                else:
                    logger.warning(f"Custom AI chat returned HTTP {resp.status_code}, falling back to built-in copilot.")
        except Exception as ex:
            logger.warning(f"Custom AI chat error ({ex}), falling back to built-in copilot.")

    # 2. Built-in Deep SRE Reasoning & Knowledge Engine (Deterministic Fallback)
    last_user_msg = ""
    for m in reversed(messages):
        if m.get("role") == "user":
            last_user_msg = m.get("content", "").lower().strip()
            break

    # The built-in replies use the same fix plan as the Heal button (app.services.fix_planner), for a pod the user
    # names if there is one, so the proposed command is the one the agent would run.
    def _pick(kinds: tuple[str, ...]) -> Optional[Dict[str, Any]]:
        candidates = [p for p in crashing_pods if (p.get("fix_plan") or {}).get("kind") in kinds]
        named = [p for p in candidates if infer_deployment_name(str(p.get("pod_name") or "")) in last_user_msg]
        return (named or candidates or [None])[0]

    def _plan_reply(title: str, pod: Dict[str, Any]) -> str:
        plan = pod["fix_plan"]
        fix_label = "**Fix:**" if plan.get("automatic") else "**No safe automatic fix.** What to do:"
        tail = (
            "🛡️ *Approve below to send this fix to the agent. The card shows whether users will notice.*"
            if plan.get("automatic")
            else "*Copy the command to start investigating.*"
        )
        return (
            f"{title} `{pod['pod_name']}` (namespace `{pod['namespace']}`)\n\n"
            f"**What's wrong:** {plan['problem']}\n\n"
            f"{fix_label} {plan['fix']}\n\n"
            f"```bash\n{plan['command']}\n```\n\n{tail}"
        )

    # TOPIC 1: OOMKilled / Exit Code 137 / Memory Leaks
    if any(k in last_user_msg for k in ["oom", "137", "out of memory", "heap", "memory limit", "ram limit", "cgroup"]):
        pod = _pick(("oom_killed",))
        if pod:
            reply = _plan_reply("🚨 **Out of memory:**", pod)
        else:
            reply = (
                "🚨 **Exit code 137 (OOMKilled)**\n\n"
                "No pod in your fleet is being killed for memory right now.\n\n"
                "When one is, the container used more memory than its limit. The fix is to raise the limit of that "
                "container (ZELQORA raises it by 50% of its current value) or to find the memory leak. Note that exit "
                "code 137 alone only means the container was killed: a failing liveness probe ends the same way."
            )
    # TOPIC 2: CrashLoopBackOff / Startup Panics
    elif "how many" not in last_user_msg and any(
        k in last_user_msg for k in ["crash", "backoff", "restarting", "exit 1", "exit code 1", "panic"]
    ):
        pod = _pick(("crash_after_rollout", "crash_loop", "probe_failing", "oom_killed", "not_a_deployment"))
        if pod:
            reply = _plan_reply("🔄 **Crashing:**", pod)
        else:
            reply = (
                "🔄 **CrashLoopBackOff**\n\n"
                "No pod in your fleet is crash looping right now.\n\n"
                "When one is, Kubernetes is already restarting it after every crash, so another restart rarely helps. "
                "The previous container's log shows why it exits: `kubectl logs <pod> -n <namespace> --previous`."
            )
    # TOPIC 3: Fleet Status / Health
    elif any(k in last_user_msg for k in ["how many", "status", "health", "failing", "summary", "fleet", "cluster"]):
        if crashing_pods:
            failing_list = "\n".join(
                [
                    f"- **`{p['pod_name']}`** in namespace `{p['namespace']}` (`{p['status']}`): "
                    f"{(p.get('fix_plan') or {}).get('problem') or 'no diagnosis yet'}"
                    for p in crashing_pods[:5]
                ]
            )
            fixable = next((p for p in crashing_pods if (p.get("fix_plan") or {}).get("automatic")), None)
            next_step = (
                f"**Next fix ({fixable['pod_name']}):** {fixable['fix_plan']['fix']}\n"
                f"```bash\n{fixable['fix_plan']['command']}\n```"
                if fixable
                else "None of these has a safe automatic fix; each pod's details in the cluster view say what to do."
            )
            reply = (
                f"📊 **ZELQORA Fleet Telemetry Status:**\n\n"
                f"- **Connected Clusters:** {total_clusters}\n"
                f"- **Total Monitored Pods:** {total_pods}\n"
                f"- **Failing Workloads ({len(crashing_pods)}):**\n{failing_list}\n\n"
                f"{next_step}"
            )
        else:
            reply = (
                f"🟢 **Fleet Status: Optimal Harmony!**\n\n"
                f"- **Active Clusters:** {total_clusters}\n"
                f"- **Total Pods:** {total_pods}\n"
                f"- **Active Incidents:** 0 (All pods in Ready/Running status with zero restart spikes)\n\n"
                f"No pod incidents are open right now."
            )
    else:
        reply = (
            f"💡 **Autonomous SRE Copilot Analysis for:** *\"{last_user_msg}\"*\n\n"
            f"I have live telemetry visibility across your **{total_clusters} cluster(s)** and **{total_pods} pod(s)**.\n\n"
            f"**Recommended Kubernetes SRE Command:**\n"
            f"```bash\nkubectl get pods -A --field-selector=status.phase!=Running\n```\n\n"
            f"Feel free to ask me about:\n"
            f"- Specific pod crash logs (`kubectl logs --previous`)\n"
            f"- Exit Code 137 (OOMKilled) memory tuning\n"
            f"- FinOps cloud resource optimization & cluster health scoring"
        )

    return {
        "role": "assistant",
        "content": reply,
        "provider": "Built-in SRE Reasoning Engine",
        "model": "zelqora-sre-v1",
    }
