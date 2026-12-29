"""Cryptographic utilities for encrypting sensitive cluster secrets and API keys at rest.

Secrets are encrypted with ZELQORA_ENC_KEY. To replace that key, the one before it goes in ZELQORA_ENC_KEY_PREVIOUS:
secrets are then read with either, written with the new one, and app.services.encryption_key encrypts the stored ones
again."""

import base64
import hashlib
import logging
import os
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from app.core.secret_policy import is_dev_environment, weak_secret_reason

logger = logging.getLogger("crypto")

ENC_PREFIX = "enc:v1:"
_DEV_FALLBACK_ENC_KEY = "zelqora_dev_only_encryption_key_do_not_use_in_prod"



def _validate_prod_enc_config() -> None:
    if not is_dev_environment():
        raw_key = os.getenv("ZELQORA_ENC_KEY", "")
        if not raw_key:
            raise RuntimeError(
                "Critical Security Error: ZELQORA_ENC_KEY must be configured in non-development environments."
            )
        reason = weak_secret_reason(raw_key, known_defaults=(_DEV_FALLBACK_ENC_KEY,))
        if reason:
            raise RuntimeError(f"Critical Security Error: ZELQORA_ENC_KEY {reason}.")
        jwt_key = os.getenv("JWT_SECRET_KEY", "")
        if jwt_key and raw_key == jwt_key:
            raise RuntimeError(
                "Critical Security Error: ZELQORA_ENC_KEY must be distinct from JWT_SECRET_KEY."
            )


_validate_prod_enc_config()


def current_key() -> str:
    _validate_prod_enc_config()
    return os.getenv("ZELQORA_ENC_KEY") or _DEV_FALLBACK_ENC_KEY


def previous_keys() -> list[str]:
    """The key that ZELQORA_ENC_KEY replaced, as set in ZELQORA_ENC_KEY_PREVIOUS; also without the spaces or the line
    end that pasting can add. Empty when no key is being replaced. A weak one is accepted: that may be why it goes."""
    raw = os.getenv("ZELQORA_ENC_KEY_PREVIOUS", "")
    return [key for key in dict.fromkeys((raw, raw.strip())) if key.strip() and key != current_key()]


def _fernet(raw_key: str) -> Fernet:
    # Hash to 32 bytes and base64-encode to standard url-safe Fernet key format
    digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _encrypt(plain_text: str) -> str:
    return f"{ENC_PREFIX}{_fernet(current_key()).encrypt(plain_text.encode('utf-8')).decode('utf-8')}"


def _decrypt(cipher_text: str, raw_key: str) -> Optional[str]:
    """None when the secret wasn't encrypted with this key."""
    raw_token = cipher_text.removeprefix(ENC_PREFIX).removeprefix("enc:")  # some have no version
    try:
        return _fernet(raw_key).decrypt(raw_token.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return None


def renew_secret(cipher_text: str) -> tuple[str, str]:
    """What to store for an encrypted secret, and why: `current` (it uses the current key: the same), `renewed` (the
    previous key read it: encrypted with the current one) or `unreadable` (neither key reads it: the same)."""
    if _decrypt(cipher_text, current_key()) is not None:
        return "current", cipher_text
    for key in previous_keys():
        plain_text = _decrypt(cipher_text, key)
        if plain_text is not None:
            return "renewed", _encrypt(plain_text)
    return "unreadable", cipher_text


def encrypt_secret(plain_text: Optional[str]) -> Optional[str]:
    """Encrypts plaintext string with Fernet and adds an encryption version prefix."""
    if plain_text is None:
        return None
    if not isinstance(plain_text, str) or not plain_text:
        return plain_text

    # Skip if already encrypted
    if plain_text.startswith(ENC_PREFIX) or plain_text.startswith("enc:"):
        return plain_text

    # Skip agent-push placeholder
    if plain_text == "agent-push":
        return plain_text

    try:
        return _encrypt(plain_text)
    except Exception as e:
        logger.error(f"Failed to encrypt secret: {e}")
        raise RuntimeError("Failed to encrypt sensitive secret.") from e


def decrypt_secret(cipher_text: Optional[str]) -> Optional[str]:
    """Decrypts a previously encrypted secret. Returns original string if not encrypted."""
    if cipher_text is None:
        return None
    if not isinstance(cipher_text, str) or not cipher_text:
        return cipher_text

    # Not encrypted, return as-is
    if not (cipher_text.startswith(ENC_PREFIX) or cipher_text.startswith("enc:")):
        return cipher_text

    try:
        for key in (current_key(), *previous_keys()):
            plain_text = _decrypt(cipher_text, key)
            if plain_text is not None:
                return plain_text
        logger.error("Failed to decrypt secret: invalid token or encryption key mismatch.")
        return None
    except Exception as e:
        logger.error(f"Failed to decrypt secret: {e}")
        return None


def is_secret_encrypted(text: Optional[str]) -> bool:
    if not text or not isinstance(text, str):
        return False
    return text.startswith(ENC_PREFIX) or text.startswith("enc:")
