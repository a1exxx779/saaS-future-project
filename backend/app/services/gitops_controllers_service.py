"""Argo CD / Flux v2 API integration: their configuration, and the state they report."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.egress import safe_async_http_client, validate_outbound_url
from app.core.security import validate_k8s_name
from app.db.models import UserDB, load_org_setting, save_org_setting
from app.services.audit import record_audit_event
from app.services.organizations import require_org_id

logger = logging.getLogger("zelqora.gitops.controllers")

GITOPS_CONTROLLERS_SETTING_KEY = "gitops_controllers"

DEFAULT_CONTROLLERS_CONFIG: dict[str, Any] = {
    "argocd_enabled": False,
    "argocd_url": "",
    "argocd_token": "",
    "flux_enabled": False,
    "flux_url": "",
    "flux_token": "",
    "flux_namespace": "flux-system",
}


def _mask_token(raw: str | None) -> str:
    if not raw:
        return ""
    s = str(raw).strip()
    if len(s) <= 8:
        return "••••••••"
    return f"{s[:4]}...{s[-4:]}"


def get_org_gitops_controllers_raw(db: Session, org_id: str) -> dict[str, Any]:
    target_org = require_org_id(org_id)
    saved = load_org_setting(target_org, GITOPS_CONTROLLERS_SETTING_KEY, DEFAULT_CONTROLLERS_CONFIG, db=db)
    cfg = {**DEFAULT_CONTROLLERS_CONFIG, **(saved or {})}
    if cfg.get("argocd_token"):
        cfg["argocd_token"] = decrypt_secret(str(cfg["argocd_token"]))
    if cfg.get("flux_token"):
        cfg["flux_token"] = decrypt_secret(str(cfg["flux_token"]))
    cfg["argocd_enabled"] = bool(cfg.get("argocd_enabled", False))
    cfg["argocd_url"] = str(cfg.get("argocd_url") or "").strip().rstrip("/")
    cfg["flux_enabled"] = bool(cfg.get("flux_enabled", False))
    cfg["flux_url"] = str(cfg.get("flux_url") or "").strip().rstrip("/")
    cfg["flux_namespace"] = str(cfg.get("flux_namespace") or "flux-system").strip() or "flux-system"
    return cfg


def get_org_gitops_controllers_masked(db: Session, org_id: str) -> dict[str, Any]:
    cfg = get_org_gitops_controllers_raw(db, org_id)
    return {
        "org_id": org_id,
        "argocd_enabled": cfg["argocd_enabled"],
        "argocd_url": cfg["argocd_url"],
        "has_argocd_token": bool(cfg["argocd_token"]),
        "masked_argocd_token": _mask_token(cfg["argocd_token"]),
        "flux_enabled": cfg["flux_enabled"],
        "flux_url": cfg["flux_url"],
        "flux_namespace": cfg["flux_namespace"],
        "has_flux_token": bool(cfg["flux_token"]),
        "masked_flux_token": _mask_token(cfg["flux_token"]),
    }


def save_org_gitops_controllers_config(
    db: Session,
    *,
    org_id: str,
    payload: dict[str, Any],
    actor: UserDB,
    client_ip: str | None = None,
) -> dict[str, Any]:
    existing = get_org_gitops_controllers_raw(db, org_id)
    argocd_enabled = bool(payload.get("argocd_enabled", existing["argocd_enabled"]))
    argocd_url = str(payload.get("argocd_url", existing["argocd_url"]) or "").strip().rstrip("/")
    flux_enabled = bool(payload.get("flux_enabled", existing["flux_enabled"]))
    flux_url = str(payload.get("flux_url", existing["flux_url"]) or "").strip().rstrip("/")
    flux_ns_raw = str(payload.get("flux_namespace", existing["flux_namespace"]) or "flux-system").strip() or "flux-system"
    try:
        flux_ns = validate_k8s_name(flux_ns_raw, "flux_namespace")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    for label, url_val in (("Argo CD", argocd_url), ("Flux", flux_url)):
        if url_val:
            try:
                validate_outbound_url(url_val)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid {label} URL: {exc}") from exc

    if argocd_enabled and not argocd_url:
        raise HTTPException(status_code=400, detail="argocd_url is required when enabling Argo CD API integration.")
    if flux_enabled and not flux_url:
        raise HTTPException(status_code=400, detail="flux_url is required when enabling Flux API integration.")

    def _resolve_secret(incoming: Any, prev: str, old_url: str, new_url: str) -> str:
        host_changed = (
            bool(old_url)
            and new_url != old_url
            and urlparse(old_url).netloc.lower() != urlparse(new_url).netloc.lower()
        )
        if incoming is None:
            return "" if host_changed else prev
        s = str(incoming).strip()
        if "..." in s or "••" in s:
            return "" if host_changed else prev
        return s

    old_argocd_url = str(existing.get("argocd_url") or "").strip().rstrip("/")
    old_flux_url = str(existing.get("flux_url") or "").strip().rstrip("/")
    argocd_secret = _resolve_secret(payload.get("argocd_token"), existing.get("argocd_token") or "", old_argocd_url, argocd_url)
    flux_secret = _resolve_secret(payload.get("flux_token"), existing.get("flux_token") or "", old_flux_url, flux_url)

    to_persist = {
        "argocd_enabled": argocd_enabled,
        "argocd_url": argocd_url,
        "argocd_token": encrypt_secret(argocd_secret) if argocd_secret else "",
        "flux_enabled": flux_enabled,
        "flux_url": flux_url,
        "flux_token": encrypt_secret(flux_secret) if flux_secret else "",
        "flux_namespace": flux_ns,
    }
    save_org_setting(org_id, GITOPS_CONTROLLERS_SETTING_KEY, to_persist, db=db)

    record_audit_event(
        db,
        action="GITOPS_CONTROLLER_CONFIG_UPDATE",
        org_id=org_id,
        actor_id=actor.id,
        actor_email=actor.email,
        target=f"gitops-controllers:{org_id}",
        result="SUCCESS",
        ip_address=client_ip,
        details=f"argocd_enabled={argocd_enabled}, flux_enabled={flux_enabled}",
    )
    return get_org_gitops_controllers_masked(db, org_id)


async def fetch_live_argocd_applications(
    argocd_url: str,
    argocd_token: str = "",
) -> dict[str, Any]:
    """Queries Argo CD REST API (/api/v1/applications) via DNS-pinned egress and returns normalized app statuses."""
    base = (argocd_url or "").strip().rstrip("/")
    if not base:
        return {"connected": False, "applications": [], "error": "Argo CD URL not configured."}

    endpoint = f"{base}/api/v1/applications"
    try:
        validate_outbound_url(endpoint)
    except ValueError as exc:
        return {"connected": False, "applications": [], "error": f"Blocked Argo CD URL: {exc}"}

    headers = {"Accept": "application/json"}
    if argocd_token:
        headers["Authorization"] = f"Bearer {argocd_token}"

    try:
        async with safe_async_http_client(endpoint, timeout=8.0) as client:
            resp = await client.get(endpoint, headers=headers)
    except Exception as exc:
        return {"connected": False, "applications": [], "error": f"Argo CD API unreachable: {exc}"}

    if resp.status_code != 200:
        return {"connected": False, "applications": [], "error": f"Argo CD API returned HTTP {resp.status_code}."}

    try:
        body = resp.json() or {}
    except Exception:
        return {"connected": False, "applications": [], "error": "Argo CD API returned invalid JSON."}

    apps = []
    for item in body.get("items") or []:
        if not isinstance(item, dict):
            continue
        meta = item.get("metadata") or {}
        spec = item.get("spec") or {}
        st = item.get("status") or {}
        sync = st.get("sync") or {}
        health = st.get("health") or {}
        source = spec.get("source") or {}
        dest = spec.get("destination") or {}
        out_of_sync = [
            f"{r.get('kind', 'Resource')}/{r.get('name', '?')}"
            for r in (st.get("resources") or [])
            if isinstance(r, dict) and str(r.get("status", "")).lower() == "outofsync"
        ]
        apps.append(
            {
                "name": str(meta.get("name") or "unknown"),
                "project": str(spec.get("project") or "default"),
                "namespace": str(dest.get("namespace") or meta.get("namespace") or "default"),
                "repo_url": str(source.get("repoURL") or ""),
                "path": str(source.get("path") or ""),
                "target_revision": str(sync.get("revision") or source.get("targetRevision") or "HEAD"),
                "sync_status": str(sync.get("status") or "Unknown"),
                "health_status": str(health.get("status") or "Unknown"),
                "out_of_sync_resources": out_of_sync[:20],
            }
        )
    return {
        "connected": True,
        "total": len(apps),
        "out_of_sync_count": sum(1 for a in apps if a["sync_status"].lower() != "synced"),
        "applications": apps,
        "error": None,
    }


def _extract_flux_ready_condition(conditions: list[Any]) -> tuple[bool, str]:
    for c in conditions or []:
        if isinstance(c, dict) and c.get("type") == "Ready":
            return str(c.get("status", "")).lower() == "true", str(c.get("message") or "")
    return False, "No Ready condition reported"


async def fetch_live_flux_resources(
    flux_url: str,
    flux_token: str = "",
    namespace: str = "flux-system",
) -> dict[str, Any]:
    """Queries Flux v2 Kustomizations & HelmReleases via a Flux/K8s API proxy using DNS-pinned egress."""
    base = (flux_url or "").strip().rstrip("/")
    if not base:
        return {"connected": False, "resources": [], "error": "Flux API URL not configured."}

    ns_raw = (namespace or "flux-system").strip() or "flux-system"
    try:
        ns = validate_k8s_name(ns_raw, "flux_namespace")
    except ValueError as exc:
        return {"connected": False, "resources": [], "error": f"Invalid Flux namespace: {exc}"}
    endpoints = [
        ("Kustomization", f"{base}/apis/kustomize.toolkit.fluxcd.io/v1/namespaces/{ns}/kustomizations"),
        ("HelmRelease", f"{base}/apis/helm.toolkit.fluxcd.io/v2/namespaces/{ns}/helmreleases"),
    ]

    headers = {"Accept": "application/json"}
    if flux_token:
        headers["Authorization"] = f"Bearer {flux_token}"

    resources: list[dict[str, Any]] = []
    any_ok = False
    last_error: str | None = None

    for kind_label, url in endpoints:
        try:
            validate_outbound_url(url)
        except ValueError as exc:
            return {"connected": False, "resources": [], "error": f"Blocked Flux URL: {exc}"}

        try:
            async with safe_async_http_client(url, timeout=8.0) as client:
                resp = await client.get(url, headers=headers)
        except Exception as exc:
            last_error = f"Flux API unreachable: {exc}"
            continue

        if resp.status_code != 200:
            last_error = f"Flux {kind_label} API returned HTTP {resp.status_code}."
            continue

        try:
            items = (resp.json() or {}).get("items") or []
        except Exception:
            last_error = f"Flux {kind_label} API returned invalid JSON."
            continue
        any_ok = True

        for item in items:
            if not isinstance(item, dict):
                continue
            meta = item.get("metadata") or {}
            spec = item.get("spec") or {}
            st = item.get("status") or {}
            ready, msg = _extract_flux_ready_condition(st.get("conditions") or [])
            resources.append(
                {
                    "kind": kind_label,
                    "name": str(meta.get("name") or "unknown"),
                    "namespace": str(meta.get("namespace") or ns),
                    "ready": ready,
                    "suspended": bool(spec.get("suspend", False)),
                    "revision": str(st.get("lastAppliedRevision") or st.get("lastAttemptedRevision") or "unknown"),
                    "message": msg,
                }
            )

    return {
        "connected": any_ok,
        "total": len(resources),
        "failed_count": sum(1 for r in resources if not r["ready"]),
        "resources": resources,
        "error": None if any_ok else (last_error or "Unable to query Flux resources."),
    }
