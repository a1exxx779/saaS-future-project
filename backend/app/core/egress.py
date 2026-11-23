"""Outbound HTTP / SSRF egress guard with concurrency-safe DNS-pinning and CGNAT block for user-supplied URLs."""

from __future__ import annotations

import ipaddress
import os
import socket
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

_BLOCKED_HOSTNAMES = {
    "localhost",
    "127.0.0.1",
    "::1",
    "0.0.0.0",
    "metadata.google.internal",
    "metadata",
    "169.254.169.254",
}

_OLLAMA_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "ollama", "host.docker.internal"}
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")

_PIN_LOCK = threading.RLock()
_PIN_TTL_SECONDS = 30.0
_MAX_PIN_CACHE_ENTRIES = 256
_PINNED_DNS_CACHE: dict[tuple[str, int], tuple[float, list[Any]]] = {}

# Concurrency-safe ContextVar holding (host, port, pinned_records, is_local_ollama) for the active task/thread
_active_dns_pin_var: ContextVar[tuple[str, int, list[Any] | None, bool] | None] = ContextVar(
    "active_dns_pin", default=None
)
_ACTIVE_PIN_DEPTH = 0
_BASE_GETADDRINFO: Callable[..., Any] | None = None


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK:
        return True
    return (
        not ip_obj.is_global
        or ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _underlying_getaddrinfo() -> Callable[..., Any]:
    with _PIN_LOCK:
        if _BASE_GETADDRINFO is not None and socket.getaddrinfo is _dispatch_pinned_getaddrinfo:
            return _BASE_GETADDRINFO
        return socket.getaddrinfo


def _dispatch_pinned_getaddrinfo(h, p, family=0, type=0, proto=0, flags=0):
    base_fn = _underlying_getaddrinfo()
    pin_rule = _active_dns_pin_var.get()
    if pin_rule is None:
        return base_fn(h, p, family, type, proto, flags)

    host, port, pinned_records, is_local_ollama = pin_rule
    norm_h = (str(h) if h is not None else "").strip().lower().rstrip(".")
    try:
        norm_p = int(p) if p is not None else port
    except (TypeError, ValueError):
        norm_p = port

    if norm_h == host and norm_p == port and pinned_records:
        return pinned_records

    records = base_fn(h, p, family, type, proto, flags)
    if not (is_local_ollama and norm_h in _OLLAMA_LOCAL_HOSTS):
        for _, _, _, _, sockaddr in records:
            resolved_ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
            if _is_disallowed_ip(resolved_ip):
                raise ValueError(
                    f"SSRF Guard: DNS rebinding blocked for host '{norm_h}' -> '{resolved_ip}'."
                )
    return records


def _resolve_and_validate_addrinfo(
    host: str,
    port: int,
    *,
    env_name: str,
    addrinfo_fn=None,
) -> list[Any]:
    resolver = addrinfo_fn or _underlying_getaddrinfo()
    try:
        addr_info = resolver(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if env_name in ("production", "prod"):
            raise ValueError(f"SSRF Guard: unable to resolve outbound host '{host}'.") from exc
        # DNS may be unavailable in offline dev/unit tests; literal/hostname checks still apply.
        return []

    for _, _, _, _, sockaddr in addr_info:
        resolved_ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
        if _is_disallowed_ip(resolved_ip):
            raise ValueError(f"SSRF Guard: host '{host}' resolved to non-public IP '{resolved_ip}'.")
    return list(addr_info)


def _store_pinned_dns(host: str, port: int, addr_info: list[Any]) -> None:
    now_mono = time.monotonic()
    with _PIN_LOCK:
        if len(_PINNED_DNS_CACHE) >= _MAX_PIN_CACHE_ENTRIES:
            expired = [k for k, (exp, _) in _PINNED_DNS_CACHE.items() if exp <= now_mono]
            for k in expired:
                _PINNED_DNS_CACHE.pop(k, None)
            if len(_PINNED_DNS_CACHE) >= _MAX_PIN_CACHE_ENTRIES:
                oldest_key = min(_PINNED_DNS_CACHE, key=lambda k: _PINNED_DNS_CACHE[k][0])
                _PINNED_DNS_CACHE.pop(oldest_key, None)
        _PINNED_DNS_CACHE[(host, int(port))] = (now_mono + _PIN_TTL_SECONDS, addr_info)


def validate_outbound_url(url: str, *, allow_local_ollama: bool = False) -> str:
    """Validates an outbound URL against SSRF targets (private, loopback, link-local, CGNAT, metadata IPs) and caches pinned DNS."""
    if not url or not isinstance(url, str):
        raise ValueError("Outbound URL must be a non-empty string.")
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme '{scheme}'. Only http and https are allowed.")

    env_name = os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).lower()
    if env_name in ("production", "prod") and scheme != "https" and not allow_local_ollama:
        raise ValueError("Only https:// outbound URLs are permitted in production.")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("Outbound URL must include a valid hostname.")

    ollama_local_allowed = allow_local_ollama and os.getenv("ALLOW_LOCAL_OLLAMA", "true").lower() in (
        "1",
        "true",
        "yes",
    )
    if ollama_local_allowed and host in _OLLAMA_LOCAL_HOSTS:
        return cleaned

    if host in _BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        raise ValueError(f"SSRF Guard: outbound access to internal host '{host}' is blocked.")

    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal):
            raise ValueError(f"SSRF Guard: outbound access to non-public IP '{host}' is blocked.")
        return cleaned

    port = parsed.port or (443 if scheme == "https" else 80)
    addr_info = _resolve_and_validate_addrinfo(host, port, env_name=env_name)
    if addr_info:
        _store_pinned_dns(host, int(port), addr_info)

    return cleaned


