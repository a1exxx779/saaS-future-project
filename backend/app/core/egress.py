"""Outbound HTTP / SSRF egress guard for user-supplied webhook, AI, and GitOps URLs."""

import ipaddress
import os
import socket
from urllib.parse import urlparse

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


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_outbound_url(url: str, *, allow_local_ollama: bool = False) -> str:
    """Validates an outbound URL against SSRF targets (private, loopback, link-local, metadata IPs)."""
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
    try:
        addr_info = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if env_name in ("production", "prod"):
            raise ValueError(f"SSRF Guard: unable to resolve outbound host '{host}'.") from exc
        # DNS may be unavailable in offline dev/unit tests; literal/hostname checks above still apply.
        return cleaned

    for _, _, _, _, sockaddr in addr_info:
        resolved_ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
        if _is_disallowed_ip(resolved_ip):
            raise ValueError(f"SSRF Guard: host '{host}' resolved to non-public IP '{resolved_ip}'.")

    return cleaned
