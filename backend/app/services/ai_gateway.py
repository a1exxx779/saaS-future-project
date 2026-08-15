import json
import logging
import time
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger("ai_gateway")

# In-memory thread-safe enterprise AI gateway configuration
_AI_CONFIG: Dict[str, Any] = {
    "enabled": False,
    "provider": "openai",
    "base_url": "https://api.openai.com/v1",
    "api_key": "",
    "model_name": "gpt-4o",
}


def get_ai_config() -> Dict[str, Any]:
    """Returns the current enterprise AI configuration (with masked API key)."""
    masked_key = ""
    if _AI_CONFIG["api_key"]:
        key = _AI_CONFIG["api_key"]
        masked_key = f"{key[:7]}...{key[-4:]}" if len(key) > 11 else "••••••••"
    return {
        "enabled": _AI_CONFIG["enabled"],
        "provider": _AI_CONFIG["provider"],
        "base_url": _AI_CONFIG["base_url"],
        "api_key_configured": bool(_AI_CONFIG["api_key"]),
        "masked_api_key": masked_key,
        "model_name": _AI_CONFIG["model_name"],
    }


def update_ai_config(
    enabled: bool,
    provider: str = "openai",
    base_url: str = "https://api.openai.com/v1",
    api_key: Optional[str] = None,
    model_name: str = "gpt-4o",
) -> Dict[str, Any]:
    """Updates the enterprise AI gateway settings."""
    _AI_CONFIG["enabled"] = enabled
    _AI_CONFIG["provider"] = provider
    _AI_CONFIG["base_url"] = base_url.rstrip("/") if base_url else "https://api.openai.com/v1"
    if api_key is not None and api_key != "":
        _AI_CONFIG["api_key"] = api_key.strip()
    _AI_CONFIG["model_name"] = model_name.strip() if model_name else "gpt-4o"
    return get_ai_config()


async def verify_ai_connection(
    api_key: str,
    base_url: str = "https://api.openai.com/v1",
    model_name: str = "gpt-4o",
) -> Dict[str, Any]:
    """Tests connectivity and latency to the customer's private LLM endpoint."""
    cleaned_base = (base_url or "https://api.openai.com/v1").rstrip("/")
    endpoint = f"{cleaned_base}/chat/completions"

    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model_name or "gpt-4o",
        "messages": [
            {"role": "system", "content": "You are ZELQORA Fleet Intelligence Copilot. Respond with 'PONG' to verify connection."},
            {"role": "user", "content": "PING"},
        ],
        "max_tokens": 10,
        "temperature": 0.0,
    }

    start_t = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
            elapsed_ms = round((time.perf_counter() - start_t) * 1000, 1)

            if resp.status_code == 200:
                return {
                    "success": True,
                    "latency_ms": elapsed_ms,
                    "model": model_name,
                    "message": f"Successfully verified connection to {model_name} ({elapsed_ms}ms latency).",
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


async def call_custom_ai_copilot(
    pod_name: str,
    namespace: str,
    status: str,
    last_reason: Optional[str] = None,
    message: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Dispatches a diagnostic query to the customer's custom AI model if enabled."""
    if not _AI_CONFIG["enabled"] or not _AI_CONFIG["api_key"]:
        return None

    cleaned_base = _AI_CONFIG["base_url"].rstrip("/")
    endpoint = f"{cleaned_base}/chat/completions"
    headers = {
        "Authorization": f"Bearer {_AI_CONFIG['api_key']}",
        "Content-Type": "application/json",
    }

    system_prompt = (
        "You are ZELQORA Autonomous SRE Copilot. Analyze the Kubernetes pod failure and output ONLY valid JSON with keys:\n"
        "- 'root_cause': string\n"
        "- 'suggested_action': string\n"
        "- 'kubectl_fix_cmd': single line string\n"
        "- 'blast_radius': array of strings"
    )
    user_prompt = f"Pod: {pod_name}\nNamespace: {namespace}\nStatus: {status}\nExitReason: {last_reason}\nMessage: {message}"

    payload = {
        "model": _AI_CONFIG["model_name"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.1,
    }

    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                parsed["ai_provider"] = f"Custom Enterprise AI ({_AI_CONFIG['model_name']})"
                return parsed
    except Exception as ex:
        logger.warning(f"Custom AI call failed, falling back to heuristic: {ex}")
        return None

    return None
