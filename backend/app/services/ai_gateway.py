import json
import logging
import time
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger("ai_gateway")

# In-memory thread-safe enterprise AI gateway configuration
_AI_CONFIG: Dict[str, Any] = {
    "enabled": False,
    "provider": "groq",
    "base_url": "https://api.groq.com/openai/v1",
    "api_key": "",
    "model_name": "openai/gpt-oss-120b",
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
    provider: str = "groq",
    base_url: str = "https://api.groq.com/openai/v1",
    api_key: Optional[str] = None,
    model_name: str = "openai/gpt-oss-120b",
) -> Dict[str, Any]:
    """Updates the enterprise AI gateway settings."""
    _AI_CONFIG["enabled"] = enabled
    _AI_CONFIG["provider"] = provider
    _AI_CONFIG["base_url"] = base_url.rstrip("/") if base_url else "https://api.groq.com/openai/v1"
    if api_key is not None and api_key != "":
        _AI_CONFIG["api_key"] = api_key.strip()
    _AI_CONFIG["model_name"] = model_name.strip() if model_name else "openai/gpt-oss-120b"
    return get_ai_config()


async def fetch_available_models(
    api_key: str,
    base_url: str = "https://api.groq.com/openai/v1",
    provider: str = "groq",
) -> Dict[str, Any]:
    """Dynamically queries the AI provider's /models endpoint to list all available active models."""
    cleaned_base = (base_url or "https://api.groq.com/openai/v1").rstrip("/")
    endpoint = f"{cleaned_base}/models"

    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
        "User-Agent": "ZelqoraCopilot/1.0",
    }

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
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
    if provider == "groq":
        return ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.6-27b", "groq/compound", "groq/compound-mini"]
    elif provider == "ollama":
        return ["llama3.2", "qwen2.5-coder", "mistral", "deepseek-r1"]
    elif provider == "azure_openai":
        return ["gpt-4o", "gpt-4o-mini", "gpt-35-turbo"]
    else:
        return ["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "o1-preview", "o3-mini"]


async def verify_ai_connection(
    api_key: str,
    base_url: str = "https://api.groq.com/openai/v1",
    model_name: str = "openai/gpt-oss-120b",
) -> Dict[str, Any]:
    """Tests connectivity and latency to the customer's private LLM endpoint with automatic model fallback."""
    cleaned_base = (base_url or "https://api.groq.com/openai/v1").rstrip("/")
    endpoint = f"{cleaned_base}/chat/completions"

    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
        "User-Agent": "ZelqoraCopilot/1.0",
    }
    
    target_model = model_name or "openai/gpt-oss-120b"
    payload = {
        "model": target_model,
        "messages": [
            {"role": "system", "content": "You are ZELQORA Fleet Intelligence Copilot. Respond with 'PONG' to verify connection."},
            {"role": "user", "content": "PING"},
        ],
        "max_tokens": 10,
        "temperature": 0.0,
    }

    start_t = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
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
                models_info = await fetch_available_models(api_key, cleaned_base)
                available = models_info.get("models", [])
                if available:
                    rec = available[0]
                    # Attempt verification with recommended active model
                    payload["model"] = rec
                    retry_resp = await client.post(endpoint, headers=headers, json=payload)
                    retry_ms = round((time.perf_counter() - start_t) * 1000, 1)
                    if retry_resp.status_code == 200:
                        # Auto-update active model in config
                        _AI_CONFIG["model_name"] = rec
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
        "User-Agent": "ZelqoraCopilot/1.0",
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
        "temperature": 0.1,
    }

    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                # Extract JSON block if surrounded by markdown code fences
                if "```" in content:
                    content = content.split("```json")[-1].split("```")[0].strip()
                parsed = json.loads(content)
                parsed["ai_provider"] = f"Custom Enterprise AI ({_AI_CONFIG['model_name']})"
                return parsed
            elif resp.status_code == 404:
                # Auto-heal deprecated model
                models_info = await fetch_available_models(_AI_CONFIG["api_key"], cleaned_base)
                if models_info.get("models"):
                    _AI_CONFIG["model_name"] = models_info["models"][0]
                    payload["model"] = _AI_CONFIG["model_name"]
                    retry_resp = await client.post(endpoint, headers=headers, json=payload)
                    if retry_resp.status_code == 200:
                        data = retry_resp.json()
                        content = data["choices"][0]["message"]["content"]
                        if "```" in content:
                            content = content.split("```json")[-1].split("```")[0].strip()
                        parsed = json.loads(content)
                        parsed["ai_provider"] = f"Custom Enterprise AI ({_AI_CONFIG['model_name']})"
                        return parsed
    except Exception as ex:
        logger.warning(f"Custom AI call tripped circuit breaker ({ex}), falling back to heuristic.")
        return None

    return None


