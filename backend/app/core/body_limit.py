"""ASGI middleware that caps request bodies however they arrive (Content-Length, chunked, or a lying header).

The body is read up to the limit before the app runs and then replayed to it, so no route can be made to
buffer more than `max_bytes`. Over the limit the client gets 413 and the app never sees the request.
Route-level limits (for example the 5 MiB telemetry cap) still apply on top of this.
"""

from __future__ import annotations

import json
import os
from typing import Any, Awaitable, Callable

DEFAULT_MAX_REQUEST_BODY_BYTES = 6 * 1024 * 1024  # matches nginx client_max_body_size 6m

Scope = dict[str, Any]
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


def max_request_body_bytes() -> int:
    try:
        return max(1024, int(os.getenv("MAX_REQUEST_BODY_BYTES", str(DEFAULT_MAX_REQUEST_BODY_BYTES))))
    except ValueError:
        return DEFAULT_MAX_REQUEST_BODY_BYTES


class BodySizeLimitMiddleware:
    def __init__(self, app: Callable[..., Awaitable[None]], max_bytes: int | None = None) -> None:
        self.app = app
        self.max_bytes = max_bytes if max_bytes is not None else max_request_body_bytes()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or scope.get("method", "GET") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        for name, value in scope.get("headers") or []:
            if name == b"content-length":
                try:
                    if int(value) > self.max_bytes:
                        await self._reject(send)
                        return
                except ValueError:
                    await self._reject(send, status=400, detail="Invalid Content-Length header.")
                    return

        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            body = message.get("body", b"")
            total += len(body)
            if total > self.max_bytes:
                await self._reject(send)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break

        buffered = b"".join(chunks)
        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    async def _reject(self, send: Send, status: int = 413, detail: str | None = None) -> None:
        payload = json.dumps(
            {"detail": detail or f"Request body exceeds the {self.max_bytes} byte limit."}
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())],
            }
        )
        await send({"type": "http.response.body", "body": payload})
