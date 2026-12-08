"""Rules for secrets that must be strong outside development (JWT signing, field encryption, anchor signing)."""

from __future__ import annotations

import os
from typing import Iterable, Optional

DEV_ENV_NAMES = frozenset({"development", "dev", "local", "test"})
MIN_SECRET_LENGTH = 32
_PLACEHOLDER_MARKERS = ("replace-with", "changeme", "change-me", "your-secret-here")


def is_dev_environment() -> bool:
    """True only for ENVIRONMENT (or ENV) development/dev/local/test; anything else counts as production."""
    return os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).strip().lower() in DEV_ENV_NAMES


def weak_secret_reason(value: Optional[str], *, known_defaults: Iterable[str] = ()) -> Optional[str]:
    """Returns why `value` is unfit as a production secret, or None if it is acceptable."""
    if not value or not value.strip():
        return "is not set"
    if value in set(known_defaults):
        return "is the public development default"
    lowered = value.strip().lower()
    if any(marker in lowered for marker in _PLACEHOLDER_MARKERS):
        return "is still a placeholder value (for example from .env.example)"
    if len(value.strip()) < MIN_SECRET_LENGTH:
        return f"is shorter than {MIN_SECRET_LENGTH} characters"
    return None
