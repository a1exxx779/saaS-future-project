"""Serving the built website from the API process, for a host that runs ZELQORA as one service (FRONTEND_DIST_DIR).

Everywhere else nginx serves it (frontend/nginx.conf) and this stays off. The API's routes always win: a file, or
index.html for a page the browser navigates to, is only looked for when no route matches. The headers and the content
security policy are the ones nginx sends; tests/test_render_single_service.py compares the two.
"""

from __future__ import annotations

import os
import re
from typing import Optional

from fastapi import FastAPI
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SECURITY_HEADERS = {
    "X-Frame-Options": "SAMEORIGIN",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
# Only over HTTPS: browsers then refuse plain HTTP for this address for a year. Not for its subdomains, which may be
# other people's.
STRICT_TRANSPORT_SECURITY = "max-age=31536000"
# {sockets}: this host's ws:// and wss:// addresses, for browsers whose 'self' doesn't cover WebSockets.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; connect-src 'self'{sockets}; img-src 'self' data: blob:; "
    "worker-src 'self' blob:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'"
)
_HOST = re.compile(r"([A-Za-z0-9.-]+)(?::\d+)?")


def website_dir() -> Optional[str]:
    """The folder with the built website, or None when another server serves it."""
    return os.getenv("FRONTEND_DIST_DIR", "").strip() or None


def content_security_policy(host: str) -> str:
    # The Host header is the client's own text: anything but a plain host name stays out of the policy.
    match = _HOST.fullmatch(host)
    sockets = f" ws://{match[1]} wss://{match[1]}" if match else ""
    return CONTENT_SECURITY_POLICY.format(sockets=sockets)


class WebsiteHeadersMiddleware:
    """Adds nginx's security headers to every answer, and says how long the website's files may be kept."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        policy = content_security_policy(Headers(scope=scope).get("host", ""))

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
                headers.setdefault("Content-Security-Policy", policy)
                if scope.get("scheme") == "https":
                    headers.setdefault("Strict-Transport-Security", STRICT_TRANSPORT_SECURITY)
                if path.startswith("/assets/") and message["status"] in (200, 304):
                    # Vite puts a hash of the content in these names, so a name never changes its content.
                    headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
                elif headers.get("content-type", "").startswith("text/html"):
                    # index.html names the current files: a copy kept over a deploy would ask for deleted ones.
                    headers.setdefault("Cache-Control", "no-cache")
            await send(message)

        await self.app(scope, receive, send_with_headers)


def serve_website(app: FastAPI, directory: str) -> None:
    """Serves the build in `directory`. Raises RuntimeError at startup when it has no index.html."""
    app.frontend("/", directory=directory, fallback="index.html", check_dir=True)
    app.add_middleware(WebsiteHeadersMiddleware)
