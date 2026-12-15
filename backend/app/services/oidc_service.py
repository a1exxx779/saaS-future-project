"""Tenant-scoped OpenID Connect (OIDC) SSO service with PKCE, signed state, SSRF-pinned discovery, JWKS verification, and subject binding."""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode, urlparse

import jwt
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.egress import is_strict_environment, safe_async_http_client, validate_outbound_url
from app.core.security import (
    ALGORITHM,
    SECRET_KEY,
    consume_token_jti_once,
    create_access_token,
    create_refresh_token,
    get_password_hash,
)
from app.db.models import UserDB, load_org_setting, save_org_setting
from app.services.audit import record_audit_event
from app.services.organizations import ensure_organization, require_org_id
from app.services.plans import require_room_for_user

logger = logging.getLogger("zelqora.oidc")

OIDC_SETTING_KEY = "oidc_sso"
OIDC_ALLOWED_ALGS = ("RS256", "RS384", "RS512", "ES256", "ES384", "ES512")
OIDC_STATE_TTL_SECONDS = 600  # 10 minutes
OIDC_METADATA_CACHE_TTL = 300.0  # 5 minutes
VALID_ROLES = ("viewer", "operator", "admin")

_OIDC_DISCOVERY_CACHE: dict[tuple[str, int], tuple[float, dict[str, Any]]] = {}
_OIDC_JWKS_CACHE: dict[tuple[str, int], tuple[float, dict[str, Any]]] = {}

DEFAULT_OIDC_CONFIG: dict[str, Any] = {
    "enabled": False,
    "provider_name": "OIDC SSO",
    "issuer_url": "",
    "client_id": "",
    "client_secret": "",
    "scopes": "openid email profile",
    "allowed_domains": [],
    "default_role": "viewer",
    "auto_provision": True,
    "require_verified_email": True,
}


def mask_secret_value(raw: str | None) -> str:
    if not raw:
        return ""
    s = str(raw).strip()
    if len(s) <= 8:
        return "••••••••"
    return f"{s[:4]}...{s[-4:]}"


def _normalize_domains(domains: Any) -> list[str]:
    if not domains:
        return []
    if isinstance(domains, str):
        parts = [p.strip().lower().lstrip("@") for p in domains.split(",")]
    elif isinstance(domains, list):
        parts = [str(p).strip().lower().lstrip("@") for p in domains]
    else:
        return []
    return sorted({p for p in parts if p and "." in p})


def _env_fallback_oidc_config(org_id: str) -> dict[str, Any] | None:
    issuer = os.getenv("OIDC_ISSUER_URL", "").strip()
    client_id = os.getenv("OIDC_CLIENT_ID", "").strip()
    target_org = os.getenv("OIDC_DEFAULT_ORG_ID", "org-default").strip() or "org-default"
    if not issuer or not client_id or org_id != target_org:
        return None
    return {
        "enabled": True,
        "provider_name": os.getenv("OIDC_PROVIDER_NAME", "OIDC SSO").strip() or "OIDC SSO",
        "issuer_url": issuer.rstrip("/"),
        "client_id": client_id,
        "client_secret": os.getenv("OIDC_CLIENT_SECRET", "").strip(),
        "scopes": os.getenv("OIDC_SCOPES", "openid email profile").strip() or "openid email profile",
        "allowed_domains": _normalize_domains(os.getenv("OIDC_ALLOWED_DOMAINS", "")),
        "default_role": (os.getenv("OIDC_DEFAULT_ROLE", "viewer").strip().lower() or "viewer"),
        "auto_provision": os.getenv("OIDC_AUTO_PROVISION", "true").lower() in ("1", "true", "yes"),
        "require_verified_email": os.getenv("OIDC_REQUIRE_VERIFIED_EMAIL", "true").lower() in ("1", "true", "yes"),
    }


