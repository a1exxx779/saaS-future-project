import json
import logging
import time
from collections import defaultdict
from typing import Any, Dict, List, Optional

import httpx

from app.agent.push_agent import infer_deployment_name
from app.core.egress import safe_async_http_client, validate_outbound_url
from app.db.models import (
    get_persisted_setting_raw,
    load_org_setting,
    load_persisted_setting_with_raw,
    save_org_setting,
    save_persisted_setting,
    sync_persisted_setting,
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


def _build_ai_headers(api_key: Optional[str] = None) -> Dict[str, str]:
    """Builds OpenAI-compatible HTTP headers, omitting empty Authorization tokens for air-gapped Ollama."""
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "ZelqoraCopilot/1.0",
    }
    clean_key = (api_key or "").strip()
    if clean_key:
        headers["Authorization"] = f"Bearer {clean_key}"
    return headers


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
    if (cfg.get("provider") or "").strip().lower() == "ollama":
        return bool((cfg.get("base_url") or "").strip())
    return bool((cfg.get("api_key") or "").strip())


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
    }


def update_ai_config(
    enabled: bool,
    provider: str = "groq",
    base_url: str = "https://api.groq.com/openai/v1",
    api_key: Optional[str] = None,
    model_name: str = "openai/gpt-oss-120b",
    auto_heal: Optional[bool] = None,
    org_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Updates and persists the enterprise AI gateway settings with SSRF & tenant isolation defenses."""
    from urllib.parse import urlparse

    clean_provider = (provider or "groq").strip().lower()
    default_base = "http://localhost:11434/v1" if clean_provider == "ollama" else "https://api.groq.com/openai/v1"
    new_base = base_url.rstrip("/") if base_url else default_base
    validate_outbound_url(new_base, allow_local_ollama=(clean_provider == "ollama"))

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
    default_model = "llama3.2" if clean_provider == "ollama" else "openai/gpt-oss-120b"
    target_cfg["model_name"] = model_name.strip() if model_name else default_model
    if auto_heal is not None:
        target_cfg["auto_heal"] = bool(auto_heal)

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
    clean_provider = (provider or "groq").strip().lower()
    default_base = "http://localhost:11434/v1" if clean_provider == "ollama" else "https://api.groq.com/openai/v1"
    cleaned_base = (base_url or default_base).rstrip("/")
    validate_outbound_url(cleaned_base, allow_local_ollama=(clean_provider == "ollama"))
    endpoint = f"{cleaned_base}/models"

    headers = _build_ai_headers(api_key)

    try:
        async with safe_async_http_client(
            endpoint,
            timeout=8.0,
            allow_local_ollama=(clean_provider == "ollama"),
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
    if provider == "groq":
        return ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.6-27b", "groq/compound", "groq/compound-mini"]
    elif provider == "ollama":
        return ["llama3.2", "qwen2.5-coder", "mistral", "deepseek-r1"]
    elif provider == "azure_openai":
        return ["gpt-4o", "gpt-4o-mini", "gpt-35-turbo"]
    else:
        return ["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "o1-preview", "o3-mini"]


async def verify_ai_connection(
    api_key: Optional[str] = "",
    base_url: str = "https://api.groq.com/openai/v1",
    model_name: str = "openai/gpt-oss-120b",
    provider: str = "groq",
) -> Dict[str, Any]:
    """Tests connectivity and latency to the customer's private LLM endpoint with automatic model fallback."""
    from urllib.parse import urlparse

    clean_provider = (provider or "groq").strip().lower()
    cleaned_base = (base_url or "https://api.groq.com/openai/v1").rstrip("/")
    parsed_base = urlparse(cleaned_base)
    is_local_ollama_port = (
        parsed_base.port == 11434
        and (parsed_base.hostname or "").lower() in ("localhost", "127.0.0.1", "::1")
    )
    validate_outbound_url(cleaned_base, allow_local_ollama=(clean_provider == "ollama" or is_local_ollama_port))
    endpoint = f"{cleaned_base}/chat/completions"

    headers = _build_ai_headers(api_key)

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
        async with safe_async_http_client(
            endpoint,
            timeout=10.0,
            allow_local_ollama=(clean_provider == "ollama" or is_local_ollama_port),
            client_cls=httpx.AsyncClient,
        ) as client:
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
                    retry_resp = await client.post(endpoint, headers=headers, json=payload)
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
) -> Optional[Dict[str, Any]]:
    """Dispatches a diagnostic query to the customer's custom AI model with structured SRE output, grounded in live logs, events, and Prometheus/Loki context."""
    cfg = _resolve_ai_config(org_id)
    if not is_custom_ai_ready(config=cfg):
        return None

    clean_provider = (cfg.get("provider") or "openai").strip().lower()
    cleaned_base = cfg["base_url"].rstrip("/")
    validate_outbound_url(cleaned_base, allow_local_ollama=(clean_provider == "ollama"))
    endpoint = f"{cleaned_base}/chat/completions"
    headers = _build_ai_headers(cfg.get("api_key"))

    system_prompt = (
        "You are ZELQORA Autonomous SRE Copilot, an elite Kubernetes Site Reliability Engineer.\n"
        "Analyze the Kubernetes workload failure, crash logs, and events.\n"
        "If crash logs are provided, perform surgical Root Cause Analysis (identify the exact code exception, bad query, or missing secret).\n"
        "Select the exact remediation `action_type` from: 'scale_memory' (for OOMKilled/exit 137), 'rollback' (for ImagePullBackOff/ErrImagePull), "
        "'clear_finalizers' (for stuck Terminating pods), 'coredns_reload' (for DNS failures), or 'restart' (for CrashLoopBackOff/panics).\n"
        "Output ONLY valid JSON matching this schema:\n"
        "{\n"
        '  "root_cause": "Clear, precise technical explanation of the failure mechanism with log references if applicable",\n'
        '  "action_type": "scale_memory" | "rollback" | "clear_finalizers" | "coredns_reload" | "restart",\n'
        '  "suggested_action": "Targeted architectural or operational recommendation",\n'
        '  "kubectl_fix_cmd": "Single-line or combined non-destructive kubectl command (e.g. kubectl set resources ... && kubectl rollout restart ...)",\n'
        '  "blast_radius": ["List of affected services and databases"],\n'
        '  "severity": "CRITICAL" | "HIGH" | "MEDIUM",\n'
        '  "confidence_score": 95\n'
        "}"
    )

    user_prompt_parts = [
        f"Pod: {pod_name}",
        f"Namespace: {namespace}",
        f"Container: {container_name or 'main'}",
        f"Status: {status}",
        f"ExitReason: {last_reason or 'Unknown'}",
        f"ErrorMessage: {message or 'None'}",
        f"RestartCount: {restart_count or 0}",
    ]
    if recent_events:
        events_str = "\n".join([f"  - {e}" for e in recent_events])
        user_prompt_parts.append(f"Recent Kubernetes Events:\n{events_str}")
    if log_tail:
        clean_logs = log_tail.strip()[-2000:]
        user_prompt_parts.append(f"Container Crash Logs (stdout/stderr):\n```\n{clean_logs}\n```")
    if observability_context and observability_context.get("prompt_block"):
        user_prompt_parts.append(str(observability_context["prompt_block"]))

    user_prompt = "\n".join(user_prompt_parts)

    payload = {
        "model": cfg["model_name"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.1,
    }

    prov_label = cfg.get("provider", "openai").title()
    provider_name = f"{prov_label} ({cfg['model_name']})"

    req_timeout = 12.0 if (cfg.get("provider") or "").strip().lower() == "ollama" else 6.0
    try:
        async with safe_async_http_client(
            endpoint,
            timeout=req_timeout,
            allow_local_ollama=(clean_provider == "ollama"),
            client_cls=httpx.AsyncClient,
        ) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                # Extract JSON block if surrounded by markdown code fences
                if "```" in content:
                    content = content.split("```json")[-1].split("```")[0].strip()
                parsed = json.loads(content)
                if not parsed.get("action_type"):
                    parsed["action_type"] = infer_action_type_from_issue(
                        status, last_reason, message, parsed.get("kubectl_fix_cmd")
                    )
                parsed["ai_provider"] = provider_name
                return parsed
            elif resp.status_code == 404:
                # Auto-heal deprecated model
                models_info = await fetch_available_models(
                    cfg.get("api_key"), cleaned_base, provider=cfg.get("provider", "groq")
                )
                if models_info.get("models"):
                    cfg["model_name"] = models_info["models"][0]
                    payload["model"] = cfg["model_name"]
                    retry_resp = await client.post(endpoint, headers=headers, json=payload)
                    if retry_resp.status_code == 200:
                        data = retry_resp.json()
                        content = data["choices"][0]["message"]["content"]
                        if "```" in content:
                            content = content.split("```json")[-1].split("```")[0].strip()
                        parsed = json.loads(content)
                        if not parsed.get("action_type"):
                            parsed["action_type"] = infer_action_type_from_issue(
                                status, last_reason, message, parsed.get("kubectl_fix_cmd")
                            )
                        parsed["ai_provider"] = f"{prov_label} ({cfg['model_name']}) [Auto-Recovered]"
                        return parsed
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
    if is_custom_ai_ready(config=cfg):
        prov_label = (cfg.get("provider") or "openai").strip().lower()
        cleaned_base = cfg["base_url"].rstrip("/")
        validate_outbound_url(cleaned_base, allow_local_ollama=(prov_label == "ollama"))
        endpoint = f"{cleaned_base}/chat/completions"
        headers = _build_ai_headers(cfg.get("api_key"))

        chat_payload_messages = [{"role": "system", "content": system_prompt}]
        for m in messages[-10:]:
            chat_payload_messages.append({"role": m.get("role", "user"), "content": m.get("content", "")})

        payload = {
            "model": cfg["model_name"],
            "messages": chat_payload_messages,
            "temperature": 0.2,
            "max_tokens": 900,
        }

        chat_timeout = 12.0 if prov_label == "ollama" else 8.0
        provider_display = f"{prov_label.title()} ({cfg['model_name']})"
        try:
            async with safe_async_http_client(
                endpoint,
                timeout=chat_timeout,
                allow_local_ollama=(prov_label == "ollama"),
                client_cls=httpx.AsyncClient,
            ) as client:
                resp = await client.post(endpoint, headers=headers, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"]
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
                        retry_resp = await client.post(endpoint, headers=headers, json=payload)
                        if retry_resp.status_code == 200:
                            data = retry_resp.json()
                            content = data["choices"][0]["message"]["content"]
                            return {
                                "role": "assistant",
                                "content": content,
                                "provider": f"{prov_label.title()} ({active_model}) [Auto-Recovered]",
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
