"""The address a request really came from, for rate limits, login lockout and the audit log.

`X-Forwarded-For` is only read when the connection comes from a trusted proxy (`TRUSTED_PROXY_IPS`). Each proxy
appends the address it received the request from, so the header is read from the right: the first address that
isn't a trusted proxy is the client. Entries further left were written by the client itself and are ignored
(nginx's `$proxy_add_x_forwarded_for` keeps whatever header the client sent and appends to it).

`TRUSTED_PROXY_IPS` is a comma-separated list of addresses and networks (`10.0.0.0/8`), default `127.0.0.1,::1`.
`*` trusts any peer as one proxy: the address that proxy reports (the rightmost entry) is the client. Use it only
when every connection comes through that proxy; behind a chain of proxies, list them instead.
"""

from __future__ import annotations

import ipaddress
import logging
import os
from functools import lru_cache
from typing import Optional, Union

from fastapi import Request

logger = logging.getLogger("zelqora.client_ip")

DEFAULT_TRUSTED_PROXIES = "127.0.0.1,::1"

_Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]
_Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]


@lru_cache(maxsize=8)
def _parse_trusted(raw: str) -> tuple[bool, tuple[_Network, ...]]:
    trust_any = False
    networks: list[_Network] = []
    for part in raw.split(","):
        entry = part.strip()
        if not entry:
            continue
        if entry == "*":
            trust_any = True
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            logger.warning("Ignoring %r in TRUSTED_PROXY_IPS: not an IP address or network.", entry)
    return trust_any, tuple(networks)


def trusted_proxies() -> tuple[bool, tuple[_Network, ...]]:
    """(trust any peer, trusted networks) from TRUSTED_PROXY_IPS."""
    return _parse_trusted(os.getenv("TRUSTED_PROXY_IPS", DEFAULT_TRUSTED_PROXIES))


def _address(value: str) -> Optional[_Address]:
    try:
        addr = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def _is_trusted(addr: Optional[_Address], networks: tuple[_Network, ...]) -> bool:
    return addr is not None and any(addr in net for net in networks)


def client_ip(request: Optional[Request]) -> Optional[str]:
    """The client's address: the peer's, or from X-Forwarded-For when the peer is a trusted proxy."""
    if request is None or request.client is None:
        return None
    peer = request.client.host
    trust_any, networks = trusted_proxies()
    if not (trust_any or _is_trusted(_address(peer), networks)):
        return peer

    hops = [h.strip() for v in request.headers.getlist("x-forwarded-for") for h in v.split(",") if h.strip()]
    if not hops:
        return peer
    if trust_any:
        # One proxy: its own entry is the last one. Anything before it came from the client.
        last = _address(hops[-1])
        return str(last) if last is not None else peer

    client = peer
    for hop in reversed(hops):
        addr = _address(hop)
        if addr is None:
            # Not an address, so not written by a proxy we trust: stop at the last address a proxy vouched for.
            break
        client = str(addr)
        if not _is_trusted(addr, networks):
            break
    return client
