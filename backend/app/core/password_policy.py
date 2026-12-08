"""Password rules for local accounts (NIST SP 800-63B style: length plus a blocklist, no composition rules)."""

from __future__ import annotations

import re
from typing import Optional

MIN_PASSWORD_LENGTH = 12
# bcrypt only uses the first 72 bytes; refusing longer input avoids silently ignoring part of the password.
MAX_PASSWORD_BYTES = 72

# Most common passwords from public breach corpora that are at least MIN_PASSWORD_LENGTH long, plus
# product-specific guesses. Compared case-insensitively after trimming.
_COMMON_PASSWORDS = frozenset(
    p.lower()
    for p in (
        "123456789012",
        "1234567890123",
        "12345678901234",
        "123456789123",
        "123123123123",
        "111111111111",
        "000000000000",
        "qwertyuiopas",
        "qwerty123456",
        "qwertyuiop123",
        "1q2w3e4r5t6y",
        "1qaz2wsx3edc",
        "zaq12wsxcde3",
        "asdfghjkl123",
        "password1234",
        "password12345",
        "password123!",
        "password@123",
        "passw0rd1234",
        "p@ssw0rd1234",
        "p@ssword1234",
        "mypassword123",
        "iloveyou1234",
        "welcome12345",
        "welcome@1234",
        "letmein12345",
        "administrator",
        "administrator1",
        "admin1234567",
        "admin@123456",
        "adminadmin123",
        "changeme1234",
        "changeme123!",
        "football1234",
        "baseball1234",
        "sunshine1234",
        "princess1234",
        "superman1234",
        "starwars1234",
        "trustno11234",
        "abc123456789",
        "abcdefghijkl",
        "abcd12345678",
        "aaaaaaaaaaaa",
        "monkey123456",
        "dragon123456",
        "master123456",
        "secret123456",
        "computer1234",
        "internet1234",
        "kubernetes123",
        "kubernetes1234",
        "zelqora12345",
        "zelqora123456",
        "zelqora2026!!",
        "k8spulse1234",
    )
)


def password_policy_violation(password: str, *, email: Optional[str] = None) -> Optional[str]:
    """Returns a user-facing reason the password is not acceptable, or None if it is."""
    if not isinstance(password, str):
        return "Password must be a string."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return f"Password must be at most {MAX_PASSWORD_BYTES} bytes long."
    normalized = password.strip().lower()
    if normalized in _COMMON_PASSWORDS:
        return "This password is too common. Choose a less predictable one."
    if len(set(normalized)) <= 3:
        return "Password is too repetitive. Use more distinct characters."
    if re.fullmatch(r"(.{1,4})\1+", normalized):
        return "Password is a repeated pattern. Choose a less predictable one."
    if email:
        local = email.strip().lower().split("@", 1)[0]
        if normalized == email.strip().lower() or (len(local) >= 4 and local in normalized):
            return "Password must not contain your email name."
    return None
