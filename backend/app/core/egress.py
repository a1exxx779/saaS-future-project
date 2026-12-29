"""Outbound HTTP / SSRF egress guard: URL validation, CGNAT/private/metadata blocking, strict local Ollama rules,
and per-client IP-pinned transports (async and sync) with dual-stack fallback.

Each pinned transport resolves and validates the target once, then connects straight to the validated IP while
keeping TLS SNI and the Host header, so a DNS answer cannot change between the check and the connect (rebinding).
Nothing here patches `socket.getaddrinfo`: other threads (DB, Redis, OTLP drivers) resolve normally."""

from __future__ import annotations

import asyncio
import functools
import ipaddress
import os
import socket
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from typing import Any
from urllib.parse import urlparse

import httpcore
import httpx

from app.core.secret_policy import is_dev_environment

_ORIG_HTTPX_ASYNC_CLIENT = httpx.AsyncClient
_ORIG_HTTPX_CLIENT = httpx.Client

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

_PIN_LOCK = threading.RLock()
_PIN_TTL_SECONDS = 30.0
_MAX_PIN_CACHE_ENTRIES = 256
_PINNED_DNS_CACHE: dict[tuple[str, int], tuple[float, list[Any]]] = {}


def is_strict_environment(env_name: str | None = None) -> bool:
    return not is_dev_environment(env_name or None)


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


def _resolve_and_validate_addrinfo(
    host: str,
    port: int,
    *,
    env_name: str,
    addrinfo_fn=None,
) -> list[Any]:
    resolver = addrinfo_fn or socket.getaddrinfo
    try:
        addr_info = resolver(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if is_strict_environment(env_name):
            raise ValueError(f"SSRF Guard: unable to resolve outbound host '{host}'.") from exc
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


def _extract_unique_ips(records: list[Any] | None) -> list[str]:
    ips: list[str] = []
    for rec in records or []:
        ip_str = rec[4][0].split("%")[0]
        if ip_str not in ips:
            ips.append(ip_str)
    return ips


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


def _plan_connect(
    host: str,
    port: int,
    *,
    target_host: str,
    target_port: int,
    pinned_ips: list[str],
    is_local_ollama: bool,
) -> tuple[str, list[str] | None]:
    """Decides how a transport may connect: ("as_is", None) only for allowed local Ollama, ("ips", [...]) for
    pinned or literal public IPs, ("resolve", None) when the host must be resolved and validated first.
    Raises ValueError for blocked internal hosts and non-public IP literals."""
    norm_h = _normalize_hostname_arg(host)
    if is_local_ollama and norm_h in _OLLAMA_LOCAL_HOSTS and port == 11434:
        return "as_is", None
    if (
        norm_h in _BLOCKED_HOSTNAMES
        or norm_h in _OLLAMA_LOCAL_HOSTS
        or norm_h.endswith(".local")
        or norm_h.endswith(".internal")
        or norm_h.endswith(".svc")
        or norm_h.endswith(".cluster.local")
    ):
        raise ValueError(f"SSRF Guard: outbound access to internal host '{norm_h}' is blocked.")
    if pinned_ips and norm_h == target_host and port == target_port:
        return "ips", list(pinned_ips)
    try:
        ip_literal = ipaddress.ip_address(norm_h)
    except ValueError:
        ip_literal = None
    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal):
            raise ValueError(f"SSRF Guard: outbound access to non-public IP '{norm_h}' is blocked.")
        return "ips", [str(ip_literal)]
    return "resolve", None


def _current_env_name() -> str:
    return os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).lower()