def get_org_oidc_config_raw(db: Session, org_id: str) -> dict[str, Any]:
    """Returns decrypted OIDC configuration for `org_id` (falling back to env defaults if configured)."""
    target_org = require_org_id(org_id)
    saved = load_org_setting(target_org, OIDC_SETTING_KEY, DEFAULT_OIDC_CONFIG, db=db)
    if saved is None:
        env_cfg = _env_fallback_oidc_config(target_org)
        if env_cfg is not None:
            return env_cfg
        return dict(DEFAULT_OIDC_CONFIG)

    cfg = {**DEFAULT_OIDC_CONFIG, **saved}
    raw_secret = cfg.get("client_secret") or ""
    if raw_secret:
        cfg["client_secret"] = decrypt_secret(str(raw_secret)) or ""
    cfg["allowed_domains"] = _normalize_domains(cfg.get("allowed_domains"))
    if cfg.get("default_role") not in VALID_ROLES:
        cfg["default_role"] = "viewer"
    cfg["issuer_url"] = str(cfg.get("issuer_url") or "").strip().rstrip("/")
    cfg["client_id"] = str(cfg.get("client_id") or "").strip()
    cfg["provider_name"] = str(cfg.get("provider_name") or "OIDC SSO").strip() or "OIDC SSO"
    cfg["scopes"] = str(cfg.get("scopes") or "openid email profile").strip() or "openid email profile"
    cfg["enabled"] = bool(cfg.get("enabled", False))
    cfg["auto_provision"] = bool(cfg.get("auto_provision", True))
    cfg["require_verified_email"] = bool(cfg.get("require_verified_email", True))
    return cfg


def get_org_oidc_config_masked(db: Session, org_id: str) -> dict[str, Any]:
    """Returns admin-safe OIDC configuration with `client_secret` masked."""
    cfg = get_org_oidc_config_raw(db, org_id)
    secret_val = cfg.get("client_secret") or ""
    return {
        "org_id": org_id,
        "enabled": cfg["enabled"],
        "provider_name": cfg["provider_name"],
        "issuer_url": cfg["issuer_url"],
        "client_id": cfg["client_id"],
        "has_client_secret": bool(secret_val),
        "masked_client_secret": mask_secret_value(secret_val),
        "scopes": cfg["scopes"],
        "allowed_domains": cfg["allowed_domains"],
        "default_role": cfg["default_role"],
        "auto_provision": cfg["auto_provision"],
        "require_verified_email": cfg["require_verified_email"],
    }


