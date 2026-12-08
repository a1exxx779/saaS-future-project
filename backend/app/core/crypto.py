"""Cryptographic utilities for encrypting sensitive cluster secrets and API keys at rest."""

import base64
import hashlib
import logging
import os
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from app.core.secret_policy import weak_secret_reason

logger = logging.getLogger("crypto")

ENC_PREFIX = "enc:v1:"
_DEV_FALLBACK_ENC_KEY = "zelqora_dev_only_encryption_key_do_not_use_in_prod"


_DEV_ENV_NAMES = {"development", "dev", "local", "test"}


def _validate_prod_enc_config() -> None:
    env_name = os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).strip().lower()
    if env_name not in _DEV_ENV_NAMES:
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


def _derive_fernet_key() -> bytes:
    _validate_prod_enc_config()
    raw_key = os.getenv("ZELQORA_ENC_KEY") or _DEV_FALLBACK_ENC_KEY

    # Hash to 32 bytes and base64-encode to standard url-safe Fernet key format
    digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def get_fernet_instance() -> Fernet:
    key = _derive_fernet_key()
    return Fernet(key)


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
        f = get_fernet_instance()
        encrypted_bytes = f.encrypt(plain_text.encode("utf-8"))
        return f"{ENC_PREFIX}{encrypted_bytes.decode('utf-8')}"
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

    # Extract cipher payload
    if cipher_text.startswith(ENC_PREFIX):
        raw_token = cipher_text[len(ENC_PREFIX):]
    else:
        raw_token = cipher_text[4:]  # fallback for 'enc:'

    try:
        f = get_fernet_instance()
        decrypted_bytes = f.decrypt(raw_token.encode("utf-8"))
        return decrypted_bytes.decode("utf-8")
    except InvalidToken:
        logger.error("Failed to decrypt secret: invalid token or encryption key mismatch.")
        return None
    except Exception as e:
        logger.error(f"Failed to decrypt secret: {e}")
        return None


def is_secret_encrypted(text: Optional[str]) -> bool:
    if not text or not isinstance(text, str):
        return False
    return text.startswith(ENC_PREFIX) or text.startswith("enc:")
