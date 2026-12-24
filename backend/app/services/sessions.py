"""What ties a session to its account. Each token of a session carries the account's `session_version`; raising it (a new
password does) ends every session started before, on every server and without a list of tokens to revoke."""

from __future__ import annotations

from typing import Any

from app.db.models import UserDB


def session_version(user: UserDB) -> int:
    return getattr(user, "session_version", None) or 0


def session_claims(user: UserDB) -> dict[str, Any]:
    """The claims of an access, refresh or stream token for this user."""
    return {
        "sub": user.id,
        "email": user.email,
        "org_id": user.org_id,
        "role": user.role or "viewer",
        "sv": session_version(user),
    }


def is_current_session(payload: dict[str, Any], user: UserDB) -> bool:
    """False for a token from before the account's sessions were ended. Tokens from before versions existed count as 0."""
    return payload.get("sv", 0) == session_version(user)
