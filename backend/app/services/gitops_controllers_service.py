"""Argo CD / Flux v2 API integration and pure-Python Kustomize & Helm rendered manifest drift engine."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Callable, Optional
from urllib.parse import unquote, urlparse

import httpx
import yaml
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.egress import pinned_dns_context, safe_async_http_client, validate_outbound_url
from app.core.security import validate_k8s_name
from app.db.models import UserDB, load_org_setting, save_org_setting
from app.services.audit import record_audit_event

logger = logging.getLogger("zelqora.gitops.controllers")

GITOPS_CONTROLLERS_SETTING_KEY = "gitops_controllers"
MAX_KUSTOMIZE_RESOURCE_FILES = 12
MAX_MANIFEST_BYTES = 512 * 1024
MAX_YAML_ANCHOR_ALIASES = 50
_YAML_ANCHOR_RE = re.compile(r"(?:^|\s)[&*][A-Za-z0-9_-]+")
_ORIG_HTTPX_GET = httpx.get


@dataclass
class _BoundedSyncResponse:
    status_code: int
    content: bytes

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


def bounded_sync_http_get(
    url: str,
    *,
    http_get_fn: Callable[..., Any] = httpx.get,
    headers: Optional[dict[str, str]] = None,
    timeout: float = 2.5,
    follow_redirects: bool = False,
) -> Any:
    """Streams at most MAX_MANIFEST_BYTES with trust_env=False unless http_get_fn is a test double."""
    if http_get_fn is not _ORIG_HTTPX_GET:
        return http_get_fn(url, headers=headers, timeout=timeout, follow_redirects=follow_redirects)

    with httpx.Client(trust_env=False, timeout=timeout, follow_redirects=follow_redirects) as client:
        with client.stream("GET", url, headers=headers) as stream:
            cl_header = stream.headers.get("Content-Length")
            if cl_header:
                try:
                    if int(cl_header) > MAX_MANIFEST_BYTES:
                        raise ValueError("Manifest Content-Length exceeds maximum allowed size (512 KiB).")
                except ValueError as ve:
                    if "exceeds maximum" in str(ve):
                        raise
            chunks: list[bytes] = []
            total = 0
            for chunk in stream.iter_bytes():
                total += len(chunk)
                if total > MAX_MANIFEST_BYTES:
                    raise ValueError("Manifest stream exceeds maximum allowed size (512 KiB).")
                chunks.append(chunk)
            return _BoundedSyncResponse(status_code=stream.status_code, content=b"".join(chunks))


def _extract_bounded_yaml_text(resp: Any) -> str:
    content_bytes = getattr(resp, "content", None)
    if isinstance(content_bytes, (bytes, bytearray)):
        if len(content_bytes) > MAX_MANIFEST_BYTES:
            raise ValueError("Manifest exceeds maximum allowed size (512 KiB).")
        raw = bytes(content_bytes).decode("utf-8", errors="replace")
    else:
        raw = str(getattr(resp, "text", "") or "")
        if len(raw.encode("utf-8", errors="ignore")) > MAX_MANIFEST_BYTES:
            raise ValueError("Manifest exceeds maximum allowed size (512 KiB).")
    if len(_YAML_ANCHOR_RE.findall(raw)) > MAX_YAML_ANCHOR_ALIASES:
        raise ValueError("Manifest contains excessive YAML anchors/aliases.")
    return raw


def safe_load_manifest_yaml(raw: str) -> Any:
    if len(raw.encode("utf-8", errors="ignore")) > MAX_MANIFEST_BYTES:
        raise ValueError("Manifest exceeds maximum allowed size (512 KiB).")
    if len(_YAML_ANCHOR_RE.findall(raw)) > MAX_YAML_ANCHOR_ALIASES:
        raise ValueError("Manifest contains excessive YAML anchors/aliases.")
    return yaml.safe_load(raw)


def safe_load_all_manifest_yaml(raw: str) -> list[Any]:
    if len(raw.encode("utf-8", errors="ignore")) > MAX_MANIFEST_BYTES:
        raise ValueError("Manifest exceeds maximum allowed size (512 KiB).")
    if len(_YAML_ANCHOR_RE.findall(raw)) > MAX_YAML_ANCHOR_ALIASES:
        raise ValueError("Manifest contains excessive YAML anchors/aliases.")
    return list(yaml.safe_load_all(raw))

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
    target_org = (org_id or "org-default").strip() or "org-default"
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


def _extract_workload_from_doc(doc: dict[str, Any], render_engine: str) -> Optional[tuple[tuple[str, str], dict[str, Any]]]:
    kind = doc.get("kind")
    if kind not in ("Deployment", "StatefulSet", "DaemonSet"):
        return None
    meta = doc.get("metadata") or {}
    name = str(meta.get("name") or "").strip()
    if not name:
        return None
    ns = str(meta.get("namespace") or "default").strip()
    spec = doc.get("spec") or {}
    pod_spec = (spec.get("template") or {}).get("spec") or {}
    containers = [c for c in (pod_spec.get("containers") or []) if isinstance(c, dict)]
    primary = containers[0] if containers else {}
    limits = (primary.get("resources") or {}).get("limits") or {}
    return (
        (ns, name),
        {
            "kind": kind,
            "replicas": spec.get("replicas"),
            "image": primary.get("image"),
            "images": [c.get("image") for c in containers if c.get("image")],
            "cpu_limit": limits.get("cpu"),
            "memory_limit": limits.get("memory"),
            "render_engine": render_engine,
        },
    )


def _apply_kustomize_image_override(image: str, overrides: list[dict[str, Any]]) -> str:
    if not image or not overrides:
        return image
    # Split image into repo and tag/digest
    if "@" in image:
        repo_part, _ = image.split("@", 1)
        tag_part = ""
    elif ":" in image.rsplit("/", 1)[-1]:
        repo_part, tag_part = image.rsplit(":", 1)
    else:
        repo_part, tag_part = image, ""

    for ov in overrides:
        if not isinstance(ov, dict):
            continue
        match_name = str(ov.get("name") or "").strip()
        if not match_name or repo_part != match_name:
            continue
        new_name = str(ov.get("newName") or repo_part).strip()
        new_digest = str(ov.get("digest") or "").strip()
        new_tag = str(ov.get("newTag") or tag_part).strip()
        if new_digest:
            return f"{new_name}@{new_digest}"
        if new_tag:
            return f"{new_name}:{new_tag}"
        return new_name
    return image


def render_kustomize_workloads_from_base(
    base_url: str,
    headers: dict[str, str],
    *,
    http_get_fn: Callable[..., Any] = httpx.get,
) -> dict[tuple[str, str], dict[str, Any]]:
    """Fetches kustomization.yaml and referenced manifests from `base_url` and renders overlays (images, replicas, namespace, prefixes)."""
    kust_doc = None
    for fname in ("kustomization.yaml", "kustomization.yml"):
        url = f"{base_url}/{fname}"
        try:
            with pinned_dns_context(url, allow_local_ollama=False):
                resp = bounded_sync_http_get(
                    url, http_get_fn=http_get_fn, headers=headers, timeout=2.5, follow_redirects=False
                )
            if resp.status_code == 200:
                raw_kust = _extract_bounded_yaml_text(resp)
                if raw_kust.strip():
                    parsed = safe_load_manifest_yaml(raw_kust)
                    if isinstance(parsed, dict):
                        kust_doc = parsed
                        break
        except Exception:
            continue

    if not kust_doc:
        return {}

    override_ns = str(kust_doc.get("namespace") or "").strip()
    name_prefix = str(kust_doc.get("namePrefix") or "").strip()
    name_suffix = str(kust_doc.get("nameSuffix") or "").strip()
    image_overrides = [i for i in (kust_doc.get("images") or []) if isinstance(i, dict)]
    replica_overrides = {
        str(r.get("name") or "").strip(): r.get("count")
        for r in (kust_doc.get("replicas") or [])
        if isinstance(r, dict) and r.get("name") and r.get("count") is not None
    }
    resource_refs = []
    for raw_ref in kust_doc.get("resources") or kust_doc.get("bases") or []:
        if not isinstance(raw_ref, str):
            continue
        cleaned_ref = re.sub(r"^\./+", "", raw_ref.strip()).lstrip("/")
        unquoted_ref = unquote(cleaned_ref)
        if (
            not cleaned_ref
            or ".." in cleaned_ref
            or ".." in unquoted_ref
            or "://" in cleaned_ref
            or any(ch in cleaned_ref for ch in ("?", "#", "\\", "%", "\r", "\n", "\x00"))
        ):
            continue
        resource_refs.append(cleaned_ref)
        if len(resource_refs) >= MAX_KUSTOMIZE_RESOURCE_FILES:
            break

    workloads: dict[tuple[str, str], dict[str, Any]] = {}
    for ref in resource_refs:
        if not ref.endswith((".yaml", ".yml")):
            continue
        res_url = f"{base_url}/{ref}"
        try:
            with pinned_dns_context(res_url, allow_local_ollama=False):
                resp = bounded_sync_http_get(
                    res_url, http_get_fn=http_get_fn, headers=headers, timeout=2.5, follow_redirects=False
                )
            if resp.status_code != 200:
                continue
            raw_res = _extract_bounded_yaml_text(resp)
            if not raw_res.strip():
                continue
            for doc in safe_load_all_manifest_yaml(raw_res):
                if not isinstance(doc, dict):
                    continue
                extracted = _extract_workload_from_doc(doc, render_engine="kustomize")
                if not extracted:
                    continue
                (ns, raw_name), wl = extracted
                final_ns = override_ns or ns
                final_name = f"{name_prefix}{raw_name}{name_suffix}"
                if wl.get("image"):
                    wl["image"] = _apply_kustomize_image_override(wl["image"], image_overrides)
                if wl.get("images"):
                    wl["images"] = [_apply_kustomize_image_override(img, image_overrides) for img in wl["images"]]
                override_rep = replica_overrides.get(raw_name, replica_overrides.get(final_name))
                if override_rep is not None:
                    try:
                        wl["replicas"] = int(override_rep)
                    except (ValueError, TypeError):
                        pass
                workloads[(final_ns, final_name)] = wl
        except Exception:
            continue

    return workloads


def _lookup_dotted(data: dict[str, Any], dotted_path: str) -> Any:
    curr: Any = data
    for part in dotted_path.split("."):
        if isinstance(curr, dict) and part in curr:
            curr = curr[part]
        else:
            return None
    return curr


def _render_helm_template_text(raw_text: str, values: dict[str, Any], chart_meta: dict[str, Any]) -> str:
    """Lightweight Helm template interpolator for {{ .Values.* }} and {{ .Chart.* }} expressions."""
    pattern = re.compile(r"\{\{-?\s*\.(Values|Chart)\.([a-zA-Z0-9_.]+)(?:\s*\|[^}]*)?\s*-?\}\}")

    def _repl(match: re.Match[str]) -> str:
        root_key, path = match.group(1), match.group(2)
        source = values if root_key == "Values" else chart_meta
        val = _lookup_dotted(source, path)
        if val is None or isinstance(val, (dict, list)):
            return ""
        clean_val = str(val).replace("\r", "").replace("\n", "").replace("\x00", "")
        return clean_val

    return pattern.sub(_repl, raw_text)


def render_helm_workloads_from_base(
    base_url: str,
    headers: dict[str, str],
    *,
    http_get_fn: Callable[..., Any] = httpx.get,
) -> dict[tuple[str, str], dict[str, Any]]:
    """Fetches Chart.yaml + values.yaml (and optional templates/deployment.yaml) and renders Helm workload specs."""
    chart_meta: dict[str, Any] = {}
    values: dict[str, Any] = {}

    try:
        chart_url = f"{base_url}/Chart.yaml"
        with pinned_dns_context(chart_url, allow_local_ollama=False):
            c_resp = bounded_sync_http_get(
                chart_url, http_get_fn=http_get_fn, headers=headers, timeout=2.5, follow_redirects=False
            )
        if c_resp.status_code != 200:
            return {}
        raw_chart = _extract_bounded_yaml_text(c_resp)
        if not raw_chart.strip():
            return {}
        parsed_chart = safe_load_manifest_yaml(raw_chart)
        if not isinstance(parsed_chart, dict) or not parsed_chart.get("name"):
            return {}
        chart_meta = parsed_chart
    except Exception:
        return {}

    try:
        val_url = f"{base_url}/values.yaml"
        with pinned_dns_context(val_url, allow_local_ollama=False):
            v_resp = bounded_sync_http_get(
                val_url, http_get_fn=http_get_fn, headers=headers, timeout=2.5, follow_redirects=False
            )
        if v_resp.status_code == 200:
            raw_vals = _extract_bounded_yaml_text(v_resp)
            if raw_vals.strip():
                parsed_vals = safe_load_manifest_yaml(raw_vals)
                if isinstance(parsed_vals, dict):
                    values = parsed_vals
    except Exception as exc:
        logger.debug("Helm values.yaml fetch/parse skipped: %s", exc)

    workloads: dict[tuple[str, str], dict[str, Any]] = {}

    # 1. Attempt rendering templates/deployment.yaml if present
    try:
        tmpl_url = f"{base_url}/templates/deployment.yaml"
        with pinned_dns_context(tmpl_url, allow_local_ollama=False):
            t_resp = bounded_sync_http_get(
                tmpl_url, http_get_fn=http_get_fn, headers=headers, timeout=2.5, follow_redirects=False
            )
        if t_resp.status_code == 200:
            raw_tmpl = _extract_bounded_yaml_text(t_resp)
            if raw_tmpl.strip():
                rendered_yaml = _render_helm_template_text(raw_tmpl, values, chart_meta)
                for doc in safe_load_all_manifest_yaml(rendered_yaml):
                    if not isinstance(doc, dict):
                        continue
                    extracted = _extract_workload_from_doc(doc, render_engine="helm")
                    if extracted:
                        workloads[extracted[0]] = extracted[1]
    except Exception as exc:
        logger.debug("Helm template deployment.yaml render skipped: %s", exc)

    # 2. Fallback / direct values.yaml workload synthesis (standard Helm chart schema)
    if not workloads:
        chart_name = str(values.get("fullnameOverride") or values.get("nameOverride") or chart_meta.get("name") or "").strip()
        ns = str(values.get("namespace") or "default").strip()
        img_block = values.get("image") if isinstance(values.get("image"), dict) else {}
        repo = str(img_block.get("repository") or "").strip()
        tag = str(img_block.get("tag") or chart_meta.get("appVersion") or "").strip()
        rendered_image = f"{repo}:{tag}" if (repo and tag) else (repo or None)
        limits = ((values.get("resources") or {}).get("limits") or {}) if isinstance(values.get("resources"), dict) else {}
        if chart_name and rendered_image:
            workloads[(ns, chart_name)] = {
                "kind": "Deployment",
                "replicas": values.get("replicaCount"),
                "image": rendered_image,
                "images": [rendered_image],
                "cpu_limit": limits.get("cpu"),
                "memory_limit": limits.get("memory"),
                "render_engine": "helm",
            }

    return workloads
