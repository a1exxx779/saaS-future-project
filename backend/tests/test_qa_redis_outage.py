"""QA round 3: the API while Redis is down or not answering.

Each Redis use already falls back (memory, the database, or no cache), but each call waited for its timeout and the
client's retries first, on every request: about 1.5 s per request, `/healthz` included, and 3 to 6 s per agent push
(QA-018). After a failure Redis is now skipped for a few seconds (app.core.redis_breaker). The replay guard also
keeps its claims in memory, so a replay arriving while Redis is down is still refused (QA-017).
"""

import gc
import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core import redis_breaker, replay_guard
from app.main import app

client = TestClient(app)


@pytest.fixture
def hung_redis(monkeypatch):
    """REDIS_URL pointing at a server that accepts connections and never answers (a partition, an overloaded Redis)."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(256)
    held = []
    stop = threading.Event()

    def accept():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                held.append(srv.accept()[0])
            except OSError:
                continue

    t = threading.Thread(target=accept, daemon=True)
    t.start()
    url = f"redis://127.0.0.1:{srv.getsockname()[1]}/0"
    monkeypatch.setenv("REDIS_URL", url)
    monkeypatch.setattr(settings, "REDIS_URL", url)
    yield url
    stop.set()
    t.join(timeout=2)
    for c in held:
        c.close()
    srv.close()


@pytest.fixture
def no_memory_pauses():
    """Python's memory clean-up happens before a timed test, not in the middle of it.

    Late in the suite, with the leftovers of thousands of tests, one clean-up stops the process for about 0.3 s. That
    says nothing about the API, and failed a limit of 0.3 s in CI when it fell on a timed request.
    """
    gc.collect()
    gc.disable()
    yield
    gc.enable()


def test_requests_stay_fast_while_redis_does_not_answer(hung_redis, no_memory_pauses):
    timings = []
    for _ in range(6):
        started = time.perf_counter()
        assert client.get("/healthz").status_code == 200
        timings.append(time.perf_counter() - started)
    # The first request finds out Redis is down; the others skip it instead of waiting for it again.
    assert max(timings[1:]) < 0.3, timings
    assert not redis_breaker.redis_usable()


def test_redis_is_tried_again_after_the_cooldown(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(redis_breaker.time, "monotonic", lambda: now[0])
    redis_breaker.redis_failed("test", RuntimeError("down"))
    assert not redis_breaker.redis_usable()
    now[0] += redis_breaker.COOLDOWN_SECONDS - 0.1
    assert not redis_breaker.redis_usable()
    now[0] += 0.2
    assert redis_breaker.redis_usable()


class _FlakyRedis:
    """A Redis that answers `set` until `down` is set, then fails."""

    def __init__(self):
        self.keys: set[str] = set()
        self.down = False
        self.calls = 0

    def set(self, key, value, nx=False, ex=None):
        self.calls += 1
        if self.down:
            raise ConnectionError("Redis went away")
        if nx and key in self.keys:
            return None
        self.keys.add(key)
        return True


def test_a_replay_arriving_while_redis_is_down_is_still_refused(monkeypatch):
    fake = _FlakyRedis()
    monkeypatch.setattr(replay_guard, "_redis_client", lambda: fake)
    key = f"{time.time()}:v0=signature"

    assert replay_guard.claim_once("slack-r3", key, 60) is True  # the original, claimed in Redis
    fake.down = True
    assert replay_guard.claim_once("slack-r3", key, 60) is False  # its replay, while Redis is down


def test_a_replay_seen_only_by_another_process_is_refused_through_redis(monkeypatch):
    fake = _FlakyRedis()
    monkeypatch.setattr(replay_guard, "_redis_client", lambda: fake)
    key = f"{time.time()}:v0=other-process"
    fake.keys.add(f"zelqora:replay:slack-r3:{replay_guard.hashlib.sha256(f'slack-r3:{key}'.encode()).hexdigest()}")

    assert replay_guard.claim_once("slack-r3", key, 60) is False


def test_redis_is_not_called_while_skipped(monkeypatch):
    fake = _FlakyRedis()
    fake.down = True
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(replay_guard, "_CLIENTS", {"redis://127.0.0.1:1/0": fake})

    assert replay_guard.claim_once("slack-r3", f"{time.time()}:a", 60) is True  # Redis fails: memory decides
    assert fake.calls == 1
    assert replay_guard.claim_once("slack-r3", f"{time.time()}:b", 60) is True
    assert fake.calls == 1  # skipped: no second wait for a Redis that just failed
