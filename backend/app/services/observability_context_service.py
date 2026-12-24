"""Domain service for tenant-scoped Prometheus (PromQL) & Loki (LogQL) observability context enrichment during AI diagnosis."""

from __future__ import annotations

import json
import logging
import math
import re
import time
from typing import Any, Callable, Optional
from urllib.parse import urlparse

import httpx

from app.agent.push_agent import redact_sensitive_strings
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.egress import safe_async_http_client, validate_outbound_url
from app.core.observability import metrics_registry
from app.db.models import load_org_setting, save_org_setting
from app.services.organizations import require_org_id

logger = logging.getLogger(__name__)

OBS_SETTING_KEY = "observability_context_config"

_DEFAULT_OBS_CONTEXT_CONFIG: dict[str, Any] = {
    "prometheus_enabled": False,
    "prometheus_url": "",
    "prometheus_auth_token": "",
    "loki_enabled": False,
    "loki_url": "",
    "loki_auth_token": "",
    "query_window_minutes": 15,
    "max_log_lines": 30,
}

_LABEL_SAFE_RE = re.compile(r"[^a-zA-Z0-9_./:-]")


def sanitize_label_value(raw: Optional[str], fallback: str = "default") -> str:
    """Sanitizes a Kubernetes namespace or pod name before interpolation into a PromQL/LogQL label selector."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return fallback
    sanitized = _LABEL_SAFE_RE.sub("", cleaned)
    return sanitized[:253] or fallback


def _mask_token(plain_tok: str) -> str:
    if not plain_tok:
        return ""
    if len(plain_tok) > 10:
        return f"{plain_tok[:4]}...{plain_tok[-4:]}"
    return "****"


def _resolve_raw_obs_config(org_id: Optional[str] = None) -> dict[str, Any]:
    target_org = require_org_id(org_id)
    loaded = load_org_setting(target_org, OBS_SETTING_KEY, _DEFAULT_OBS_CONTEXT_CONFIG)
    cfg = dict(_DEFAULT_OBS_CONTEXT_CONFIG)
    if isinstance(loaded, dict):
        cfg.update(loaded)
    for secret_field in ("prometheus_auth_token", "loki_auth_token"):
        raw_val = cfg.get(secret_field) or ""
        if raw_val:
            cfg[secret_field] = decrypt_secret(str(raw_val)) or ""
    return cfg


def is_observability_context_enabled(org_id: Optional[str] = None) -> bool:
    """Returns True if either Prometheus or Loki context enrichment is enabled and has a URL configured for the org."""
    cfg = _resolve_raw_obs_config(org_id)
    prom_ok = bool(cfg.get("prometheus_enabled") and str(cfg.get("prometheus_url") or "").strip())
    loki_ok = bool(cfg.get("loki_enabled") and str(cfg.get("loki_url") or "").strip())
    return prom_ok or loki_ok


def connected_observability(org_id: Optional[str] = None) -> dict[str, bool]:
    """Which of the organization's stores the AI investigation can query: {"prometheus": bool, "loki": bool}."""
    cfg = _resolve_raw_obs_config(org_id)
    return {
        name: bool(cfg.get(f"{name}_enabled") and str(cfg.get(f"{name}_url") or "").strip()) for name in ("prometheus", "loki")
    }


def get_observability_context_config(org_id: Optional[str] = None) -> dict[str, Any]:
    """Returns the organization's Prometheus & Loki configuration with masked auth tokens."""
    cfg = _resolve_raw_obs_config(org_id)
    prom_tok = str(cfg.get("prometheus_auth_token") or "")
    loki_tok = str(cfg.get("loki_auth_token") or "")
    return {
        "prometheus_enabled": bool(cfg.get("prometheus_enabled", False)),
        "prometheus_url": str(cfg.get("prometheus_url") or ""),
        "prometheus_token_configured": bool(prom_tok),
        "masked_prometheus_token": _mask_token(prom_tok),
        "loki_enabled": bool(cfg.get("loki_enabled", False)),
        "loki_url": str(cfg.get("loki_url") or ""),
        "loki_token_configured": bool(loki_tok),
        "masked_loki_token": _mask_token(loki_tok),
        "query_window_minutes": int(cfg.get("query_window_minutes") or 15),
        "max_log_lines": int(cfg.get("max_log_lines") or 30),
    }