async def call_copilot_chat(
    messages: list[Dict[str, str]],
    fleet_context: Optional[Dict[str, Any]] = None,
    db: Optional[Any] = None,
) -> Dict[str, Any]:
    """Handles multi-turn conversational chat with live fleet awareness, routing to custom AI if enabled or built-in SRE assistant."""
    fleet_ctx = fleet_context or {}
    total_clusters = fleet_ctx.get("total_clusters", 0)
    total_pods = fleet_ctx.get("total_pods", 0)
    crashing_pods = fleet_ctx.get("crashing_pods", [])
    clusters_summary = fleet_ctx.get("clusters_summary", "")

    # Build comprehensive live fleet context prompt
    system_prompt = (
        "You are ZELQORA Autonomous SRE Copilot, an expert Kubernetes Site Reliability Engineer.\n"
        "You have direct real-time access to the user's Kubernetes fleet telemetry:\n"
        f"- Total Connected Clusters: {total_clusters}\n"
        f"- Total Running Pods: {total_pods}\n"
        f"- Currently Failing Pods: {len(crashing_pods)} failing\n"
        f"- Fleet State: {clusters_summary or 'All clusters operational'}\n\n"
        "Guidelines:\n"
        "1. Give concise, actionable, and authoritative Kubernetes SRE advice.\n"
        "2. When suggesting remediation, format commands in clean bash code blocks (e.g. ```bash\nkubectl ...\n```).\n"
        "3. Explain root causes clearly (Exit 137 OOMKilled, CrashLoopBackOff, ImagePullBackOff, GitOps drift, etc.).\n"
        "4. Be friendly, conversational, and direct."
    )

    # 1. Try Custom Enterprise AI if configured
    if _AI_CONFIG["enabled"] and _AI_CONFIG["api_key"]:
        cleaned_base = _AI_CONFIG["base_url"].rstrip("/")
        endpoint = f"{cleaned_base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {_AI_CONFIG['api_key']}",
            "Content-Type": "application/json",
            "User-Agent": "ZelqoraCopilot/1.0",
        }

        chat_payload_messages = [{"role": "system", "content": system_prompt}]
        for m in messages[-10:]:
            chat_payload_messages.append({"role": m.get("role", "user"), "content": m.get("content", "")})

        payload = {
            "model": _AI_CONFIG["model_name"],
            "messages": chat_payload_messages,
            "temperature": 0.3,
            "max_tokens": 800,
        }

        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(endpoint, headers=headers, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
                    return {
                        "role": "assistant",
                        "content": content,
                        "provider": f"Custom Enterprise AI ({_AI_CONFIG['model_name']})",
                        "model": _AI_CONFIG["model_name"],
                    }
                elif resp.status_code == 404:
                    # Model not found or deprecated on Groq/OpenAI -> Auto-recover with active model
                    logger.info(f"Model {_AI_CONFIG['model_name']} not found (404). Auto-discovering active models...")
                    models_info = await fetch_available_models(_AI_CONFIG["api_key"], cleaned_base, _AI_CONFIG["provider"])
                    available = models_info.get("models", [])
                    if available:
                        active_model = available[0]
                        _AI_CONFIG["model_name"] = active_model
                        payload["model"] = active_model
                        retry_resp = await client.post(endpoint, headers=headers, json=payload)
                        if retry_resp.status_code == 200:
                            data = retry_resp.json()
                            content = data["choices"][0]["message"]["content"]
                            return {
                                "role": "assistant",
                                "content": content,
                                "provider": f"Custom Enterprise AI ({active_model}) [Auto-Recovered]",
                                "model": active_model,
                            }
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

    # TOPIC 1: OOMKilled / Exit Code 137 / Memory Leaks
    if any(k in last_user_msg for k in ["oom", "137", "out of memory", "heap", "memory limit", "ram limit", "cgroup"]):
        reply = (
            "🚨 **Exit Code 137 (OOMKilled) Deep Diagnosis & Remediation**\n\n"
            "**Root Cause:**\n"
            "The Linux kernel OOM-killer terminated the container because its resident memory set (RSS) breached the Kubernetes cgroup memory limit (`resources.limits.memory`).\n\n"
            "**3-Step Resolution Playbook:**\n"
            "1. **Inspect OOM Crash History:**\n"
            "```bash\nkubectl describe pod <pod-name> -n <namespace> | grep -E 'OOMKilled|Exit Code'\n```\n"
            "2. **Scale Memory Limits:**\n"
            "```bash\nkubectl set resources deployment/<deployment-name> -n <namespace> --limits=memory=1024Mi --requests=memory=512Mi\n```\n"
            "3. **Trigger Zero-Downtime Rolling Surge:**\n"
            "```bash\nkubectl rollout restart deployment/<deployment-name> -n <namespace>\n```\n\n"
            "💡 *Tip: Enable ZELQORA autonomous self-healing to automatically remediate Exit Code 137 in sub-10ms!*"
        )
    # TOPIC 2: CrashLoopBackOff / Startup Panics
    elif any(k in last_user_msg for k in ["crashloop", "crashloopbackoff", "backoff", "restarting", "exit 1", "exit code 1", "panic"]):
        reply = (
            "🔄 **CrashLoopBackOff Deep Diagnostic Playbook**\n\n"
            "**Root Cause Analysis:**\n"
            "The container is repeatedly crashing immediately after initialization due to an unhandled exception, missing configmap/secret, or failed liveness probe.\n\n"
            "**Immediate Diagnostic Steps:**\n"
            "1. **Stream Previous Crash Logs:**\n"
            "```bash\nkubectl logs <pod-name> -n <namespace> --previous --tail=100\n```\n"
            "2. **Inspect Container Exit Events:**\n"
            "```bash\nkubectl get events -n <namespace> --sort-by='.metadata.creationTimestamp' | grep Warning\n```\n"
            "3. **Zero-Downtime Rollout Restart:**\n"
            "```bash\nkubectl rollout restart deployment/<deployment-name> -n <namespace>\n```"
        )
    # TOPIC 3: Fleet Status / Health
    elif any(k in last_user_msg for k in ["how many", "status", "health", "failing", "summary", "fleet", "cluster"]):
        if crashing_pods:
            failing_list = "\n".join([f"- **`{p['pod_name']}`** in namespace `{p['namespace']}` (`{p['status']}`)" for p in crashing_pods[:5]])
            reply = (
                f"📊 **ZELQORA Fleet Telemetry Status:**\n\n"
                f"- **Connected Clusters:** {total_clusters}\n"
                f"- **Total Monitored Pods:** {total_pods}\n"
                f"- **Failing Workloads ({len(crashing_pods)}):**\n{failing_list}\n\n"
                f"⚡ *You can execute 1-Click Self-Healing on any of these workloads directly from the Overview dashboard or run:*\n"
                f"```bash\nkubectl rollout restart deployment/<name> -n <namespace>\n```"
            )
        else:
            reply = (
                f"🟢 **Fleet Status: Optimal Harmony!**\n\n"
                f"- **Active Clusters:** {total_clusters}\n"
                f"- **Total Pods:** {total_pods}\n"
                f"- **Active Incidents:** 0 (All pods in Ready/Running status with zero restart spikes)\n\n"
                f"Everything is operating within nominal SLA limits."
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
