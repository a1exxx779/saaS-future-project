"""Issue #75, item 26 part A: the client's real address behind proxies, and agent pushes limited per token."""

import asyncio
import time

import pytest
from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from app import main
from app.core.client_ip import client_ip
from app.main import RateLimitMiddleware


def _request(peer: str, *forwarded_for: str) -> Request:
    headers = [(b"x-forwarded-for", value.encode()) for value in forwarded_for]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers, "client": (peer, 40000)})


@pytest.fixture
def trust(monkeypatch):
    def _set(value: str) -> None:
        monkeypatch.setenv("TRUSTED_PROXY_IPS", value)

    return _set


def test_an_untrusted_peer_cannot_claim_another_address(trust):
    trust("127.0.0.1")
    assert client_ip(_request("198.51.100.42", "203.0.113.99")) == "198.51.100.42"


def test_through_a_trusted_proxy_the_entry_it_appended_is_the_client_not_the_one_the_client_wrote(trust):
    trust("127.0.0.1")
    # nginx's $proxy_add_x_forwarded_for keeps the client's own header and appends the address it saw.
    assert client_ip(_request("127.0.0.1", "6.6.6.6, 203.0.113.9")) == "203.0.113.9"
    assert client_ip(_request("127.0.0.1", "203.0.113.9")) == "203.0.113.9"


def test_a_chain_of_trusted_proxies_is_walked_from_the_right(trust):
    trust("127.0.0.1, 10.0.0.0/8")
    assert client_ip(_request("127.0.0.1", "6.6.6.6, 203.0.113.9, 10.1.2.3")) == "203.0.113.9"
    # Every hop trusted: the leftmost is as far as the proxies vouch for.
    assert client_ip(_request("127.0.0.1", "10.0.0.5, 10.1.2.3")) == "10.0.0.5"


def test_star_trusts_one_proxy_hop_only(trust):
    trust("*")
    assert client_ip(_request("172.18.0.4", "6.6.6.6, 203.0.113.9")) == "203.0.113.9"
    assert client_ip(_request("172.18.0.4", "198.51.100.77")) == "198.51.100.77"


def test_an_entry_that_is_not_an_address_stops_the_walk(trust):
    trust("127.0.0.1")
    assert client_ip(_request("127.0.0.1", "203.0.113.9, not-an-ip")) == "127.0.0.1"
    trust("*")
    assert client_ip(_request("127.0.0.1", "unknown")) == "127.0.0.1"


def test_several_forwarded_for_headers_are_read_as_one_list(trust):
    trust("127.0.0.1")
    assert client_ip(_request("127.0.0.1", "6.6.6.6", "203.0.113.9")) == "203.0.113.9"


def test_without_forwarded_for_the_peer_is_the_client(trust):
    trust("127.0.0.1")
    assert client_ip(_request("127.0.0.1")) == "127.0.0.1"


def test_ipv4_mapped_peers_and_networks_match(trust):
    trust("172.16.0.0/12")
    assert client_ip(_request("::ffff:172.18.0.4", "203.0.113.9")) == "203.0.113.9"


def test_entries_that_are_not_addresses_are_ignored_in_the_setting(trust):
    trust("proxy.internal, 127.0.0.1")
    assert client_ip(_request("127.0.0.1", "203.0.113.9")) == "203.0.113.9"
    assert client_ip(_request("10.0.0.1", "203.0.113.9")) == "10.0.0.1"


# --- The rate limiter ---------------------------------------------------------------------------------------


@pytest.fixture
def limiter_app(monkeypatch):
    """The real middleware around stand-in routes; tokens starting with "good" are valid."""
    from app.config import settings

    monkeypatch.setattr(main, "RATE_LIMITS", dict(main.DEFAULT_RATE_LIMITS))
    monkeypatch.setattr(settings, "REDIS_URL", None)
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1")
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)

    @app.post("/api/v1/telemetry/push")
    def _push(x_zelqora_agent_token: str | None = Header(None)):
        if not x_zelqora_agent_token:
            raise HTTPException(status_code=401)
        if not x_zelqora_agent_token.startswith("good"):
            raise HTTPException(status_code=403)
        return {"status": "success"}

    @app.post("/api/v1/auth/login")
    def _login():
        return {"ok": True}

    return app


