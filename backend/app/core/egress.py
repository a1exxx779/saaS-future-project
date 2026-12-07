"""Outbound HTTP / SSRF egress guard with threadpool-safe IP-pinning, CGNAT block, and strict local Ollama port/URL rules."""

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

import httpcore
import httpx

_ORIG_HTTPX_ASYNC_CLIENT = httpx.AsyncClient

_BLOCKED_HOSTNAMES = {
    "localhost",
    "127.0.0.1",
    "::1",
    "0.0.0.0",
    "metadata.google.internal",
    "metadata",
    "169.254.169.254",
    "kubernetes",
    "kubernetes.default",
    "kubernetes.default.svc",
    "kubernetes.default.svc.cluster.local",
}

_OLLAMA_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "ollama", "host.docker.internal"}
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_DEV_ENV_NAMES = {"development", "dev", "local", "test"}

_PIN_LOCK = threading.RLock()
_PIN_TTL_SECONDS = 30.0
_MAX_PIN_CACHE_ENTRIES = 256
_PINNED_DNS_CACHE: dict[tuple[str, int], tuple[float, list[Any]]] = {}

# Concurrency-safe ContextVar for synchronous/same-task callers AND thread-shared endpoint pin table
# so asyncio's loop.getaddrinfo (which dispatches to ThreadPoolExecutor without copying ContextVars)
# still enforces exact IP pinning and blocks DNS rebinding.
_active_dns_pin_var: ContextVar[tuple[str, int, list[Any] | None, bool] | None] = ContextVar(
    "active_dns_pin", default=None
)
_ACTIVE_PINS_BY_ENDPOINT: dict[tuple[str, int], list[tuple[list[Any] | None, bool]]] = {}
_ACTIVE_PIN_DEPTH = 0
_BASE_GETADDRINFO: Callable[..., Any] | None = None


def is_strict_environment(env_name: str | None = None) -> bool:
    resolved = (env_name or os.getenv("ENVIRONMENT", os.getenv("ENV", "development"))).strip().lower()
    return resolved not in _DEV_ENV_NAMES


def _is_ollama_local_allowed(allow_local_ollama: bool, env_name: str) -> bool:
    if not allow_local_ollama:
        return False
    default_flag = "false" if is_strict_environment(env_name) else "true"
    raw = os.getenv("ALLOW_LOCAL_OLLAMA", default_flag).strip().lower()
    return raw in ("1", "true", "yes")


def _normalize_hostname_arg(h: Any) -> str:
    if h is None:
        return ""
    if isinstance(h, (bytes, bytearray)):
        try:
            raw_h = bytes(h).decode("idna")
        except UnicodeError:
            raw_h = bytes(h).decode("utf-8", errors="ignore")
    else:
        raw_h = str(h)
    return raw_h.strip().lower().rstrip(".")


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


def _lookup_shared_pin(norm_h: str, norm_p: int | None) -> tuple[bool, list[Any] | None, bool]:
    with _PIN_LOCK:
        if _ACTIVE_PIN_DEPTH <= 0:
            return False, None, False
        if norm_p is not None:
            entries = _ACTIVE_PINS_BY_ENDPOINT.get((norm_h, norm_p))
            if entries:
                pinned_records, is_local_ollama = entries[-1]
                return True, pinned_records, is_local_ollama
        for (eh, _ep), entries in _ACTIVE_PINS_BY_ENDPOINT.items():
            if eh == norm_h and entries:
                pinned_records, is_local_ollama = entries[-1]
                return True, pinned_records, is_local_ollama
        return True, None, False


def _dispatch_pinned_getaddrinfo(h, p, family=0, type=0, proto=0, flags=0):
    base_fn = _underlying_getaddrinfo()
    norm_h = _normalize_hostname_arg(h)
    try:
        norm_p: int | None = int(p) if p is not None else None
    except (TypeError, ValueError):
        norm_p = None

    pin_rule = _active_dns_pin_var.get()
    if pin_rule is not None:
        host, port, pinned_records, is_local_ollama = pin_rule
        eff_p = norm_p if norm_p is not None else port
        if norm_h == host and eff_p == port and pinned_records:
            return pinned_records
        active_guard = True
        allow_ollama_host = is_local_ollama and norm_h in _OLLAMA_LOCAL_HOSTS
    else:
        active_guard, shared_records, shared_ollama = _lookup_shared_pin(norm_h, norm_p)
        if not active_guard:
            return base_fn(h, p, family, type, proto, flags)
        if shared_records:
            return shared_records
        allow_ollama_host = shared_ollama and norm_h in _OLLAMA_LOCAL_HOSTS

    records = base_fn(h, p, family, type, proto, flags)
    if not allow_ollama_host:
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
        if is_strict_environment(env_name):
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
    ollama_local_allowed = _is_ollama_local_allowed(allow_local_ollama, env_name)

    host = _normalize_hostname_arg(parsed.hostname)
    if not host:
        raise ValueError("Outbound URL must include a valid hostname.")

    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError(f"Invalid port in outbound URL: {exc}") from exc

    if ollama_local_allowed and host in _OLLAMA_LOCAL_HOSTS:
        if "#" in cleaned or "?" in cleaned or parsed.query or parsed.fragment:
            raise ValueError(
                "SSRF Guard: query strings and fragments are not permitted in local Ollama URLs."
            )
        if int(port) != 11434:
            raise ValueError(
                f"SSRF Guard: local Ollama access is restricted to port 11434 (got port {port})."
            )
        return cleaned

    if is_strict_environment(env_name) and scheme != "https":
        raise ValueError("Only https:// outbound URLs are permitted in non-development environments.")

    if (
        host in _BLOCKED_HOSTNAMES
        or host.endswith(".local")
        or host.endswith(".internal")
        or host.endswith(".svc")
        or host.endswith(".cluster.local")
    ):
        raise ValueError(f"SSRF Guard: outbound access to internal host '{host}' is blocked.")

    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal):
            raise ValueError(f"SSRF Guard: outbound access to non-public IP '{host}' is blocked.")
        return cleaned

    addr_info = _resolve_and_validate_addrinfo(host, int(port), env_name=env_name)
    if addr_info:
        _store_pinned_dns(host, int(port), addr_info)

    return cleaned


