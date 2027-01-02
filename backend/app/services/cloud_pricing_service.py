"""Live Cloud Pricing API service for Cost Radar (Azure Retail Prices, AWS Price List SigV4, GCP Cloud Billing, and OpenCost) with 6h TTL cache and static fallback."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlencode, urlparse

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.egress import safe_async_http_client, validate_outbound_url
from app.db.models import ClusterDB, UserDB, load_org_setting, save_org_setting
from app.services.audit import record_audit_event
from app.services.organizations import require_org_id

logger = logging.getLogger("zelqora.cloud_pricing")

CLOUD_PRICING_SETTING_KEY = "cloud_pricing_config"
PRICING_CACHE_TTL_SECONDS = 6 * 3600  # 6 hours
HOURS_PER_MONTH = 730.0

STATIC_PROVIDER_RATES: dict[str, dict[str, Any]] = {
    "aws": {"cpu_core_usd": 31.5, "mem_gb_usd": 4.2, "storage_gb_usd": 0.10, "label": "AWS EKS", "source": "CLOUD_LIST_RATES"},
    "aks": {"cpu_core_usd": 29.0, "mem_gb_usd": 3.9, "storage_gb_usd": 0.10, "label": "Azure AKS", "source": "CLOUD_LIST_RATES"},
    "gke": {"cpu_core_usd": 28.5, "mem_gb_usd": 3.8, "storage_gb_usd": 0.10, "label": "Google GKE", "source": "CLOUD_LIST_RATES"},
    "default": {
        "cpu_core_usd": 24.0,
        "mem_gb_usd": 3.5,
        "storage_gb_usd": 0.10,
        "label": "Standard Cloud Compute",
        "source": "CLOUD_LIST_RATES",
    },
}

AWS_REGION_LOCATION_NAMES: dict[str, str] = {
    "us-east-1": "US East (N. Virginia)",
    "us-east-2": "US East (Ohio)",
    "us-west-1": "US West (N. California)",
    "us-west-2": "US West (Oregon)",
    "ca-central-1": "Canada (Central)",
    "eu-west-1": "EU (Ireland)",
    "eu-west-2": "EU (London)",
    "eu-west-3": "EU (Paris)",
    "eu-central-1": "EU (Frankfurt)",
    "eu-north-1": "EU (Stockholm)",
    "ap-south-1": "Asia Pacific (Mumbai)",
    "ap-southeast-1": "Asia Pacific (Singapore)",
    "ap-southeast-2": "Asia Pacific (Sydney)",
    "ap-northeast-1": "Asia Pacific (Tokyo)",
    "ap-northeast-2": "Asia Pacific (Seoul)",
    "sa-east-1": "South America (Sao Paulo)",
}

DEFAULT_CLOUD_PRICING_CONFIG: dict[str, Any] = {
    "live_pricing_enabled": False,
    "azure_live_enabled": True,
    "azure_region": "eastus",
    "aws_live_enabled": False,
    "aws_region": "us-east-1",
    "aws_access_key_id": "",
    "aws_secret_access_key": "",
    "gcp_live_enabled": False,
    "gcp_region": "us-central1",
    "gcp_billing_api_key": "",
    "opencost_enabled": False,
    "opencost_url": "",
    "opencost_token": "",
}

# Cache key: (org_id, provider_key, region) -> (expires_monotonic, rate_dict, fetched_iso)
_LIVE_RATE_CACHE: dict[tuple[str, str, str], tuple[float, dict[str, Any], str]] = {}


def _mask_secret(val: str | None) -> str:
    if not val:
        return ""
    s = str(val).strip()
    if len(s) <= 8:
        return "••••••••"
    return f"{s[:4]}...{s[-4:]}"


def get_org_cloud_pricing_config_raw(db: Optional[Session], org_id: str) -> dict[str, Any]:
    target_org = require_org_id(org_id)
    saved = load_org_setting(target_org, CLOUD_PRICING_SETTING_KEY, DEFAULT_CLOUD_PRICING_CONFIG, db=db)
    cfg = {**DEFAULT_CLOUD_PRICING_CONFIG, **(saved or {})}
    for sec_key in ("aws_secret_access_key", "gcp_billing_api_key", "opencost_token"):
        if cfg.get(sec_key):
            cfg[sec_key] = decrypt_secret(str(cfg[sec_key])) or ""
    cfg["live_pricing_enabled"] = bool(cfg.get("live_pricing_enabled", False))
    cfg["azure_live_enabled"] = bool(cfg.get("azure_live_enabled", True))
    cfg["aws_live_enabled"] = bool(cfg.get("aws_live_enabled", False))
    cfg["gcp_live_enabled"] = bool(cfg.get("gcp_live_enabled", False))
    cfg["opencost_enabled"] = bool(cfg.get("opencost_enabled", False))
    cfg["azure_region"] = str(cfg.get("azure_region") or "eastus").strip().lower() or "eastus"
    cfg["aws_region"] = str(cfg.get("aws_region") or "us-east-1").strip().lower() or "us-east-1"
    cfg["gcp_region"] = str(cfg.get("gcp_region") or "us-central1").strip().lower() or "us-central1"
    cfg["opencost_url"] = str(cfg.get("opencost_url") or "").strip().rstrip("/")
    return cfg


def get_org_cloud_pricing_config_masked(db: Session, org_id: str) -> dict[str, Any]:
    cfg = get_org_cloud_pricing_config_raw(db, org_id)
    return {
        "org_id": org_id,
        "live_pricing_enabled": cfg["live_pricing_enabled"],
        "azure_live_enabled": cfg["azure_live_enabled"],
        "azure_region": cfg["azure_region"],
        "aws_live_enabled": cfg["aws_live_enabled"],
        "aws_region": cfg["aws_region"],
        "aws_access_key_id": cfg["aws_access_key_id"],
        "has_aws_secret_key": bool(cfg["aws_secret_access_key"]),
        "masked_aws_secret_key": _mask_secret(cfg["aws_secret_access_key"]),
        "gcp_live_enabled": cfg["gcp_live_enabled"],
        "gcp_region": cfg["gcp_region"],
        "has_gcp_billing_api_key": bool(cfg["gcp_billing_api_key"]),
        "masked_gcp_billing_api_key": _mask_secret(cfg["gcp_billing_api_key"]),
        "opencost_enabled": cfg["opencost_enabled"],
        "opencost_url": cfg["opencost_url"],
        "has_opencost_token": bool(cfg["opencost_token"]),
        "masked_opencost_token": _mask_secret(cfg["opencost_token"]),
    }


def save_org_cloud_pricing_config(
    db: Session,
    *,
    org_id: str,
    payload: dict[str, Any],
    actor: UserDB,
    client_ip: str | None = None,
) -> dict[str, Any]:
    existing = get_org_cloud_pricing_config_raw(db, org_id)
    opencost_url = str(payload.get("opencost_url", existing["opencost_url"]) or "").strip().rstrip("/")
    if opencost_url:
        try:
            validate_outbound_url(opencost_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid OpenCost URL: {exc}") from exc

    def _keep_or_replace(incoming: Any, prev: str, *, clear_on_change: bool = False) -> str:
        if incoming is None:
            return "" if clear_on_change else prev
        s = str(incoming).strip()
        if "..." in s or "••" in s or "****" in s:
            return "" if clear_on_change else prev
        return s

    old_oc_url = existing["opencost_url"]
    oc_host_changed = (
        bool(old_oc_url)
        and opencost_url != old_oc_url
        and urlparse(old_oc_url).netloc.lower() != urlparse(opencost_url).netloc.lower()
    )
    new_aws_ak = str(payload.get("aws_access_key_id", existing["aws_access_key_id"]) or "").strip()
    aws_ak_changed = bool(existing["aws_access_key_id"]) and new_aws_ak != existing["aws_access_key_id"]

    aws_secret = _keep_or_replace(
        payload.get("aws_secret_access_key"),
        existing["aws_secret_access_key"],
        clear_on_change=aws_ak_changed,
    )
    gcp_key = _keep_or_replace(payload.get("gcp_billing_api_key"), existing["gcp_billing_api_key"])
    oc_tok = _keep_or_replace(
        payload.get("opencost_token"),
        existing["opencost_token"],
        clear_on_change=oc_host_changed,
    )

    to_persist = {
        "live_pricing_enabled": bool(payload.get("live_pricing_enabled", existing["live_pricing_enabled"])),
        "azure_live_enabled": bool(payload.get("azure_live_enabled", existing["azure_live_enabled"])),
        "azure_region": str(payload.get("azure_region", existing["azure_region"]) or "eastus").strip().lower(),
        "aws_live_enabled": bool(payload.get("aws_live_enabled", existing["aws_live_enabled"])),
        "aws_region": str(payload.get("aws_region", existing["aws_region"]) or "us-east-1").strip().lower(),
        "aws_access_key_id": new_aws_ak,
        "aws_secret_access_key": encrypt_secret(aws_secret) if aws_secret else "",
        "gcp_live_enabled": bool(payload.get("gcp_live_enabled", existing["gcp_live_enabled"])),
        "gcp_region": str(payload.get("gcp_region", existing["gcp_region"]) or "us-central1").strip().lower(),
        "gcp_billing_api_key": encrypt_secret(gcp_key) if gcp_key else "",
        "opencost_enabled": bool(payload.get("opencost_enabled", existing["opencost_enabled"])),
        "opencost_url": opencost_url,
        "opencost_token": encrypt_secret(oc_tok) if oc_tok else "",
    }
    save_org_setting(org_id, CLOUD_PRICING_SETTING_KEY, to_persist, db=db)

    # Evict cached rates for this org so next read reflects new config
    for k in [k for k in list(_LIVE_RATE_CACHE.keys()) if k[0] == org_id]:
        _LIVE_RATE_CACHE.pop(k, None)

    record_audit_event(
        db,
        action="COST_RADAR_PRICING_CONFIG_UPDATE",
        org_id=org_id,
        actor_id=actor.id,
        actor_email=actor.email,
        target=f"cloud-pricing:{org_id}",
        result="SUCCESS",
        ip_address=client_ip,
        details=f"live_enabled={to_persist['live_pricing_enabled']}, azure={to_persist['azure_live_enabled']}, aws={to_persist['aws_live_enabled']}, gcp={to_persist['gcp_live_enabled']}",
    )
    return get_org_cloud_pricing_config_masked(db, org_id)


def _derive_vcpu_and_mem_monthly_from_4x16_hourly(hourly_usd: float, label: str, region: str, provider_api: str) -> dict[str, Any]:
    """Splits a 4-vCPU / 16-GiB general-purpose VM hourly rate into monthly $/vCPU and $/GiB-RAM (FinOps 75%/25% split)."""
    monthly_vm = hourly_usd * HOURS_PER_MONTH
    cpu_core_usd = round((monthly_vm * 0.75) / 4.0, 2)
    mem_gb_usd = round((monthly_vm * 0.25) / 16.0, 2)
    return {
        "cpu_core_usd": max(1.0, cpu_core_usd),
        "mem_gb_usd": max(0.2, mem_gb_usd),
        "storage_gb_usd": 0.10,
        "label": label,
        "region": region,
        "source": "LIVE_API",
        "provider_api": provider_api,
    }


async def fetch_azure_live_rates(region: str = "eastus") -> Optional[dict[str, Any]]:
    """Queries the public Microsoft Azure Retail Prices REST API for Standard_D4s_v5 Linux Consumption rates."""
    clean_region = "".join(ch for ch in (region or "eastus").lower() if ch.isalnum() or ch == "-") or "eastus"
    odata_filter = (
        f"serviceName eq 'Virtual Machines' and armRegionName eq '{clean_region}' "
        "and armSkuName eq 'Standard_D4s_v5' and priceType eq 'Consumption'"
    )
    url = f"https://prices.azure.com/api/retail/prices?{urlencode({'$filter': odata_filter})}"
    try:
        validate_outbound_url(url)
        async with safe_async_http_client(url, timeout=4.0) as client:
            resp = await client.get(url, headers={"Accept": "application/json"})
        if resp.status_code != 200:
            return None
        items = (resp.json() or {}).get("Items") or []
        for item in items:
            if not isinstance(item, dict):
                continue
            prod_name = str(item.get("productName") or "")
            sku_name = str(item.get("skuName") or "")
            if "Windows" in prod_name or "Spot" in sku_name or "Low Priority" in sku_name:
                continue
            hourly = float(item.get("retailPrice") or item.get("unitPrice") or 0.0)
            if hourly > 0:
                return _derive_vcpu_and_mem_monthly_from_4x16_hourly(
                    hourly,
                    label="Azure AKS",
                    region=clean_region,
                    provider_api="prices.azure.com",
                )
    except Exception as exc:
        logger.debug("Azure Retail Prices API lookup failed (%s): %s", clean_region, exc)
    return None


def _sign_aws_sigv4_headers(
    *,
    access_key: str,
    secret_key: str,
    host: str,
    amz_target: str,
    body_bytes: bytes,
    region: str = "us-east-1",
    service: str = "pricing",
    now_dt: Optional[datetime] = None,
) -> dict[str, str]:
    """Computes pure-stdlib AWS SigV4 headers for AWS JSON-RPC POST requests."""
    dt = now_dt or datetime.now(timezone.utc)
    amz_date = dt.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = dt.strftime("%Y%m%d")
    content_type = "application/x-amz-json-1.1"
    payload_hash = hashlib.sha256(body_bytes).hexdigest()

    canonical_headers = (
        f"content-type:{content_type}\n"
        f"host:{host}\n"
        f"x-amz-date:{amz_date}\n"
        f"x-amz-target:{amz_target}\n"
    )
    signed_headers = "content-type;host;x-amz-date;x-amz-target"
    canonical_request = f"POST\n/\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"

    algorithm = "AWS4-HMAC-SHA256"
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = (
        f"{algorithm}\n{amz_date}\n{credential_scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )

    def _sign(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    k_date = _sign(f"AWS4{secret_key}".encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, service)
    k_signing = _sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    auth_header = (
        f"{algorithm} Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return {
        "Content-Type": content_type,
        "Host": host,
        "X-Amz-Date": amz_date,
        "X-Amz-Target": amz_target,
        "Authorization": auth_header,
    }


async def fetch_aws_live_rates(
    region: str,
    access_key_id: str,
    secret_access_key: str,
) -> Optional[dict[str, Any]]:
    """Queries AWS Price List Service GetProducts API (SigV4) for m6i.xlarge Linux On-Demand pricing."""
    if not access_key_id or not secret_access_key:
        return None
    clean_region = (region or "us-east-1").strip().lower()
    location = AWS_REGION_LOCATION_NAMES.get(clean_region)
    if not location:
        logger.warning(
            "AWS region '%s' has no Price List location mapping; falling back to static list rates instead of us-east-1 pricing.",
            clean_region,
        )
        return None
    endpoint = "https://api.pricing.us-east-1.amazonaws.com/"
    payload = {
        "ServiceCode": "AmazonEC2",
        "MaxResults": 5,
        "Filters": [
            {"Type": "TERM_MATCH", "Field": "instanceType", "Value": "m6i.xlarge"},
            {"Type": "TERM_MATCH", "Field": "operatingSystem", "Value": "Linux"},
            {"Type": "TERM_MATCH", "Field": "tenancy", "Value": "Shared"},
            {"Type": "TERM_MATCH", "Field": "preInstalledSw", "Value": "NA"},
            {"Type": "TERM_MATCH", "Field": "capacitystatus", "Value": "Used"},
            {"Type": "TERM_MATCH", "Field": "location", "Value": location},
        ],
    }
    body_bytes = json.dumps(payload).encode("utf-8")
    headers = _sign_aws_sigv4_headers(
        access_key=access_key_id,
        secret_key=secret_access_key,
        host="api.pricing.us-east-1.amazonaws.com",
        amz_target="AWSPriceListService.GetProducts",
        body_bytes=body_bytes,
    )
    try:
        validate_outbound_url(endpoint)
        async with safe_async_http_client(endpoint, timeout=4.5) as client:
            resp = await client.post(endpoint, content=body_bytes, headers=headers)
        if resp.status_code != 200:
            return None
        price_list = (resp.json() or {}).get("PriceList") or []
        for raw_entry in price_list:
            entry = json.loads(raw_entry) if isinstance(raw_entry, str) else raw_entry
            if not isinstance(entry, dict):
                continue
            on_demand = ((entry.get("terms") or {}).get("OnDemand") or {})
            for term in on_demand.values():
                for dim in ((term or {}).get("priceDimensions") or {}).values():
                    usd_str = ((dim or {}).get("pricePerUnit") or {}).get("USD")
                    hourly = float(usd_str or 0.0)
                    if hourly > 0:
                        res = _derive_vcpu_and_mem_monthly_from_4x16_hourly(
                            hourly,
                            label="AWS EKS",
                            region=clean_region,
                            provider_api="api.pricing.us-east-1.amazonaws.com",
                        )
                        res["storage_gb_usd"] = 0.08
                        return res
    except Exception as exc:
        logger.debug("AWS Price List API lookup failed (%s): %s", clean_region, exc)
    return None


async def fetch_gcp_live_rates(region: str, api_key: str) -> Optional[dict[str, Any]]:
    """Queries Google Cloud Billing Catalog REST API v1 (with bounded pagination) for N2/E2 Core & RAM On-Demand SKUs in `region`."""
    if not api_key:
        return None
    clean_region = (region or "us-central1").strip().lower()
    base_sku_url = "https://cloudbilling.googleapis.com/v1/services/6F81-5844-456A/skus"
    try:
        validate_outbound_url(base_sku_url)
        cpu_hourly: Optional[float] = None
        ram_hourly: Optional[float] = None
        page_token: Optional[str] = None

        async with safe_async_http_client(base_sku_url, timeout=4.5) as client:
            for _ in range(5):
                params: dict[str, Any] = {"pageSize": 500}
                if page_token:
                    params["pageToken"] = page_token
                url = f"{base_sku_url}?{urlencode(params)}"
                resp = await client.get(url, headers={"Accept": "application/json", "X-Goog-Api-Key": api_key})
                if resp.status_code != 200:
                    return None
                body = resp.json() or {}
                skus = body.get("skus") or []
                for sku in skus:
                    if not isinstance(sku, dict):
                        continue
                    cat = sku.get("category") or {}
                    if cat.get("usageType") != "OnDemand":
                        continue
                    regions = sku.get("serviceRegions") or []
                    if clean_region not in regions:
                        continue
                    desc = str(sku.get("description") or "").lower()
                    pricing_info = sku.get("pricingInfo") or []
                    if not pricing_info:
                        continue
                    rates = (((pricing_info[0].get("pricingExpression") or {}).get("tieredRates")) or [])
                    if not rates:
                        continue
                    up = rates[-1].get("unitPrice") or {}
                    hourly = float(up.get("units") or 0) + (float(up.get("nanos") or 0) / 1_000_000_000.0)
                    if hourly <= 0:
                        continue
                    if ("n2 instance core" in desc or "e2 instance core" in desc) and cpu_hourly is None:
                        cpu_hourly = hourly
                    elif ("n2 instance ram" in desc or "e2 instance ram" in desc) and ram_hourly is None:
                        ram_hourly = hourly
                    if cpu_hourly and ram_hourly:
                        break
                if cpu_hourly and ram_hourly:
                    break
                page_token = body.get("nextPageToken")
                if not page_token:
                    break

        if cpu_hourly and ram_hourly:
            return {
                "cpu_core_usd": round(cpu_hourly * HOURS_PER_MONTH, 2),
                "mem_gb_usd": round(ram_hourly * HOURS_PER_MONTH, 2),
                "storage_gb_usd": 0.10,
                "label": "Google GKE",
                "region": clean_region,
                "source": "LIVE_API",
                "provider_api": "cloudbilling.googleapis.com",
            }
    except Exception as exc:
        logger.debug("GCP Cloud Billing API lookup failed (%s): %s", clean_region, exc)
    return None


async def fetch_opencost_live_rates(opencost_url: str, opencost_token: str = "") -> Optional[dict[str, Any]]:
    """Queries an OpenCost / custom FinOps JSON pricing endpoint returning {cpu_hourly_usd, ram_gb_hourly_usd} or {CPU, RAM}."""
    if not opencost_url:
        return None
    base = opencost_url.strip().rstrip("/")
    headers = {"Accept": "application/json"}
    if opencost_token:
        headers["Authorization"] = f"Bearer {opencost_token}"
    try:
        validate_outbound_url(base)
        async with safe_async_http_client(base, timeout=3.5) as client:
            resp = await client.get(base, headers=headers)
        if resp.status_code != 200:
            return None
        body = resp.json() or {}
        data = body.get("data") if isinstance(body.get("data"), dict) else body
        cpu_hr = float(data.get("cpu_hourly_usd") or data.get("CPU") or 0.0)
        ram_hr = float(data.get("ram_gb_hourly_usd") or data.get("RAM") or 0.0)
        storage_hr = float(data.get("storage_gb_hourly_usd") or data.get("storage") or 0.0)
        if cpu_hr > 0 and ram_hr > 0:
            return {
                "cpu_core_usd": round(cpu_hr * HOURS_PER_MONTH, 2),
                "mem_gb_usd": round(ram_hr * HOURS_PER_MONTH, 2),
                "storage_gb_usd": round(storage_hr * HOURS_PER_MONTH, 2) if storage_hr > 0 else 0.10,
                "label": "OpenCost / Custom FinOps",
                "region": "cluster-local",
                "source": "LIVE_API",
                "provider_api": urlparse(base).netloc,
            }
    except Exception as exc:
        logger.debug("OpenCost pricing lookup failed: %s", exc)
    return None


def get_cached_org_provider_rates(org_id: Optional[str]) -> tuple[dict[str, dict[str, Any]], str]:
    """Synchronously returns warm cached live provider rates for `org_id` (falling back to static list rates)."""
    target_org = require_org_id(org_id)
    rates = {k: dict(v) for k, v in STATIC_PROVIDER_RATES.items()}
    now_mono = time.monotonic()
    any_live = False
    for (cached_org, prov_key, _region), (exp_mono, cached_rate, _fetched_at) in list(_LIVE_RATE_CACHE.items()):
        if cached_org == target_org and exp_mono > now_mono:
            rates[prov_key] = dict(cached_rate)
            any_live = True
    return rates, ("LIVE_CLOUD_PRICING_API" if any_live else "CLOUD_LIST_RATES")


async def resolve_org_provider_rates(
    db: Optional[Session],
    org_id: str,
    *,
    force_refresh: bool = False,
) -> tuple[dict[str, dict[str, Any]], str, Optional[str]]:
    """Resolves per-provider rate table (live cached API rates merged over static fallbacks)."""
    target_org = require_org_id(org_id)
    cfg = get_org_cloud_pricing_config_raw(db, target_org)
    rates = {k: dict(v) for k, v in STATIC_PROVIDER_RATES.items()}

    if not cfg["live_pricing_enabled"] and not force_refresh:
        return rates, "CLOUD_LIST_RATES", None

    now_mono = time.monotonic()
    last_refreshed_iso: Optional[str] = None
    any_live = False

    async def _get_or_fetch(prov_key: str, region: str, fetcher) -> None:
        nonlocal any_live, last_refreshed_iso
        cache_key = (target_org, prov_key, region)
        if not force_refresh and cache_key in _LIVE_RATE_CACHE:
            exp_mono, cached_rate, fetched_at = _LIVE_RATE_CACHE[cache_key]
            if exp_mono > now_mono:
                rates[prov_key] = dict(cached_rate)
                any_live = True
                last_refreshed_iso = fetched_at
                return

        live_rate = await fetcher()
        if live_rate:
            if len(_LIVE_RATE_CACHE) >= 256:
                expired = [k for k, (exp, _, _) in _LIVE_RATE_CACHE.items() if exp <= now_mono]
                for k in expired:
                    _LIVE_RATE_CACHE.pop(k, None)
                if len(_LIVE_RATE_CACHE) >= 256:
                    oldest_k = min(_LIVE_RATE_CACHE, key=lambda k: _LIVE_RATE_CACHE[k][0])
                    _LIVE_RATE_CACHE.pop(oldest_k, None)
            fetched_at = datetime.now(timezone.utc).isoformat()
            _LIVE_RATE_CACHE[cache_key] = (now_mono + PRICING_CACHE_TTL_SECONDS, live_rate, fetched_at)
            rates[prov_key] = dict(live_rate)
            any_live = True
            last_refreshed_iso = fetched_at

    tasks = []
    if cfg["azure_live_enabled"]:
        tasks.append(_get_or_fetch("aks", cfg["azure_region"], lambda: fetch_azure_live_rates(cfg["azure_region"])))
    if cfg["aws_live_enabled"] and cfg["aws_access_key_id"] and cfg["aws_secret_access_key"]:
        tasks.append(
            _get_or_fetch(
                "aws",
                cfg["aws_region"],
                lambda: fetch_aws_live_rates(cfg["aws_region"], cfg["aws_access_key_id"], cfg["aws_secret_access_key"]),
            )
        )
    if cfg["gcp_live_enabled"] and cfg["gcp_billing_api_key"]:
        tasks.append(
            _get_or_fetch(
                "gke",
                cfg["gcp_region"],
                lambda: fetch_gcp_live_rates(cfg["gcp_region"], cfg["gcp_billing_api_key"]),
            )
        )
    if cfg["opencost_enabled"] and cfg["opencost_url"]:
        tasks.append(
            _get_or_fetch(
                "opencost",
                "opencost",
                lambda: fetch_opencost_live_rates(cfg["opencost_url"], cfg["opencost_token"]),
            )
        )
    if tasks:
        await asyncio.gather(*tasks)

    pricing_source = "LIVE_CLOUD_PRICING_API" if any_live else "CLOUD_LIST_RATES"
    return rates, pricing_source, last_refreshed_iso


async def get_org_cost_radar_report_service(
    db: Session,
    user: UserDB,
    *,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Computes the tenant-scoped Cost Radar report using live cloud pricing APIs (when enabled) with static fallback."""
    from app.core.rbac import scoped_query
    from app.services.cheaper_requests import apps_to_lower
    from app.services.cost_radar import calculate_idle_cost_leaks

    clusters = scoped_query(db, ClusterDB, user).all()
    org_id = user.org_id
    rates, pricing_source, refreshed_at = await resolve_org_provider_rates(db, org_id, force_refresh=force_refresh)
    report = calculate_idle_cost_leaks(
        clusters,
        provider_rates=rates,
        pricing_source=pricing_source,
    )
    report["rate_catalog"] = rates
    report["last_refreshed_at"] = refreshed_at
    # Part of the same idle cost, so it isn't added to the total.
    report.update(apps_to_lower(db, clusters, rates))
    return report
