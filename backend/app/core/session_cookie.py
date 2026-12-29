"""The refresh token of a browser session, in a cookie that scripts can't read.

A refresh token renews a session for a week. The browser app used to keep it in localStorage, where any script that got
into the page could copy it and use it elsewhere. In an HttpOnly cookie it can be used by the page, but not read.

The browser app says so with the header `X-Zelqora-Session: cookie`. Then the token is set as a cookie and left out of
the answer, and only then is the cookie read. The header is also what stops another website from using the cookie: a page
of another origin can't send it without the server's permission (CORS), on top of `SameSite=Strict`. Callers without the
header (scripts, API clients) get and send the refresh token in the JSON body, and the cookie does nothing for them.
"""

from __future__ import annotations

from fastapi import Request, Response

from app.core.secret_policy import is_dev_environment
from app.core.security import REFRESH_TOKEN_EXPIRE_DAYS

SESSION_HEADER = "X-Zelqora-Session"
REFRESH_COOKIE = "zelqora_refresh"
# Only the sign-in endpoints get the cookie, not every API call.
REFRESH_COOKIE_PATH = "/api/v1/auth"


def is_cookie_session(request: Request) -> bool:
    return request.headers.get(SESSION_HEADER, "").strip().lower() == "cookie"


def refresh_cookie(request: Request) -> str | None:
    """The refresh token of the browser app's own request; None when the header is missing."""
    return (request.cookies.get(REFRESH_COOKIE) or None) if is_cookie_session(request) else None


def _attributes() -> dict:
    # Production is served over https. Browsers other than Safari also accept a Secure cookie on http://localhost.
    return {"path": REFRESH_COOKIE_PATH, "secure": not is_dev_environment(), "httponly": True, "samesite": "strict"}


def set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(REFRESH_COOKIE, token, max_age=REFRESH_TOKEN_EXPIRE_DAYS * 86400, **_attributes())


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(REFRESH_COOKIE, **_attributes())