def save_org_oidc_config(
    db: Session,
    *,
    org_id: str,
    payload: dict[str, Any],
    actor: UserDB,
    client_ip: str | None = None,
) -> dict[str, Any]:
    """Validates and persists organization OIDC SSO configuration with encrypted client_secret."""
    existing = get_org_oidc_config_raw(db, org_id)
    enabled = bool(payload.get("enabled", existing["enabled"]))
    issuer_url = str(payload.get("issuer_url", existing["issuer_url"]) or "").strip().rstrip("/")
    client_id = str(payload.get("client_id", existing["client_id"]) or "").strip()
    provider_name = str(payload.get("provider_name", existing["provider_name"]) or "OIDC SSO").strip() or "OIDC SSO"
    scopes = str(payload.get("scopes", existing["scopes"]) or "openid email profile").strip() or "openid email profile"
    if "openid" not in scopes.split():
        scopes = f"openid {scopes}".strip()

    default_role = str(payload.get("default_role", existing["default_role"]) or "viewer").strip().lower()
    if default_role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="default_role must be viewer, operator, or admin.")

    allowed_domains = _normalize_domains(payload.get("allowed_domains", existing["allowed_domains"]))
    auto_provision = bool(payload.get("auto_provision", existing["auto_provision"]))
    require_verified_email = bool(payload.get("require_verified_email", existing["require_verified_email"]))

    if issuer_url:
        try:
            validate_outbound_url(issuer_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid OIDC issuer URL: {exc}") from exc

    if enabled and (not issuer_url or not client_id):
        raise HTTPException(
            status_code=400,
            detail="issuer_url and client_id are required when enabling OIDC SSO.",
        )

    incoming_secret = payload.get("client_secret")
    old_issuer = str(existing.get("issuer_url") or "").strip().rstrip("/")
    issuer_host_changed = (
        bool(old_issuer)
        and issuer_url != old_issuer
        and urlparse(old_issuer).netloc.lower() != urlparse(issuer_url).netloc.lower()
    )
    if incoming_secret is None or (isinstance(incoming_secret, str) and ("..." in incoming_secret or "••" in incoming_secret)):
        final_secret_plain = "" if issuer_host_changed else (existing.get("client_secret") or "")
    else:
        final_secret_plain = str(incoming_secret).strip()

    to_persist = {
        "enabled": enabled,
        "provider_name": provider_name,
        "issuer_url": issuer_url,
        "client_id": client_id,
        "client_secret": encrypt_secret(final_secret_plain) if final_secret_plain else "",
        "scopes": scopes,
        "allowed_domains": allowed_domains,
        "default_role": default_role,
        "auto_provision": auto_provision,
        "require_verified_email": require_verified_email,
    }
    save_org_setting(org_id, OIDC_SETTING_KEY, to_persist, db=db)

    record_audit_event(
        db,
        action="ORG_OIDC_CONFIG_UPDATE",
        org_id=org_id,
        actor_id=actor.id,
        actor_email=actor.email,
        target=f"oidc:{org_id}",
        result="SUCCESS",
        ip_address=client_ip,
        details=f"enabled={enabled}, provider={provider_name}, auto_provision={auto_provision}",
    )
    return get_org_oidc_config_masked(db, org_id)


def _allowed_redirect_origins() -> set[str]:
    cors_raw = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173")
    extra_raw = os.getenv("OIDC_ALLOWED_REDIRECT_ORIGINS", "")
    origins: set[str] = set()
    for item in f"{cors_raw},{extra_raw}".split(","):
        cleaned = item.strip().rstrip("/").lower()
        if cleaned:
            origins.add(cleaned)
    return origins


def _validate_oidc_redirect_uri(redirect_uri: str) -> str:
    clean = (redirect_uri or "").strip()
    if not clean:
        raise HTTPException(status_code=400, detail="A valid http(s) redirect_uri is required.")
    parsed = urlparse(clean)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="A valid http(s) redirect_uri is required.")
    host_lower = (parsed.hostname or "").lower()
    origin = f"{scheme}://{parsed.netloc.lower()}"
    is_allowlisted_loopback_http = (
        scheme == "http"
        and host_lower in ("localhost", "127.0.0.1", "::1")
        and origin in _allowed_redirect_origins()
    )
    if is_strict_environment() and scheme != "https" and not is_allowlisted_loopback_http:
        raise HTTPException(status_code=400, detail="OIDC redirect_uri must use https:// in production.")
    if (
        not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or "#" in clean
        or "?" in clean
        or ".." in (parsed.path or "")
        or "\\" in clean
    ):
        raise HTTPException(status_code=400, detail="Malformed OIDC redirect_uri.")

    norm_path = (parsed.path or "").rstrip("/")
    if not norm_path.endswith("/auth/oidc/callback"):
        raise HTTPException(
            status_code=400,
            detail="OIDC redirect_uri path must end with '/auth/oidc/callback'.",
        )

    explicit_allowlist = os.getenv("OIDC_ALLOWED_REDIRECT_ORIGINS", "").strip()
    if is_strict_environment() or explicit_allowlist:
        origin = f"{scheme}://{parsed.netloc.lower()}"
        allowed = _allowed_redirect_origins()
        if origin not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"OIDC redirect_uri origin '{origin}' is not in allowed origins.",
            )
    return clean