def _push(client: TestClient, token: str | None, forwarded_for: str | None = None) -> int:
    headers = {}
    if token:
        headers["X-Zelqora-Agent-Token"] = token
    if forwarded_for:
        headers["X-Forwarded-For"] = forwarded_for
    return client.post("/api/v1/telemetry/push", headers=headers).status_code


def test_many_agents_behind_one_address_are_not_refused(limiter_app):
    client = TestClient(limiter_app, client=("198.51.100.10", 40000))
    # 60 agents pushing 4 times (one minute at the 15 s interval): 240 pushes, twice the old per-address limit.
    codes = [_push(client, f"good-{agent}") for _ in range(4) for agent in range(60)]
    assert set(codes) == {200}


def test_one_agent_token_is_limited_on_its_own(limiter_app):
    client = TestClient(limiter_app, client=("198.51.100.11", 40000))
    limit = main.DEFAULT_RATE_LIMITS["push"]
    assert all(_push(client, "good-busy") == 200 for _ in range(limit))
    assert _push(client, "good-busy") == 429
    assert _push(client, "good-other") == 200  # the same address, another agent


def test_an_address_sending_invalid_tokens_is_cut_off(limiter_app):
    attacker = TestClient(limiter_app, client=("198.51.100.12", 40000))
    limit = main.DEFAULT_RATE_LIMITS["push_denied"]
    # Every guess uses a new token, so the per-token limit never applies; the refusals are counted per address.
    assert [_push(attacker, f"guess-{i}") for i in range(limit)] == [403] * limit
    assert _push(attacker, "guess-next") == 429
    assert _push(attacker, None) == 429
    assert _push(attacker, "good-agent") == 429  # the address is cut off for the rest of the window
    assert _push(TestClient(limiter_app, client=("198.51.100.13", 40000)), "good-agent") == 200


def test_pushes_without_a_token_count_as_refused(limiter_app):
    client = TestClient(limiter_app, client=("198.51.100.14", 40000))
    limit = main.DEFAULT_RATE_LIMITS["push_denied"]
    assert [_push(client, None) for _ in range(limit)] == [401] * limit
    assert _push(client, None) == 429


def test_one_address_has_an_overall_ceiling(limiter_app, monkeypatch):
    monkeypatch.setitem(main.RATE_LIMITS, "push_ip", 5)
    client = TestClient(limiter_app, client=("198.51.100.15", 40000))
    assert [_push(client, f"good-{i}") for i in range(6)] == [200] * 5 + [429]


def test_rotating_a_forged_forwarded_for_does_not_escape_the_login_limit(limiter_app):
    # Through a trusted proxy (127.0.0.1) that appends the attacker's real address after their forged entry.
    proxy = TestClient(limiter_app, client=("127.0.0.1", 40000))
    limit = main.DEFAULT_RATE_LIMITS["auth"]
    codes = [
        proxy.post("/api/v1/auth/login", headers={"X-Forwarded-For": f"10.9.{i}.1, 198.51.100.66"}).status_code
        for i in range(limit + 1)
    ]
    assert codes == [200] * limit + [429]
    # Another client through the same proxy has its own limit.
    assert proxy.post("/api/v1/auth/login", headers={"X-Forwarded-For": "198.51.100.67"}).status_code == 200


class _FakeRedis:
    def __init__(self):
        self.values: dict[str, int] = {}

    async def incr(self, key):
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    async def expire(self, key, seconds):
        return True

    async def get(self, key):
        value = self.values.get(key)
        return None if value is None else str(value).encode()


def test_refused_pushes_are_counted_in_redis_when_configured(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(main, "RATE_LIMITS", dict(main.DEFAULT_RATE_LIMITS))
    monkeypatch.setattr(settings, "REDIS_URL", "redis://redis:6379/0")
    fake = _FakeRedis()
    mw = RateLimitMiddleware(FastAPI())
    mw._redis = fake

    async def scenario():
        limit = main.DEFAULT_RATE_LIMITS["push_denied"]
        for _ in range(limit):
            assert await mw._is_over("198.51.100.20", "push_denied") is False
            await mw._count("198.51.100.20", "push_denied")
        return await mw._is_over("198.51.100.20", "push_denied")

    assert asyncio.run(scenario()) is True
    window = int(time.time() // main.RATE_LIMIT_WINDOW_SECONDS)
    assert fake.values == {f"zelqora:ratelimit:push_denied:198.51.100.20:{window}": main.DEFAULT_RATE_LIMITS["push_denied"]}
    assert mw.requests == {}  # nothing fell back to process memory
