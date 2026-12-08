"""RFC 6238 TOTP (HMAC-SHA1, 30-second steps, 6 digits), the format every authenticator app supports.

Standard library only. `verify_totp` returns the matched time step, so callers can refuse a code that was
already used (a step at or before the last accepted one).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import Optional
from urllib.parse import quote, urlencode

TOTP_DIGITS = 6
TOTP_PERIOD = 30
SECRET_BYTES = 20  # 160 bits, as RFC 4226 recommends


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode("ascii").rstrip("=")


def _decode_secret(secret_b32: str) -> bytes:
    cleaned = secret_b32.strip().replace(" ", "").upper()
    cleaned += "=" * (-len(cleaned) % 8)
    return base64.b32decode(cleaned, casefold=True)


def totp_at_step(secret_b32: str, step: int) -> str:
    digest = hmac.new(_decode_secret(secret_b32), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10**TOTP_DIGITS)).zfill(TOTP_DIGITS)


def current_step(now: Optional[float] = None) -> int:
    return int((time.time() if now is None else now) // TOTP_PERIOD)


def verify_totp(
    secret_b32: str,
    code: str,
    *,
    now: Optional[float] = None,
    window: int = 1,
    last_used_step: Optional[int] = None,
) -> Optional[int]:
    """Returns the matched step if `code` is valid within +/- `window` steps and newer than `last_used_step`."""
    candidate = (code or "").strip().replace(" ", "")
    if len(candidate) != TOTP_DIGITS or not candidate.isdigit():
        return None
    base = current_step(now)
    for step in range(base - window, base + window + 1):
        if last_used_step is not None and step <= last_used_step:
            continue
        if hmac.compare_digest(totp_at_step(secret_b32, step), candidate):
            return step
    return None


def provisioning_uri(secret_b32: str, account_name: str, issuer: str = "ZELQORA") -> str:
    """otpauth:// URI that authenticator apps import (as a QR code or by pasting)."""
    label = quote(f"{issuer}:{account_name}", safe="@:")
    params = urlencode(
        {"secret": secret_b32, "issuer": issuer, "algorithm": "SHA1", "digits": TOTP_DIGITS, "period": TOTP_PERIOD}
    )
    return f"otpauth://totp/{label}?{params}"