def update_observability_context_config(
    *,
    org_id: Optional[str] = None,
    prometheus_enabled: Optional[bool] = None,
    prometheus_url: Optional[str] = None,
    prometheus_auth_token: Optional[str] = None,
    loki_enabled: Optional[bool] = None,
    loki_url: Optional[str] = None,
    loki_auth_token: Optional[str] = None,
    query_window_minutes: Optional[int] = None,
    max_log_lines: Optional[int] = None,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> dict[str, Any]:
    """Validates URLs against SSRF, encrypts bearer tokens at rest, and saves per-org observability context settings."""
    target_org = require_org_id(org_id)
    cfg = _resolve_raw_obs_config(target_org)
    old_prom = str(cfg.get("prometheus_url") or "").strip().rstrip("/")
    old_loki = str(cfg.get("loki_url") or "").strip().rstrip("/")

    if prometheus_enabled is not None:
        cfg["prometheus_enabled"] = bool(prometheus_enabled)
    if prometheus_url is not None:
        clean_prom = prometheus_url.strip().rstrip("/")
        if clean_prom:
            validator_fn(clean_prom, allow_local_ollama=False)
        cfg["prometheus_url"] = clean_prom
    has_fresh_prom_tok = (
        prometheus_auth_token is not None
        and "..." not in prometheus_auth_token
        and "****" not in prometheus_auth_token
    )
    if has_fresh_prom_tok:
        cfg["prometheus_auth_token"] = prometheus_auth_token.strip()
    elif (
        old_prom
        and cfg.get("prometheus_url") != old_prom
        and urlparse(old_prom).netloc.lower() != urlparse(str(cfg.get("prometheus_url") or "")).netloc.lower()
    ):
        cfg["prometheus_auth_token"] = ""

    if loki_enabled is not None:
        cfg["loki_enabled"] = bool(loki_enabled)
    if loki_url is not None:
        clean_loki = loki_url.strip().rstrip("/")
        if clean_loki:
            validator_fn(clean_loki, allow_local_ollama=False)
        cfg["loki_url"] = clean_loki
    has_fresh_loki_tok = (
        loki_auth_token is not None
        and "..." not in loki_auth_token
        and "****" not in loki_auth_token
    )
    if has_fresh_loki_tok:
        cfg["loki_auth_token"] = loki_auth_token.strip()
    elif (
        old_loki
        and cfg.get("loki_url") != old_loki
        and urlparse(old_loki).netloc.lower() != urlparse(str(cfg.get("loki_url") or "")).netloc.lower()
    ):
        cfg["loki_auth_token"] = ""

    if query_window_minutes is not None:
        cfg["query_window_minutes"] = min(max(int(query_window_minutes), 1), 1440)
    if max_log_lines is not None:
        cfg["max_log_lines"] = min(max(int(max_log_lines), 5), 200)

    to_persist = dict(cfg)
    if to_persist.get("prometheus_auth_token"):
        to_persist["prometheus_auth_token"] = encrypt_secret(to_persist["prometheus_auth_token"])
    if to_persist.get("loki_auth_token"):
        to_persist["loki_auth_token"] = encrypt_secret(to_persist["loki_auth_token"])

    save_org_setting(target_org, OBS_SETTING_KEY, to_persist)
    return get_observability_context_config(target_org)


def _build_bearer_headers(token: Optional[str]) -> dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": "ZelqoraObservabilityContext/1.0"}
    clean_tok = (token or "").strip()
    if clean_tok and "..." not in clean_tok and "****" not in clean_tok:
        headers["Authorization"] = f"Bearer {clean_tok}"
    return headers


def _extract_prom_scalar(payload: Any) -> Optional[float]:
    """Extracts the first numeric sample value from a Prometheus instant query response."""
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return None
    data = payload.get("data")
    if not isinstance(data, dict):
        return None
    results = data.get("result")
    if not isinstance(results, list) or not results:
        return None
    first = results[0] if isinstance(results[0], dict) else {}
    val = first.get("value")
    if isinstance(val, list) and len(val) >= 2:
        try:
            return round(float(val[1]), 4)
        except (TypeError, ValueError):
            return None
    return None


async def query_prometheus_pod_metrics(
    *,
    prometheus_url: str,
    auth_token: Optional[str] = None,
    namespace: str = "default",
    pod_name: str = "workload",
    window_minutes: int = 15,
    client_cls: Any = None,
) -> dict[str, Any]:
    """Queries Prometheus `/api/v1/query` for pod CPU usage rate, working-set memory (MB), and restart delta."""
    clean_base = (prometheus_url or "").strip().rstrip("/")
    if not clean_base:
        return {"ok": False, "error": "prometheus_url not configured"}

    ns = sanitize_label_value(namespace, "default")
    pod = sanitize_label_value(pod_name, "workload")
    win = min(max(int(window_minutes or 15), 1), 1440)
    endpoint = f"{clean_base}/api/v1/query"
    headers = _build_bearer_headers(auth_token)

    # container!="" leaves out the pod's own total, which would count every container twice.
    queries = {
        "cpu_cores_rate": f'sum(rate(container_cpu_usage_seconds_total{{namespace="{ns}",pod="{pod}",container!=""}}[{win}m]))',
        "memory_working_set_mb": f'sum(container_memory_working_set_bytes{{namespace="{ns}",pod="{pod}",container!=""}}) / 1048576',
        "restarts_delta": f'sum(increase(kube_pod_container_status_restarts_total{{namespace="{ns}",pod="{pod}"}}[{win}m]))',
    }

    metrics: dict[str, Optional[float]] = {
        "cpu_cores_rate": None,
        "memory_working_set_mb": None,
        "restarts_delta": None,
    }
    try:
        validate_outbound_url(clean_base, allow_local_ollama=False)
        async with safe_async_http_client(
            endpoint,
            timeout=4.0,
            allow_local_ollama=False,
            client_cls=client_cls or httpx.AsyncClient,
        ) as client:
            for key, promql in queries.items():
                resp = await client.get(endpoint, params={"query": promql}, headers=headers)
                if resp.status_code == 200:
                    metrics[key] = _extract_prom_scalar(resp.json())
        has_any = any(v is not None for v in metrics.values())
        return {
            "ok": has_any,
            "window_minutes": win,
            "namespace": ns,
            "pod_name": pod,
            **metrics,
        }
    except Exception as exc:
        logger.warning("Prometheus context query failed for %s/%s: %s", ns, pod, exc)
        metrics_registry.inc_error("observability_context_prometheus")
        return {"ok": False, "error": str(exc), **metrics}


_TREND_POINTS = 12


def _prom_series(payload: Any) -> list[float]:
    """The values of the first series of a Prometheus range query, oldest first."""
    data = payload.get("data") if isinstance(payload, dict) and payload.get("status") == "success" else None
    result = data.get("result") if isinstance(data, dict) else None
    first = result[0] if isinstance(result, list) and result and isinstance(result[0], dict) else {}
    values: list[float] = []
    for pair in first.get("values") or []:
        try:
            value = float(pair[1])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if math.isfinite(value):
            values.append(value)
    return values


async def query_prometheus_pod_trend(
    *,
    prometheus_url: str,
    auth_token: Optional[str] = None,
    namespace: str,
    pod_name: str,
    window_minutes: int,
    client_cls: Any = None,
) -> Optional[dict[str, list[float]]]:
    """A pod's memory (MiB), CPU (cores) and memory limit (MiB) over the window, in about a dozen points, oldest
    first. None when Prometheus couldn't be read."""
    clean_base = (prometheus_url or "").strip().rstrip("/")
    ns = sanitize_label_value(namespace, "default")
    pod = sanitize_label_value(pod_name, "workload")
    win = min(max(int(window_minutes), 5), 1440)
    endpoint = f"{clean_base}/api/v1/query_range"
    end = int(time.time())
    step = max(win * 60 // _TREND_POINTS, 15)
    # container!="" leaves out the pod's own total, which would count every container twice.
    labels = f'namespace="{ns}",pod="{pod}",container!=""'
    queries = {
        "memory_mib": f"sum(container_memory_working_set_bytes{{{labels}}}) / 1048576",
        "cpu_cores": f"sum(rate(container_cpu_usage_seconds_total{{{labels}}}[5m]))",
        "memory_limit_mib": f'sum(kube_pod_container_resource_limits{{{labels},resource="memory"}}) / 1048576',
    }
    try:
        validate_outbound_url(clean_base, allow_local_ollama=False)
        trend: dict[str, list[float]] = {}
        async with safe_async_http_client(
            endpoint, timeout=4.0, allow_local_ollama=False, client_cls=client_cls or httpx.AsyncClient
        ) as client:
            for key, promql in queries.items():
                params = {"query": promql, "start": str(end - win * 60), "end": str(end), "step": str(step)}
                resp = await client.get(endpoint, params=params, headers=_build_bearer_headers(auth_token))
                if resp.status_code != 200:
                    logger.warning("Prometheus answered HTTP %s for the usage of %s/%s", resp.status_code, ns, pod)
                    return None
                trend[key] = _prom_series(resp.json())
        return trend
    except Exception as exc:
        logger.warning("Prometheus usage query failed for %s/%s: %s", ns, pod, exc)
        metrics_registry.inc_error("observability_context_prometheus")
        return None


async def search_pod_logs(
    *, org_id: str, namespace: str, pod_name: str, minutes: int, contains: str = "", max_lines: int = 60, client_cls: Any = None
) -> Optional[list[str]]:
    """A pod's log lines from the organization's Loki, oldest first; None when Loki couldn't be read."""
    cfg = _resolve_raw_obs_config(org_id)
    result = await query_loki_pod_logs(
        loki_url=str(cfg.get("loki_url") or ""),
        auth_token=str(cfg.get("loki_auth_token") or ""),
        namespace=namespace,
        pod_name=pod_name,
        window_minutes=minutes,
        max_lines=max_lines,
        contains=contains,
        client_cls=client_cls,
    )
    return None if "error" in result or "status_code" in result else list(result.get("lines") or [])


async def pod_usage_trend(
    *, org_id: str, namespace: str, pod_name: str, minutes: int, client_cls: Any = None
) -> Optional[dict[str, list[float]]]:
    """query_prometheus_pod_trend with the organization's Prometheus."""
    cfg = _resolve_raw_obs_config(org_id)
    return await query_prometheus_pod_trend(
        prometheus_url=str(cfg.get("prometheus_url") or ""),
        auth_token=str(cfg.get("prometheus_auth_token") or ""),
        namespace=namespace,
        pod_name=pod_name,
        window_minutes=minutes,
        client_cls=client_cls,
    )


async def query_loki_pod_logs(
    *,
    loki_url: str,
    auth_token: Optional[str] = None,
    namespace: str = "default",
    pod_name: str = "workload",
    window_minutes: int = 15,
    max_lines: int = 30,
    contains: str = "",
    client_cls: Any = None,
) -> dict[str, Any]:
    """Queries Loki `/loki/api/v1/query_range` for historical container log lines of a pod, with `contains` only those
    with that exact text."""
    clean_base = (loki_url or "").strip().rstrip("/")
    if not clean_base:
        return {"ok": False, "lines": [], "error": "loki_url not configured"}

    ns = sanitize_label_value(namespace, "default")
    pod = sanitize_label_value(pod_name, "workload")
    win = min(max(int(window_minutes or 15), 1), 1440)
    limit = min(max(int(max_lines or 30), 5), 200)
    endpoint = f"{clean_base}/loki/api/v1/query_range"
    headers = _build_bearer_headers(auth_token)

    now_ns = int(time.time() * 1_000_000_000)
    start_ns = now_ns - int(win * 60 * 1_000_000_000)
    logql = f'{{namespace="{ns}",pod="{pod}"}}'
    if contains:
        # A JSON string is a valid LogQL string: quotes, backslashes and line breaks in the text stay text.
        logql += f" |= {json.dumps(contains, ensure_ascii=False)}"

    try:
        validate_outbound_url(clean_base, allow_local_ollama=False)
        async with safe_async_http_client(
            endpoint,
            timeout=4.0,
            allow_local_ollama=False,
            client_cls=client_cls or httpx.AsyncClient,
        ) as client:
            resp = await client.get(
                endpoint,
                params={
                    "query": logql,
                    "start": str(start_ns),
                    "end": str(now_ns),
                    "limit": str(limit),
                    "direction": "BACKWARD",
                },
                headers=headers,
            )
            if resp.status_code != 200:
                return {"ok": False, "lines": [], "status_code": resp.status_code}

            body = resp.json()
            entries: list[tuple[int, str]] = []
            for stream in (body.get("data") or {}).get("result") or []:
                if not isinstance(stream, dict):
                    continue
                for pair in stream.get("values") or []:
                    if isinstance(pair, list) and len(pair) >= 2:
                        try:
                            ts_val = int(pair[0])
                        except (TypeError, ValueError):
                            ts_val = 0
                        line_str = str(pair[1] or "").strip()
                        if line_str:
                            entries.append((ts_val, line_str))

            entries.sort(key=lambda item: item[0])
            # The agent masks the lines it sends; these come straight from the log store. Masked together, because a
            # private key spans several lines.
            lines = redact_sensitive_strings("\n".join(text for _, text in entries[-limit:])).splitlines()
            return {
                "ok": len(lines) > 0,
                "window_minutes": win,
                "line_count": len(lines),
                "lines": lines,
            }
    except Exception as exc:
        logger.warning("Loki context query failed for %s/%s: %s", ns, pod, exc)
        metrics_registry.inc_error("observability_context_loki")
        return {"ok": False, "lines": [], "error": str(exc)}


async def fetch_pod_observability_context(
    *,
    org_id: Optional[str] = None,
    namespace: str = "default",
    pod_name: str = "workload",
    client_cls: Any = None,
) -> dict[str, Any]:
    """Fetches combined Prometheus metrics & Loki historical logs for a pod when enabled for the organization."""
    cfg = _resolve_raw_obs_config(org_id)
    prom_enabled = bool(cfg.get("prometheus_enabled") and str(cfg.get("prometheus_url") or "").strip())
    loki_enabled = bool(cfg.get("loki_enabled") and str(cfg.get("loki_url") or "").strip())

    if not prom_enabled and not loki_enabled:
        return {
            "enabled": False,
            "prometheus": None,
            "loki": None,
            "event_annotations": [],
            "loki_log_tail": "",
            "prompt_block": "",
        }

    win = int(cfg.get("query_window_minutes") or 15)
    max_lines = int(cfg.get("max_log_lines") or 30)
    prom_res: Optional[dict[str, Any]] = None
    loki_res: Optional[dict[str, Any]] = None
    event_annotations: list[str] = []
    prompt_sections: list[str] = []

    if prom_enabled:
        prom_res = await query_prometheus_pod_metrics(
            prometheus_url=str(cfg["prometheus_url"]),
            auth_token=str(cfg.get("prometheus_auth_token") or ""),
            namespace=namespace,
            pod_name=pod_name,
            window_minutes=win,
            client_cls=client_cls,
        )
        if prom_res.get("ok"):
            parts = []
            if prom_res.get("cpu_cores_rate") is not None:
                parts.append(f"cpu_rate={prom_res['cpu_cores_rate']} cores")
            if prom_res.get("memory_working_set_mb") is not None:
                parts.append(f"working_set_mem={prom_res['memory_working_set_mb']} MB")
            if prom_res.get("restarts_delta") is not None:
                parts.append(f"restarts_delta={prom_res['restarts_delta']}")
            if parts:
                summary_line = f"[Prometheus {win}m] " + ", ".join(parts)
                event_annotations.append(summary_line)
                prompt_sections.append(f"Prometheus Time-Series ({win}m window): {', '.join(parts)}")

    loki_log_tail = ""
    if loki_enabled:
        loki_res = await query_loki_pod_logs(
            loki_url=str(cfg["loki_url"]),
            auth_token=str(cfg.get("loki_auth_token") or ""),
            namespace=namespace,
            pod_name=pod_name,
            window_minutes=win,
            max_lines=max_lines,
            client_cls=client_cls,
        )
        lines = loki_res.get("lines") or []
        if lines:
            loki_log_tail = "\n".join(lines)[-2000:]
            event_annotations.append(f"[Loki {win}m] Retrieved {len(lines)} historical log lines")
            prompt_sections.append(f"Loki Historical Logs ({len(lines)} lines, last {win}m):\n```\n{loki_log_tail}\n```")

    return {
        "enabled": True,
        "prometheus": prom_res,
        "loki": loki_res,
        "event_annotations": event_annotations,
        "loki_log_tail": loki_log_tail,
        "prompt_block": "\n".join(prompt_sections),
    }


def with_observability(
    log_tail: Optional[str], events: list[str], context: Optional[dict[str, Any]]
) -> tuple[Optional[str], list[str]]:
    """The pod's log and events with what Loki and Prometheus add, for the built-in diagnosis, which reads only those two.
    The AI gets the pod's own and the context's `prompt_block` instead: with both, it would read the same lines twice."""
    if not context:
        return log_tail, events
    loki = context.get("loki_log_tail") or ""
    if loki:
        log_tail = f"{log_tail}\n{loki}".strip()[-2000:] if log_tail else loki
    return log_tail, [*events, *(context.get("event_annotations") or [])]


async def verify_observability_connections(
    *,
    org_id: Optional[str] = None,
    prometheus_url: Optional[str] = None,
    prometheus_auth_token: Optional[str] = None,
    loki_url: Optional[str] = None,
    loki_auth_token: Optional[str] = None,
    client_cls: Any = None,
) -> dict[str, Any]:
    """Probes Prometheus and/or Loki endpoints to verify reachability, credentials, and latency."""
    saved_cfg = _resolve_raw_obs_config(org_id)
    saved_prom = str(saved_cfg.get("prometheus_url") or "").strip().rstrip("/")
    saved_loki = str(saved_cfg.get("loki_url") or "").strip().rstrip("/")
    prom_target = (prometheus_url if prometheus_url is not None else saved_prom).strip().rstrip("/")
    loki_target = (loki_url if loki_url is not None else saved_loki).strip().rstrip("/")

    prom_tok = prometheus_auth_token
    if not prom_tok or "..." in prom_tok or "****" in prom_tok:
        prom_tok = str(saved_cfg.get("prometheus_auth_token") or "") if (prom_target and prom_target == saved_prom) else ""

    loki_tok = loki_auth_token
    if not loki_tok or "..." in loki_tok or "****" in loki_tok:
        loki_tok = str(saved_cfg.get("loki_auth_token") or "") if (loki_target and loki_target == saved_loki) else ""

    results: dict[str, Any] = {"prometheus": None, "loki": None}

    if prom_target:
        validate_outbound_url(prom_target, allow_local_ollama=False)
        probe_url = f"{prom_target}/api/v1/query"
        start = time.perf_counter()
        try:
            async with safe_async_http_client(
                probe_url,
                timeout=4.0,
                allow_local_ollama=False,
                client_cls=client_cls or httpx.AsyncClient,
            ) as client:
                resp = await client.get(probe_url, params={"query": "up"}, headers=_build_bearer_headers(prom_tok))
                latency_ms = round((time.perf_counter() - start) * 1000.0, 1)
                ok = resp.status_code == 200
                results["prometheus"] = {
                    "reachable": ok,
                    "status_code": resp.status_code,
                    "latency_ms": latency_ms,
                    "message": f"Prometheus reachable ({latency_ms}ms)" if ok else f"HTTP {resp.status_code}",
                }
        except Exception as exc:
            results["prometheus"] = {
                "reachable": False,
                "status_code": None,
                "latency_ms": round((time.perf_counter() - start) * 1000.0, 1),
                "message": f"Prometheus unreachable: {exc}",
            }

    if loki_target:
        validate_outbound_url(loki_target, allow_local_ollama=False)
        probe_url = f"{loki_target}/loki/api/v1/labels"
        start = time.perf_counter()
        try:
            async with safe_async_http_client(
                probe_url,
                timeout=4.0,
                allow_local_ollama=False,
                client_cls=client_cls or httpx.AsyncClient,
            ) as client:
                resp = await client.get(probe_url, headers=_build_bearer_headers(loki_tok))
                latency_ms = round((time.perf_counter() - start) * 1000.0, 1)
                ok = resp.status_code == 200
                results["loki"] = {
                    "reachable": ok,
                    "status_code": resp.status_code,
                    "latency_ms": latency_ms,
                    "message": f"Loki reachable ({latency_ms}ms)" if ok else f"HTTP {resp.status_code}",
                }
        except Exception as exc:
            results["loki"] = {
                "reachable": False,
                "status_code": None,
                "latency_ms": round((time.perf_counter() - start) * 1000.0, 1),
                "message": f"Loki unreachable: {exc}",
            }

    if not prom_target and not loki_target:
        return {
            "success": False,
            "message": "No Prometheus or Loki URL provided to verify.",
            **results,
        }

    overall_ok = any(
        isinstance(v, dict) and v.get("reachable") is True for v in (results["prometheus"], results["loki"])
    ) and all(
        v.get("reachable") is True for v in (results["prometheus"], results["loki"]) if isinstance(v, dict)
    )
    return {
        "success": overall_ok,
        **results,
    }