@contextmanager
def pinned_dns_context(url: str, *, allow_local_ollama: bool = False):
    """Validates `url` once and pins `socket.getaddrinfo` via a ContextVar-scoped dispatcher to prevent DNS-rebinding TOCTOU safely across concurrent async tasks."""
    global _ACTIVE_PIN_DEPTH, _BASE_GETADDRINFO
    cleaned = validate_outbound_url(url, allow_local_ollama=allow_local_ollama)
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    port = int(parsed.port or (443 if scheme == "https" else 80))
    ollama_local_allowed = allow_local_ollama and os.getenv("ALLOW_LOCAL_OLLAMA", "true").lower() in (
        "1",
        "true",
        "yes",
    )
    is_local_ollama = ollama_local_allowed and host in _OLLAMA_LOCAL_HOSTS

    with _PIN_LOCK:
        cached = _PINNED_DNS_CACHE.get((host, port))
        pinned_records = cached[1] if (cached and cached[0] > time.monotonic()) else None
        if _ACTIVE_PIN_DEPTH == 0 or socket.getaddrinfo is not _dispatch_pinned_getaddrinfo:
            _BASE_GETADDRINFO = socket.getaddrinfo
            socket.getaddrinfo = _dispatch_pinned_getaddrinfo
        _ACTIVE_PIN_DEPTH += 1

    token = _active_dns_pin_var.set((host, port, pinned_records, is_local_ollama))
    try:
        yield cleaned
    finally:
        _active_dns_pin_var.reset(token)
        with _PIN_LOCK:
            _ACTIVE_PIN_DEPTH = max(0, _ACTIVE_PIN_DEPTH - 1)
            if _ACTIVE_PIN_DEPTH == 0 and _BASE_GETADDRINFO is not None:
                if socket.getaddrinfo is _dispatch_pinned_getaddrinfo:
                    socket.getaddrinfo = _BASE_GETADDRINFO
                _BASE_GETADDRINFO = None


@asynccontextmanager
async def safe_async_http_client(
    url: str,
    *,
    timeout: float | None = 8.0,
    allow_local_ollama: bool = False,
    client_cls: Any = None,
):
    """Async context manager yielding an httpx.AsyncClient bound to a DNS-pinned egress context."""
    cls = client_cls or httpx.AsyncClient
    with pinned_dns_context(url, allow_local_ollama=allow_local_ollama):
        if cls is httpx.AsyncClient:
            client = cls(timeout=timeout, follow_redirects=False)
        else:
            client = cls(timeout=timeout) if timeout is not None else cls()
        async with client as active_client:
            yield active_client