async def fetch_oidc_discovery(issuer_url: str, *, force_refresh: bool = False) -> dict[str, Any]:
    """Fetches and validates the OIDC Discovery document via SSRF-pinned HTTPS egress with short TTL caching."""
    clean_issuer = (issuer_url or "").strip().rstrip("/")
    if not clean_issuer:
        raise HTTPException(status_code=400, detail="OIDC issuer_url is required.")

    cache_key = (clean_issuer, id(safe_async_http_client))
    now_mono = time.monotonic()
    if not force_refresh and cache_key in _OIDC_DISCOVERY_CACHE:
        exp_t, cached_doc = _OIDC_DISCOVERY_CACHE[cache_key]
        if exp_t > now_mono:
            return dict(cached_doc)

    discovery_url = f"{clean_issuer}/.well-known/openid-configuration"
    try:
        validate_outbound_url(discovery_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Blocked OIDC discovery URL: {exc}") from exc

    try:
        async with safe_async_http_client(discovery_url, timeout=8.0) as client:
            resp = await client.get(discovery_url, headers={"Accept": "application/json"})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch OIDC discovery document: {exc}") from exc

    if resp.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"OIDC discovery endpoint returned HTTP {resp.status_code}.",
        )
    try:
        doc = resp.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail="OIDC discovery endpoint returned invalid JSON.") from exc

    required_keys = ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri")
    missing = [k for k in required_keys if not doc.get(k)]
    if missing:
        raise HTTPException(
            status_code=502,
            detail=f"OIDC discovery document missing required fields: {', '.join(missing)}.",
        )

    discovered_issuer = str(doc["issuer"]).strip().rstrip("/")
    if discovered_issuer != clean_issuer:
        raise HTTPException(
            status_code=502,
            detail=f"OIDC discovery issuer mismatch: expected '{clean_issuer}', got '{discovered_issuer}'.",
        )

    for url_key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        try:
            validate_outbound_url(str(doc[url_key]))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Blocked OIDC {url_key}: {exc}") from exc

    if len(_OIDC_DISCOVERY_CACHE) >= 128:
        _OIDC_DISCOVERY_CACHE.clear()
    _OIDC_DISCOVERY_CACHE[cache_key] = (now_mono + OIDC_METADATA_CACHE_TTL, dict(doc))
    return doc


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _encode_oidc_state(
    *,
    org_id: str,
    nonce: str,
    code_verifier: str,
    redirect_uri: str,
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "token_type": "oidc_state",
        "jti": uuid.uuid4().hex,
        "org_id": org_id,
        "nonce": nonce,
        "code_verifier_enc": encrypt_secret(code_verifier),
        "redirect_uri": redirect_uri,
        "iat": int(now.timestamp()),
        "exp": now + timedelta(seconds=OIDC_STATE_TTL_SECONDS),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def _decode_and_consume_oidc_state(state_token: str, db: Session) -> dict[str, Any]:
    try:
        payload = jwt.decode(state_token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=400, detail="OIDC login state has expired. Please try signing in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=400, detail="Invalid OIDC login state.") from exc

    if payload.get("token_type") != "oidc_state" or not payload.get("jti"):
        raise HTTPException(status_code=400, detail="Malformed OIDC state token.")
    if not consume_token_jti_once(payload.get("jti"), payload.get("exp"), db):
        raise HTTPException(status_code=400, detail="OIDC state token has already been used.")

    enc_verifier = payload.get("code_verifier_enc")
    if not enc_verifier:
        raise HTTPException(status_code=400, detail="Malformed OIDC state token: missing PKCE verifier.")
    dec_verifier = decrypt_secret(str(enc_verifier))
    if not dec_verifier:
        raise HTTPException(
            status_code=400,
            detail="Invalid or undecryptable OIDC PKCE state. Please initiate sign-in again.",
        )
    payload["code_verifier"] = dec_verifier
    return payload


async def start_oidc_login_service(
    db: Session,
    *,
    org_id: str,
    redirect_uri: str,
) -> dict[str, Any]:
    """Starts an OIDC Authorization Code + PKCE login flow for `org_id`."""
    target_org = (org_id or "org-default").strip() or "org-default"
    cfg = get_org_oidc_config_raw(db, target_org)
    if not cfg["enabled"] or not cfg["issuer_url"] or not cfg["client_id"]:
        raise HTTPException(status_code=404, detail=f"OIDC SSO is not enabled for organization '{target_org}'.")

    clean_redirect = _validate_oidc_redirect_uri(redirect_uri)

    discovery = await fetch_oidc_discovery(cfg["issuer_url"])
    code_verifier = secrets.token_urlsafe(48)
    code_challenge = _pkce_challenge(code_verifier)
    nonce = secrets.token_urlsafe(24)
    state = _encode_oidc_state(
        org_id=target_org,
        nonce=nonce,
        code_verifier=code_verifier,
        redirect_uri=clean_redirect,
    )

    params = {
        "response_type": "code",
        "client_id": cfg["client_id"],
        "redirect_uri": clean_redirect,
        "scope": cfg["scopes"],
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    auth_ep = str(discovery["authorization_endpoint"])
    sep = "&" if "?" in auth_ep else "?"
    return {
        "org_id": target_org,
        "provider_name": cfg["provider_name"],
        "state": state,
        "authorization_url": f"{auth_ep}{sep}{urlencode(params)}",
    }


async def _fetch_jwks_keys(jwks_uri: str, *, force_refresh: bool = False) -> list[dict[str, Any]]:
    cache_key = (jwks_uri, id(safe_async_http_client))
    now_mono = time.monotonic()
    if not force_refresh and cache_key in _OIDC_JWKS_CACHE:
        exp_t, cached_body = _OIDC_JWKS_CACHE[cache_key]
        if exp_t > now_mono:
            return [k for k in (cached_body.get("keys") or []) if isinstance(k, dict) and k.get("use") in (None, "sig")]

    try:
        async with safe_async_http_client(jwks_uri, timeout=8.0) as client:
            jwks_resp = await client.get(jwks_uri, headers={"Accept": "application/json"})
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch OIDC JWKS: {exc}") from exc

    if jwks_resp.status_code != 200:
        raise HTTPException(status_code=502, detail=f"OIDC JWKS endpoint returned HTTP {jwks_resp.status_code}.")

    try:
        jwks_body = jwks_resp.json() or {}
    except Exception as exc:
        raise HTTPException(status_code=502, detail="OIDC JWKS endpoint returned invalid JSON.") from exc

    if len(_OIDC_JWKS_CACHE) >= 128:
        _OIDC_JWKS_CACHE.clear()
    _OIDC_JWKS_CACHE[cache_key] = (now_mono + OIDC_METADATA_CACHE_TTL, dict(jwks_body))
    return [k for k in (jwks_body.get("keys") or []) if isinstance(k, dict) and k.get("use") in (None, "sig")]


def _select_jwk(keys: list[dict[str, Any]], kid: Any) -> dict[str, Any] | None:
    for k in keys:
        if kid and k.get("kid") == kid:
            return k
    if not kid and len(keys) == 1:
        return keys[0]
    return None


async def _verify_id_token_with_jwks(
    *,
    id_token: str,
    jwks_uri: str,
    expected_issuer: str,
    expected_audience: str,
    expected_nonce: str,
) -> dict[str, Any]:
    """Verifies an OIDC ID token signature against the provider JWKS and validates iss, aud, azp, exp, and nonce."""
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Malformed OIDC ID token header.") from exc

    alg = str(header.get("alg") or "")
    if alg not in OIDC_ALLOWED_ALGS:
        raise HTTPException(status_code=401, detail=f"Unsupported OIDC ID token signing algorithm '{alg}'.")

    kid = header.get("kid")
    keys = await _fetch_jwks_keys(jwks_uri, force_refresh=False)
    matched_jwk = _select_jwk(keys, kid)
    if matched_jwk is None:
        keys = await _fetch_jwks_keys(jwks_uri, force_refresh=True)
        matched_jwk = _select_jwk(keys, kid)
    if matched_jwk is None:
        raise HTTPException(status_code=401, detail="No matching signing key found in OIDC JWKS.")

    try:
        signing_key = jwt.PyJWK.from_dict(matched_jwk).key
        claims = jwt.decode(
            id_token,
            signing_key,
            algorithms=[alg],
            audience=expected_audience,
            issuer=expected_issuer,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail=f"OIDC ID token verification failed: {exc}") from exc

    aud_claim = claims.get("aud")
    if isinstance(aud_claim, list) and len(aud_claim) > 1:
        if claims.get("azp") != expected_audience:
            raise HTTPException(
                status_code=401,
                detail="OIDC ID token with multiple audiences must declare matching 'azp' claim.",
            )
    elif "azp" in claims and claims.get("azp") != expected_audience:
        raise HTTPException(status_code=401, detail="OIDC ID token 'azp' claim mismatch.")

    if claims.get("nonce") != expected_nonce:
        raise HTTPException(status_code=401, detail="OIDC ID token nonce mismatch.")
    return claims


async def complete_oidc_callback_service(
    db: Session,
    *,
    code: str,
    state: str,
    client_ip: str | None = None,
) -> dict[str, Any]:
    """Completes OIDC authorization code exchange, verifies ID token, binds (iss, sub), and issues ZELQORA JWTs."""
    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing OIDC authorization code or state.")

    state_claims = _decode_and_consume_oidc_state(state, db)
    org_id = str(state_claims["org_id"])
    nonce = str(state_claims["nonce"])
    code_verifier = str(state_claims["code_verifier"])
    redirect_uri = str(state_claims["redirect_uri"])

    cfg = get_org_oidc_config_raw(db, org_id)
    if not cfg["enabled"] or not cfg["issuer_url"] or not cfg["client_id"]:
        raise HTTPException(status_code=403, detail="OIDC SSO is disabled for this organization.")

    discovery = await fetch_oidc_discovery(cfg["issuer_url"])
    token_ep = str(discovery["token_endpoint"])
    jwks_uri = str(discovery["jwks_uri"])
    expected_issuer = str(discovery["issuer"]).strip().rstrip("/")

    form_data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": cfg["client_id"],
        "code_verifier": code_verifier,
    }
    if cfg.get("client_secret"):
        form_data["client_secret"] = cfg["client_secret"]

    try:
        async with safe_async_http_client(token_ep, timeout=10.0) as client:
            tok_resp = await client.post(
                token_ep,
                data=form_data,
                headers={"Accept": "application/json"},
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"OIDC token exchange failed: {exc}") from exc

    if tok_resp.status_code != 200:
        raise HTTPException(status_code=401, detail=f"OIDC provider rejected token exchange (HTTP {tok_resp.status_code}).")

    try:
        token_data = tok_resp.json() or {}
    except Exception as exc:
        raise HTTPException(status_code=502, detail="OIDC token endpoint returned invalid JSON.") from exc
    id_token = token_data.get("id_token")
    if not id_token:
        raise HTTPException(status_code=401, detail="OIDC provider did not return an id_token.")

    id_claims = await _verify_id_token_with_jwks(
        id_token=str(id_token),
        jwks_uri=jwks_uri,
        expected_issuer=str(discovery["issuer"]).strip(),
        expected_audience=cfg["client_id"],
        expected_nonce=nonce,
    )

    idp_sub = str(id_claims.get("sub") or "").strip()
    if not idp_sub:
        raise HTTPException(status_code=401, detail="OIDC ID token did not include a valid 'sub' claim.")

    email_raw = str(id_claims.get("email") or "").strip().lower()
    if not email_raw or "@" not in email_raw:
        raise HTTPException(status_code=401, detail="OIDC ID token did not include a valid email claim.")

    email_verified_val = id_claims.get("email_verified")
    is_email_verified = email_verified_val is True or str(email_verified_val or "").strip().lower() == "true"
    if cfg.get("require_verified_email", True) and not is_email_verified:
        raise HTTPException(
            status_code=403,
            detail="OIDC account email must be verified (`email_verified: true`) by the identity provider.",
        )

    allowed_domains = cfg.get("allowed_domains") or []
    email_domain = email_raw.split("@")[-1]
    if allowed_domains and email_domain not in allowed_domains:
        raise HTTPException(
            status_code=403,
            detail=f"Email domain '{email_domain}' is not permitted for organization '{org_id}' SSO.",
        )

    user = (
        db.query(UserDB)
        .filter(
            UserDB.org_id == org_id,
            UserDB.oidc_issuer == expected_issuer,
            UserDB.oidc_sub == idp_sub,
        )
        .first()
    )
    matched_by_subject = user is not None
    if user is None:
        user = db.query(UserDB).filter(UserDB.email == email_raw).first()

    if user is not None:
        if user.org_id != org_id:
            raise HTTPException(
                status_code=403,
                detail="This email belongs to a different organization.",
            )
        if user.is_active is False:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account has been suspended by an organization administrator.",
            )
        if user.oidc_sub and (user.oidc_sub != idp_sub or (user.oidc_issuer and user.oidc_issuer != expected_issuer)):
            raise HTTPException(
                status_code=403,
                detail="OIDC identity subject does not match the bound organization account.",
            )
        dirty_user = False
        if not user.oidc_sub or user.oidc_issuer != expected_issuer:
            user.oidc_issuer = expected_issuer
            user.oidc_sub = idp_sub
            dirty_user = True
        if matched_by_subject and user.email != email_raw:
            email_conflict = (
                db.query(UserDB)
                .filter(UserDB.email == email_raw, UserDB.id != user.id)
                .first()
            )
            if email_conflict is None:
                user.email = email_raw
                dirty_user = True
        if dirty_user:
            db.commit()
            db.refresh(user)
    else:
        if not cfg.get("auto_provision", True):
            raise HTTPException(
                status_code=403,
                detail="Just-in-time provisioning is disabled for this organization. Ask an admin to invite you first.",
            )
        full_name = (
            str(id_claims.get("name") or "").strip()
            or " ".join(
                p for p in [str(id_claims.get("given_name") or "").strip(), str(id_claims.get("family_name") or "").strip()] if p
            )
            or email_raw.split("@")[0].capitalize()
        )
        # SSO set up through OIDC_* settings names its organization in OIDC_DEFAULT_ORG_ID, which the operator
        # chose, so it may not exist yet; an organization's saved SSO settings can only exist for one that does.
        ensure_organization(db, org_id)
        require_room_for_user(db, org_id)
        user = UserDB(
            id=f"usr-{uuid.uuid4().hex[:8]}",
            email=email_raw,
            hashed_password=get_password_hash(secrets.token_urlsafe(32)),
            full_name=full_name,
            org_id=org_id,
            role=cfg["default_role"],
            is_active=True,
            oidc_issuer=expected_issuer,
            oidc_sub=idp_sub,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

    record_audit_event(
        db,
        action="AUTH_OIDC_LOGIN",
        org_id=org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=f"oidc:{cfg['provider_name']}",
        result="SUCCESS",
        ip_address=client_ip,
        details=f"sub={idp_sub}, role={user.role}",
    )

    jwt_claims = {
        "sub": user.id,
        "email": user.email,
        "org_id": user.org_id or org_id,
        "role": user.role or "viewer",
    }
    return {
        "access_token": create_access_token(data=jwt_claims),
        "refresh_token": create_refresh_token(data=jwt_claims),
        "token_type": "bearer",
        "user": user,
    }
