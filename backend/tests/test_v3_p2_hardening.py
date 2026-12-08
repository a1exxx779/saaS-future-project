"""Regression tests for Audit v3 PR 2 hardening (V3-2 SSRF DNS-pinning & CGNAT, V3-7 fail-closed leader lock, V3-8 IP+email lockout & constant-time login)."""

from __future__ import annotations

import socket
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api import auth as auth_module
from app.core import egress
from app.core.egress import validate_outbound_url
from app.core.leader_lock import DistributedLeaderLock
from app.main import app


def test_v3_2_ssrf_blocks_cgnat_and_ipv4_mapped_ipv6():
    disallowed_urls = [
        "http://100.64.0.1:8080/internal",
        "http://100.127.255.254/admin",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "http://[::ffff:100.64.0.1]:8080/",
        "http://[::ffff:127.0.0.1]:8000/",
    ]
    for url in disallowed_urls:
        with pytest.raises(ValueError, match="SSRF Guard"):
            validate_outbound_url(url, allow_local_ollama=False)


def test_v3_2_sync_pinned_transport_prevents_dns_rebinding_toctou(monkeypatch):
    """DNS rebinding: lookup #1 returns a public IP, lookup #2 would return 169.254.169.254. The pinned
    transport connects to the IP validated by lookup #1 and never resolves the host again."""
    call_count = {"n": 0}

    def _rebinding_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", int(port or 443)))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", int(port or 443)))]

    monkeypatch.setattr(socket, "getaddrinfo", _rebinding_getaddrinfo)
    original = socket.getaddrinfo

    cleaned = validate_outbound_url("https://rebind-test.example.com/webhook", allow_local_ollama=False)
    transport = egress._build_pinned_sync_transport(cleaned)
    backend = transport._pool._network_backend
    attempted: list[str] = []
    backend._inner.connect_tcp = lambda host, port, **kw: attempted.append(host) or object()  # type: ignore[method-assign]

    backend.connect_tcp("rebind-test.example.com", 443)
    assert attempted == ["93.184.216.34"]
    assert call_count["n"] == 1

    # A different host that resolves to the metadata IP is refused at connect time.
    with pytest.raises(ValueError, match="non-public IP"):
        backend.connect_tcp("other-rebind.example.com", 443)
    # Nothing was patched process-wide.
    assert socket.getaddrinfo is original


class _BrokenRedis:
    def set(self, *args, **kwargs):
        raise ConnectionError("Redis connection lost")

    def eval(self, *args, **kwargs):
        raise ConnectionError("Redis connection lost")


def test_v3_7_leader_lock_fails_closed_when_redis_configured_and_unreachable(monkeypatch):
    """When Redis is configured (explicit client or REDIS_URL), Redis errors must fail closed rather than split-braining to DB lease."""
    broken = _BrokenRedis()
    lock = DistributedLeaderLock("v3_split_brain_test", ttl_seconds=30, owner_id="pod-1", redis_client=broken)

    assert lock.try_acquire() is False
    assert lock.renew() is False

    # Also test when REDIS_URL is configured in env and connection fails
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:63999/0")
    env_lock = DistributedLeaderLock("v3_env_redis_test", ttl_seconds=30, owner_id="pod-2")
    monkeypatch.setattr(env_lock, "_get_redis", lambda: broken)
    assert env_lock.try_acquire() is False
    assert env_lock.renew() is False


def test_v3_8_login_lockout_is_scoped_by_ip_and_email_and_runs_dummy_bcrypt(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "*")
    email = f"v3-lockout-{uuid.uuid4().hex[:8]}@example.com"

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "ValidPassword123!"},
        )
        assert reg.status_code == 200

        # Attacker from 198.51.100.77 fails 5 times -> locked out (429) from that IP
        attacker_headers = {"X-Forwarded-For": "198.51.100.77"}
        for _ in range(5):
            res = client.post(
                "/api/v1/auth/login",
                headers=attacker_headers,
                json={"email": email, "password": "BadPassword!"},
            )
            assert res.status_code == 401

        locked_attacker = client.post(
            "/api/v1/auth/login",
            headers=attacker_headers,
            json={"email": email, "password": "ValidPassword123!"},
        )
        assert locked_attacker.status_code == 429

        # Legitimate user from 203.0.113.10 is NOT locked out by the attacker's failures
        legit_res = client.post(
            "/api/v1/auth/login",
            headers={"X-Forwarded-For": "203.0.113.10"},
            json={"email": email, "password": "ValidPassword123!"},
        )
        assert legit_res.status_code == 200
        assert "access_token" in legit_res.json()

        # Unknown email still invokes verify_password against _DUMMY_PASSWORD_HASH (constant-time path)
        verified_hashes: list[str] = []
        real_verify = auth_module.verify_password

        def _spy_verify(plain: str, hashed: str) -> bool:
            verified_hashes.append(hashed)
            return real_verify(plain, hashed)

        monkeypatch.setattr(auth_module, "verify_password", _spy_verify)
        unknown_res = client.post(
            "/api/v1/auth/login",
            headers={"X-Forwarded-For": "203.0.113.55"},
            json={"email": f"nonexistent-{uuid.uuid4().hex[:8]}@example.com", "password": "SomePassword123!"},
        )
        assert unknown_res.status_code == 401
        assert verified_hashes == [auth_module._DUMMY_PASSWORD_HASH]


def test_f7_egress_never_patches_socket_getaddrinfo(monkeypatch):
    """F-7 (#68): concurrent pinned clients leave socket.getaddrinfo alone, so DB/Redis driver threads are unaffected."""
    import asyncio

    orig_fn = socket.getaddrinfo

    def _fake_dns(host, port, family=0, type=0, proto=0, flags=0):
        ip = "93.184.216.34" if "a.example" in str(host) else "93.184.216.35"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, int(port or 443)))]

    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns)

    with egress.safe_sync_http_client("https://a.example.com/v1"):
        with egress.safe_sync_http_client("https://b.example.com/v1"):
            assert socket.getaddrinfo is _fake_dns

    async def _run():
        async with egress.safe_async_http_client("https://a.example.com/v1"):
            assert socket.getaddrinfo is _fake_dns

    asyncio.run(_run())
    assert socket.getaddrinfo is _fake_dns
    assert not hasattr(egress, "pinned_dns_context")
    monkeypatch.setattr(socket, "getaddrinfo", orig_fn)


def test_v3_post_merge_leader_lock_recovers_after_transient_redis_outage(monkeypatch):
    """Verifies that DistributedLeaderLock retries Redis initialization/acquisition after a transient Redis failure."""
    state = {"healthy": False}

    class _FlakyRedis:
        def set(self, key, val, nx=False, ex=None):
            if not state["healthy"]:
                raise ConnectionError("Redis booting")
            return True

        def eval(self, *args, **kwargs):
            return 1

    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    lock = DistributedLeaderLock("v3_recovery_lock", ttl_seconds=30, owner_id="pod-recover")
    monkeypatch.setattr("redis.Redis.from_url", lambda *a, **kw: _FlakyRedis())

    # First attempt fails closed while Redis is unhealthy
    assert lock.try_acquire() is False
    # Redis comes online -> next poll tick recovers and acquires leadership
    state["healthy"] = True
    assert lock.try_acquire() is True

