"""What ties a session to its account. Each token of a session carries the account's `session_version`; raising it (a new
password does) ends every session started before, on every server and without a list of tokens to revoke."""

from __future__ import annotations

import time
from typing import Any

from app.db.models import UserDB


def session_version(user: UserDB) -> int:
    return getattr(user, "session_version", None) or 0


def session_claims(user: UserDB) -> dict[str, Any]:
    """The claims of an access, refresh or stream token for this user. A new session's also have `signed_in_at`."""
    return {
        "sub": user.id,
        "email": user.email,
        "org_id": user.org_id,
        "role": user.role or "viewer",
        "sv": session_version(user),
    }


def signed_in_within(payload: dict[str, Any], seconds: int) -> bool:
    """Whether the session of this token began with a sign-in at most `seconds` ago. Renewing a session keeps its time
    (`signed_in_at`); tokens from before it was recorded don't count as recent."""
    signed_in_at = payload.get("signed_in_at")
    return isinstance(signed_in_at, int) and 0 <= time.time() - signed_in_at <= seconds


def is_current_session(payload: dict[str, Any], user: UserDB) -> bool:
    """False for a token from before the account's sessions were ended. Tokens from before versions existed count as 0."""
    return payload.get("sv", 0) == session_version(user)