class _PinnedAsyncNetworkBackend(httpcore.AsyncNetworkBackend):
    """Connects TCP directly to validated pinned IP(s) with dual-stack fallback while preserving TLS SNI and Host."""

    def __init__(
        self,
        target_host: str,
        target_port: int,
        pinned_ips: list[str],
        *,
        is_local_ollama: bool = False,
    ) -> None:
        from httpcore._backends.anyio import AnyIOBackend

        self._inner = AnyIOBackend()
        self._target_host = target_host
        self._target_port = target_port
        self._pinned_ips = list(pinned_ips)
        self._is_local_ollama = is_local_ollama

    async def _connect_candidates(
        self,
        candidates: list[str],
        port: int,
        kwargs: dict[str, Any],
    ) -> httpcore.AsyncNetworkStream:
        last_exc: Exception | None = None
        for ip_candidate in candidates:
            try:
                return await self._inner.connect_tcp(ip_candidate, port, **kwargs)
            except (OSError, httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_exc = exc
        if last_exc is not None:
            raise last_exc
        raise httpcore.ConnectError("SSRF Guard: no validated address to connect to.")

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ) -> httpcore.AsyncNetworkStream:
        eff_port = int(port)
        kwargs: dict[str, Any] = {"timeout": timeout, "local_address": local_address}
        if socket_options is not None:
            kwargs["socket_options"] = socket_options

        mode, ips = _plan_connect(
            host,
            eff_port,
            target_host=self._target_host,
            target_port=self._target_port,
            pinned_ips=self._pinned_ips,
            is_local_ollama=self._is_local_ollama,
        )
        if mode == "as_is":
            return await self._inner.connect_tcp(host, eff_port, **kwargs)
        if mode == "ips":
            return await self._connect_candidates(ips or [], eff_port, kwargs)

        norm_h = _normalize_hostname_arg(host)
        loop = asyncio.get_running_loop()
        validated = await loop.run_in_executor(
            None,
            functools.partial(_resolve_and_validate_addrinfo, norm_h, eff_port, env_name=_current_env_name()),
        )
        candidates = _extract_unique_ips(validated)
        if candidates:
            return await self._connect_candidates(candidates, eff_port, kwargs)
        # Only reachable in development when DNS failed (strict environments raise instead).
        return await self._inner.connect_tcp(host, eff_port, **kwargs)

    async def connect_unix_socket(self, path: str, timeout: float | None = None, socket_options=None):
        raise ValueError("SSRF Guard: unix domain sockets are disallowed for outbound HTTP.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _PinnedSyncNetworkBackend(httpcore.NetworkBackend):
    """Sync twin of _PinnedAsyncNetworkBackend for httpx.Client (GitOps manifest and Argo/Flux fetches)."""

    def __init__(
        self,
        target_host: str,
        target_port: int,
        pinned_ips: list[str],
        *,
        is_local_ollama: bool = False,
    ) -> None:
        from httpcore._backends.sync import SyncBackend

        self._inner = SyncBackend()
        self._target_host = target_host
        self._target_port = target_port
        self._pinned_ips = list(pinned_ips)
        self._is_local_ollama = is_local_ollama

    def _connect_candidates(self, candidates: list[str], port: int, kwargs: dict[str, Any]) -> httpcore.NetworkStream:
        last_exc: Exception | None = None
        for ip_candidate in candidates:
            try:
                return self._inner.connect_tcp(ip_candidate, port, **kwargs)
            except (OSError, httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_exc = exc
        if last_exc is not None:
            raise last_exc
        raise httpcore.ConnectError("SSRF Guard: no validated address to connect to.")

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ) -> httpcore.NetworkStream:
        eff_port = int(port)
        kwargs: dict[str, Any] = {"timeout": timeout, "local_address": local_address}
        if socket_options is not None:
            kwargs["socket_options"] = socket_options

        mode, ips = _plan_connect(
            host,
            eff_port,
            target_host=self._target_host,
            target_port=self._target_port,
            pinned_ips=self._pinned_ips,
            is_local_ollama=self._is_local_ollama,
        )
        if mode == "as_is":
            return self._inner.connect_tcp(host, eff_port, **kwargs)
        if mode == "ips":
            return self._connect_candidates(ips or [], eff_port, kwargs)

        validated = _resolve_and_validate_addrinfo(
            _normalize_hostname_arg(host), eff_port, env_name=_current_env_name()
        )
        candidates = _extract_unique_ips(validated)
        if candidates:
            return self._connect_candidates(candidates, eff_port, kwargs)
        return self._inner.connect_tcp(host, eff_port, **kwargs)

    def connect_unix_socket(self, path: str, timeout: float | None = None, socket_options=None):
        raise ValueError("SSRF Guard: unix domain sockets are disallowed for outbound HTTP.")

    def sleep(self, seconds: float) -> None:
        self._inner.sleep(seconds)


def _pin_targets(url: str, *, allow_local_ollama: bool) -> tuple[str, int, list[str], bool]:
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    host = _normalize_hostname_arg(parsed.hostname)
    port = int(parsed.port or (443 if scheme == "https" else 80))
    is_local_ollama = _is_ollama_local_allowed(allow_local_ollama, _current_env_name()) and host in _OLLAMA_LOCAL_HOSTS

    pinned_ips: list[str] = []
    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        ip_literal = None
    if ip_literal is not None and not _is_disallowed_ip(ip_literal):
        pinned_ips = [str(ip_literal)]
    else:
        with _PIN_LOCK:
            cached = _PINNED_DNS_CACHE.get((host, port))
            if cached and cached[0] > time.monotonic() and cached[1]:
                pinned_ips = _extract_unique_ips(cached[1])
    return host, port, pinned_ips, is_local_ollama


def pinned_curl_resolve(url: str) -> str | None:
    """The addresses `validate_outbound_url` has just checked for this URL, as curl's CURLOPT_RESOLVE takes them, for a
    program that makes its own connection (git). None when there are none: in development, when a name isn't found."""
    host, port, pinned_ips, _ = _pin_targets(url, allow_local_ollama=False)
    if not pinned_ips:
        return None
    return f"{host}:{port}:" + ",".join(f"[{ip}]" if ":" in ip else ip for ip in pinned_ips)


def _build_pinned_sync_transport(url: str, *, allow_local_ollama: bool = False) -> httpx.HTTPTransport:
    host, port, pinned_ips, is_local_ollama = _pin_targets(url, allow_local_ollama=allow_local_ollama)
    transport = httpx.HTTPTransport(retries=0)
    transport._pool._network_backend = _PinnedSyncNetworkBackend(
        host, port, pinned_ips, is_local_ollama=is_local_ollama
    )
    return transport


@contextmanager
def safe_sync_http_client(url: str, *, timeout: float | None = 8.0, allow_local_ollama: bool = False):
    """Sync httpx.Client bound to a per-client IP-pinned transport (no redirects, no proxy env)."""
    cleaned = validate_outbound_url(url, allow_local_ollama=allow_local_ollama)
    transport = _build_pinned_sync_transport(cleaned, allow_local_ollama=allow_local_ollama)
    with _ORIG_HTTPX_CLIENT(timeout=timeout, follow_redirects=False, transport=transport, trust_env=False) as client:
        yield client


def _build_pinned_async_transport(url: str, *, allow_local_ollama: bool = False) -> httpx.AsyncHTTPTransport:
    host, port, pinned_ips, is_local_ollama = _pin_targets(url, allow_local_ollama=allow_local_ollama)
    transport = httpx.AsyncHTTPTransport(retries=0)
    transport._pool._network_backend = _PinnedAsyncNetworkBackend(
        host, port, pinned_ips, is_local_ollama=is_local_ollama
    )
    return transport


@asynccontextmanager
async def safe_async_http_client(
    url: str,
    *,
    timeout: float | None = 8.0,
    allow_local_ollama: bool = False,
    client_cls: Any = None,
):
    """Async context manager yielding an httpx.AsyncClient bound to a per-client IP-pinned egress transport.

    Any real httpx.AsyncClient (or subclass) gets the pinned transport. Other `client_cls` values are test
    doubles that do no networking: the URL is still validated, and the double is built as before."""
    cls = client_cls or _ORIG_HTTPX_ASYNC_CLIENT
    cleaned = validate_outbound_url(url, allow_local_ollama=allow_local_ollama)
    if isinstance(cls, type) and issubclass(cls, _ORIG_HTTPX_ASYNC_CLIENT):
        transport = _build_pinned_async_transport(cleaned, allow_local_ollama=allow_local_ollama)
        async with cls(
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
            trust_env=False,
        ) as active_client:
            yield active_client
        return

    client = cls(timeout=timeout) if timeout is not None else cls()
    async with client as active_client:
        yield active_client
