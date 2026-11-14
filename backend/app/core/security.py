import logging
import os
import re
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

logger = logging.getLogger("security")

DEFAULT_DEV_SECRET = "k8s_pulse_super_secret_jwt_key_2026"
SECRET_KEY = os.getenv("JWT_SECRET_KEY", DEFAULT_DEV_SECRET)
ENV_NAME = os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).lower()

if ENV_NAME in ("production", "prod"):
    if not os.getenv("JWT_SECRET_KEY") or SECRET_KEY == DEFAULT_DEV_SECRET:
        raise RuntimeError(
            "Critical Security Error: JWT_SECRET_KEY must be configured with a secure, non-default secret in production environments."
        )

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days

# RFC 1123 DNS Subdomain pattern for Kubernetes resource names
K8S_NAME_REGEX = re.compile(r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$")


def validate_k8s_name(name: str | None, field_name: str = "resource_name") -> str:
    """Validates that a Kubernetes resource name conform to RFC 1123 and blocks flag/argument injection."""
    if not name or not isinstance(name, str):
        raise ValueError(f"{field_name} must be a non-empty string.")
    clean = name.strip()
    if clean.startswith("-"):
        raise ValueError(f"Security Guard: {field_name} '{clean}' cannot begin with a dash or flag argument.")
    if len(clean) > 253:
        raise ValueError(f"{field_name} cannot exceed 253 characters.")
    if not K8S_NAME_REGEX.match(clean):
        raise ValueError(
            f"Security Guard: {field_name} '{clean}' contains invalid characters. Must conform to RFC 1123 lowercase alphanumeric with '-' or '.'."
        )
    return clean



def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False


def get_password_hash(password: str) -> str:
    pwd_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(pwd_bytes, salt)
    return hashed.decode("utf-8")


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def decode_access_token(token: str) -> dict | None:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except jwt.PyJWTError:
        return None
