"""QA round 6 (QA-028): the cross-pod live-event listener after a network partition.

Each API process relays the other processes' live events from a Redis channel. Its connection waited for the next
message with no timeout, so a connection that died without being closed (Redis failing over to a new address, a
NAT or load balancer dropping an idle connection) left it waiting for good: no error, no reconnect, and no live
events from other processes until a restart.

The Redis here is a small stand-in speaking just enough of the protocol (HELLO, SUBSCRIBE, PING, PUBLISH), in RESP2
and in RESP3 (redis-py 8.2 asks for RESP3). `partition()`
makes it stop answering every connection it has, without closing them, while still accepting new ones.
"""

import asyncio
import socket
import threading

import pytest

from app.api import telemetry_routes as tr

CHANNEL = b"zelqora:telemetry:events"


def _bulk(value: bytes) -> bytes:
    return b"$%d\r\n%s\r\n" % (len(value), value)


class PartitionableRedis:
    def __init__(self):
        self._srv = socket.socket()
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(64)
        self.url = f"redis://127.0.0.1:{self._srv.getsockname()[1]}/0"
        self._lock = threading.Lock()
        self._subscribers: list[socket.socket] = []
        self._resp3: set[socket.socket] = set()
        self._cut: set[socket.socket] = set()
        self._all: list[socket.socket] = []
        self._stop = threading.Event()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        self._srv.settimeout(0.1)
        while not self._stop.is_set():
            try:
                conn, _ = self._srv.accept()
            except OSError:
                continue
            with self._lock:
                self._all.append(conn)
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket):
        buf = b""
        conn.settimeout(0.1)
        while not self._stop.is_set():
            try:
                chunk = conn.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                return
            if not chunk:
                return
            if conn in self._cut:
                continue  # partitioned: whatever arrives is lost, nothing is answered
            buf += chunk
            while True:
                command, buf = self._parse(buf)
                if command is None:
                    break
                self._answer(conn, command)

    @staticmethod
    def _parse(buf: bytes):
        if not buf.startswith(b"*") or b"\r\n" not in buf:
            return None, buf
        head, rest = buf.split(b"\r\n", 1)
        args = []
        for _ in range(int(head[1:])):
            if b"\r\n" not in rest:
                return None, buf
            size_line, rest = rest.split(b"\r\n", 1)
            size = int(size_line[1:])
            if len(rest) < size + 2:
                return None, buf
            args.append(rest[:size])
            rest = rest[size + 2:]
        return args, rest

    def _answer(self, conn, args):
        name = args[0].upper()
        resp3 = conn in self._resp3
        if name == b"HELLO" and len(args) > 1 and args[1] == b"3":
            self._resp3.add(conn)
            conn.sendall(b"%3\r\n+server\r\n+redis\r\n+version\r\n+7.2.0\r\n+proto\r\n:3\r\n")
        elif name == b"SUBSCRIBE":
            with self._lock:
                self._subscribers.append(conn)
            conn.sendall((b">3\r\n" if resp3 else b"*3\r\n") + _bulk(b"subscribe") + _bulk(args[1]) + b":1\r\n")
        elif name == b"PING" and conn in self._subscribers:
            message = args[1] if len(args) > 1 else b""
            # RESP3 answers a subscribed PING as usual; RESP2 as a ["pong", message] array.
            conn.sendall(_bulk(message) if resp3 else b"*2\r\n" + _bulk(b"pong") + _bulk(message))
        elif name == b"PING":
            conn.sendall(b"+PONG\r\n")
        elif name == b"PUBLISH":
            conn.sendall(b":%d\r\n" % self.publish(args[2]))
        else:
            conn.sendall(b"+OK\r\n")

    def live_subscribers(self) -> int:
        with self._lock:
            return len([c for c in self._subscribers if c not in self._cut])

    def publish(self, data: bytes) -> int:
        sent = 0
        with self._lock:
            targets = [c for c in self._subscribers if c not in self._cut]
        for conn in targets:
            try:
                kind = b">3\r\n" if conn in self._resp3 else b"*3\r\n"
                conn.sendall(kind + _bulk(b"message") + _bulk(CHANNEL) + _bulk(data))
                sent += 1
            except OSError:
                pass
        return sent

    def partition(self):
        """Every connection open now stops being answered and stays open (packets dropped, no FIN, no RST)."""
        with self._lock:
            self._cut.update(self._all)

    def close(self):
        self._stop.set()
        self._srv.close()
        with self._lock:
            for conn in self._all:
                try:
                    conn.close()
                except OSError:
                    pass


@pytest.fixture
def redis_server():
    server = PartitionableRedis()
    yield server
    server.close()


async def _until(condition, seconds: float) -> bool:
    deadline = asyncio.get_running_loop().time() + seconds
    while asyncio.get_running_loop().time() < deadline:
        if condition():
            return True
        await asyncio.sleep(0.05)
    return condition()


async def _next_event(queue: asyncio.Queue, seconds: float):
    try:
        return await asyncio.wait_for(queue.get(), seconds)
    except asyncio.TimeoutError:
        return None


def test_the_listener_reconnects_after_its_connection_silently_dies(redis_server, monkeypatch):
    # Shortened for the test; in production a read waits 1 s, the listener pings after 10 s of quiet and gives up after 30 s.
    monkeypatch.setattr(tr, "LIVE_EVENTS_PING_SECONDS", 0.2, raising=False)
    monkeypatch.setattr(tr, "LIVE_EVENTS_SILENCE_SECONDS", 0.8, raising=False)
    monkeypatch.setattr(tr, "LIVE_EVENTS_READ_SECONDS", 0.05, raising=False)

    async def scenario():
        broadcaster = tr.EventBroadcaster(redis_url=redis_server.url)
        await broadcaster.start()
        queue = broadcaster.subscribe()
        try:
            assert await _until(lambda: redis_server.live_subscribers() == 1, 5)
            redis_server.publish(b'{"event": "BEFORE"}')
            assert (await _next_event(queue, 3)) == {"event": "BEFORE"}

            redis_server.partition()

            # Without a check on the connection, the listener waits on the dead one for good.
            assert await _until(lambda: redis_server.live_subscribers() == 1, 6), "the listener never reconnected"
            redis_server.publish(b'{"event": "AFTER"}')
            assert (await _next_event(queue, 3)) == {"event": "AFTER"}
        finally:
            await broadcaster.close()

    asyncio.run(scenario())


def test_a_quiet_channel_keeps_its_connection(redis_server, monkeypatch):
    # No events for several silence limits: the pings keep the connection, nothing reconnects.
    monkeypatch.setattr(tr, "LIVE_EVENTS_PING_SECONDS", 0.2, raising=False)
    monkeypatch.setattr(tr, "LIVE_EVENTS_SILENCE_SECONDS", 0.8, raising=False)
    monkeypatch.setattr(tr, "LIVE_EVENTS_READ_SECONDS", 0.05, raising=False)

    async def scenario():
        broadcaster = tr.EventBroadcaster(redis_url=redis_server.url)
        await broadcaster.start()
        queue = broadcaster.subscribe()
        try:
            assert await _until(lambda: redis_server.live_subscribers() == 1, 5)
            await asyncio.sleep(3)
            assert len(redis_server._subscribers) == 1  # still the first subscription: no reconnect
            redis_server.publish(b'{"event": "QUIET"}')
            assert (await _next_event(queue, 3)) == {"event": "QUIET"}
        finally:
            await broadcaster.close()

    asyncio.run(scenario())