@contextmanager
def pinned_dns_context(url: str, *, allow_local_ollama: bool = False):
    """Validates `url` once and pins DNS resolution across both the current task and worker threads."""
    global _ACTIVE_PIN_DEPTH, _BASE_GETADDRINFO
    cleaned = validate_outbound_url(url, allow_local_ollama=allow_local_ollama)
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    host = _normalize_hostname_arg(parsed.hostname)
    port = int(parsed.port or (443 if scheme == "https" else 80))
    env_name = os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).lower()
    is_local_ollama = _is_ollama_local_allowed(allow_local_ollama, env_name) and host in _OLLAMA_LOCAL_HOSTS

    pin_entry: tuple[list[Any] | None, bool]
    with _PIN_LOCK:
        cached = _PINNED_DNS_CACHE.get((host, port))
        pinned_records = cached[1] if (cached and cached[0] > time.monotonic()) else None
        pin_entry = (pinned_records, is_local_ollama)
        _ACTIVE_PINS_BY_ENDPOINT.setdefault((host, port), []).append(pin_entry)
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
            bucket = _ACTIVE_PINS_BY_ENDPOINT.get((host, port))
            if bucket:
                for idx in range(len(bucket) - 1, -1, -1):
                    if bucket[idx] is pin_entry:
                        bucket.pop(idx)
                        break
                if not bucket:
                    _ACTIVE_PINS_BY_ENDPOINT.pop((host, port), None)
            _ACTIVE_PIN_DEPTH = max(0, _ACTIVE_PIN_DEPTH - 1)
            if _ACTIVE_PIN_DEPTH == 0 and _BASE_GETADDRINFO is not None:
                if socket.getaddrinfo is _dispatch_pinned_getaddrinfo:
                    socket.getaddrinfo = _BASE_GETADDRINFO
                _BASE_GETADDRINFO = None


class _PinnedAsyncNetworkBackend(httpcore.AsyncNetworkBackend):
    """Connects TCP directly to the validated pinned IP while preserving TLS SNI and Host verification."""

    def __init__(self, target_host: str, target_port: int, pinned_ip: str | None) -> None:
        from httpcore._backends.anyio import AnyIOBackend

        self._inner = AnyIOBackend()
        self._target_host = target_host
        self._target_port = target_port
        self._pinned_ip = pinned_ip

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ) -> httpcore.AsyncNetworkStream:
        norm_h = _normalize_hostname_arg(host)
        connect_host = host
        if self._pinned_ip and norm_h == self._target_host and int(port) == self._target_port:
            connect_host = self._pinned_ip
        elif norm_h not in _OLLAMA_LOCAL_HOSTS:
            env_name = os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).lower()
            validated = _resolve_and_validate_addrinfo(norm_h, int(port), env_name=env_name)
            if validated:
                connect_host = validated[0][4][0].split("%")[0]
        kwargs: dict[str, Any] = {"timeout": timeout, "local_address": local_address}
        if socket_options is not None:
            kwargs["socket_options"] = socket_options
        return await self._inner.connect_tcp(connect_host, port, **kwargs)

    async def connect_unix_socket(self, path: str, timeout: float | None = None, socket_options=None):
        raise ValueError("SSRF Guard: unix domain sockets are disallowed for outbound HTTP.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def _build_pinned_async_transport(url: str) -> httpx.AsyncHTTPTransport:
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    host = _normalize_hostname_arg(parsed.hostname)
    port = int(parsed.port or (443 if scheme == "https" else 80))
    pinned_ip: str | None = None
    with _PIN_LOCK:
        cached = _PINNED_DNS_CACHE.get((host, port))
        if cached and cached[0] > time.monotonic() and cached[1]:
            pinned_ip = cached[1][0][4][0].split("%")[0]
    transport = httpx.AsyncHTTPTransport(retries=0)
    transport._pool._network_backend = _PinnedAsyncNetworkBackend(host, port, pinned_ip)
    return transport


@asynccontextmanager
async def safe_async_http_client(
    url: str,
    *,
    timeout: float | None = 8.0,
    allow_local_ollama: bool = False,
    client_cls: Any = None,
):
    """Async context manager yielding an httpx.AsyncClient bound to an IP-pinned egress transport."""
    cls = client_cls or httpx.AsyncClient
    with pinned_dns_context(url, allow_local_ollama=allow_local_ollama) as cleaned:
        if cls is _ORIG_HTTPX_ASYNC_CLIENT:
            transport = _build_pinned_async_transport(cleaned)
            client = cls(timeout=timeout, follow_redirects=False, transport=transport)
        else:
            client = cls(timeout=timeout) if timeout is not None else cls()
        async with client as active_client:
            yield active_client
