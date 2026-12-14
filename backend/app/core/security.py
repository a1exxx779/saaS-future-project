import logging
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from sqlalchemy.exc import IntegrityError

from app.core.secret_policy import DEV_ENV_NAMES, MIN_SECRET_LENGTH, weak_secret_reason

logger = logging.getLogger("security")

DEFAULT_DEV_SECRET = "k8s_pulse_super_secret_jwt_key_2026"
SECRET_KEY = os.getenv("JWT_SECRET_KEY", DEFAULT_DEV_SECRET)
_DEV_ENV_NAMES = DEV_ENV_NAMES
ENV_NAME = os.getenv("ENVIRONMENT", os.getenv("ENV", "development")).strip().lower()


def validate_jwt_secret_config(env_name: str, raw_secret: str | None) -> None:
    """Refuses to start outside development with a missing, default, placeholder or short JWT secret."""
    if env_name in DEV_ENV_NAMES:
        return
    reason = weak_secret_reason(raw_secret, known_defaults=(DEFAULT_DEV_SECRET,))
    if reason:
        raise RuntimeError(
            f"Critical Security Error: JWT_SECRET_KEY {reason}. Set a random secret of at least "
            f"{MIN_SECRET_LENGTH} characters in non-development environments (ENVIRONMENT={env_name})."
        )


validate_jwt_secret_config(ENV_NAME, os.getenv("JWT_SECRET_KEY"))

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))  # 1 hour
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))
STREAM_TOKEN_EXPIRE_SECONDS = min(int(os.getenv("STREAM_TOKEN_EXPIRE_SECONDS", "300")), 300)  # <= 5 min

_REVOKED_JTIS: dict[str, float] = {}
_JTI_LOCK = threading.RLock()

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
    to_encode.setdefault("jti", uuid.uuid4().hex)
    to_encode.setdefault("token_type", "access")
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_refresh_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS))
    to_encode["jti"] = uuid.uuid4().hex
    to_encode["token_type"] = "refresh"
    to_encode["exp"] = expire
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_stream_token(data: dict, expires_seconds: int = STREAM_TOKEN_EXPIRE_SECONDS) -> str:
    ttl = min(max(int(expires_seconds), 10), 300)
    to_encode = data.copy()
    to_encode["jti"] = uuid.uuid4().hex
    to_encode["token_type"] = "stream"
    to_encode["exp"] = datetime.now(timezone.utc) + timedelta(seconds=ttl)
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


_REVOCATION_REDIS_URL: str | None = None
_REVOCATION_REDIS_CLIENT = None


def _get_revocation_redis():
    global _REVOCATION_REDIS_URL, _REVOCATION_REDIS_CLIENT
    redis_url = os.getenv("REDIS_URL", "").strip()
    if not redis_url:
        _REVOCATION_REDIS_URL = None
        _REVOCATION_REDIS_CLIENT = None
        return None
    from app.core.redis_breaker import redis_usable

    if not redis_usable():
        return None  # Redis just failed: the database (and this process's memory) answer meanwhile
    if _REVOCATION_REDIS_CLIENT is not None and _REVOCATION_REDIS_URL == redis_url:
        return _REVOCATION_REDIS_CLIENT
    try:
        import redis

        _REVOCATION_REDIS_URL = redis_url
        _REVOCATION_REDIS_CLIENT = redis.Redis.from_url(redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
        return _REVOCATION_REDIS_CLIENT
    except Exception:
        _REVOCATION_REDIS_CLIENT = None
        return None


def _revocation_redis_failed(exc: Exception) -> None:
    from app.core.redis_breaker import redis_failed

    redis_failed("token revocation", exc)


def revoke_token(jti: str | None, exp_ts: float | int | None = None, db=None) -> None:
    """Revokes a token JTI across memory, Redis (if configured), and DB (if session provided)."""
    if not jti:
        return
    now_ts = time.time()
    ttl = max(int((float(exp_ts) - now_ts)) if exp_ts else 60 * 60 * 24 * 7, 60)
    _REVOKED_JTIS[jti] = now_ts + ttl
    if len(_REVOKED_JTIS) > 5000:
        expired = [k for k, v in _REVOKED_JTIS.items() if v <= now_ts]
        for k in expired:
            _REVOKED_JTIS.pop(k, None)

    r = _get_revocation_redis()
    if r is not None:
        try:
            r.setex(f"zelqora:revoked_jti:{jti}", ttl, "1")
        except Exception as exc:
            logger.warning("Failed to persist revoked JTI in Redis: %s", exc)
            _revocation_redis_failed(exc)

    if db is not None:
        try:
            from app.db.models import RevokedTokenDB

            now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
            db.query(RevokedTokenDB).filter(RevokedTokenDB.expires_at <= now_dt).delete(synchronize_session=False)
            if not db.query(RevokedTokenDB).filter(RevokedTokenDB.jti == jti).first():
                exp_dt = datetime.fromtimestamp(now_ts + ttl, tz=timezone.utc)
                db.add(RevokedTokenDB(jti=jti, expires_at=exp_dt))
            db.commit()
        except Exception as exc:
            logger.warning("Failed to persist revoked JTI in DB: %s", exc)
            try:
                db.rollback()
            except Exception as rb_exc:
                logger.debug("DB rollback failed after JTI persist error: %s", rb_exc)


def is_token_revoked(jti: str | None, db=None) -> bool:
    """Checks whether a token JTI has been revoked."""
    if not jti:
        return False
    now_ts = time.time()
    mem_exp = _REVOKED_JTIS.get(jti)
    if mem_exp is not None:
        if mem_exp > now_ts:
            return True
        _REVOKED_JTIS.pop(jti, None)

    r = _get_revocation_redis()
    if r is not None:
        try:
            if r.get(f"zelqora:revoked_jti:{jti}"):
                return True
        except Exception as exc:
            logger.warning("Redis revocation lookup failed: %s", exc)
            _revocation_redis_failed(exc)

    if db is not None:
        try:
            from app.db.models import RevokedTokenDB

            if db.query(RevokedTokenDB).filter(RevokedTokenDB.jti == jti).first() is not None:
                return True
        except Exception as exc:
            logger.warning("DB revocation lookup failed: %s", exc)
    return False


def consume_token_jti_once(jti: str | None, exp_ts: float | int | None = None, db=None) -> bool:
    """Atomically consumes a single-use or refresh token JTI, returning False if already consumed/revoked."""
    if not jti:
        return False
    now_ts = time.time()
    ttl = max(int((float(exp_ts) - now_ts)) if exp_ts else 60 * 60 * 24 * 7, 60)

    with _JTI_LOCK:
        mem_exp = _REVOKED_JTIS.get(jti)
        if mem_exp is not None and mem_exp > now_ts:
            return False

        redis_claimed = False
        r = _get_revocation_redis()
        if r is not None:
            try:
                was_set = r.set(f"zelqora:revoked_jti:{jti}", "1", nx=True, ex=ttl)
                if not was_set:
                    _REVOKED_JTIS[jti] = now_ts + ttl
                    return False
                redis_claimed = True
            except Exception as exc:
                logger.warning("Redis atomic JTI consume failed: %s", exc)

        if db is not None:
            try:
                from app.db.models import RevokedTokenDB

                now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
                db.query(RevokedTokenDB).filter(RevokedTokenDB.expires_at <= now_dt).delete(
                    synchronize_session=False
                )
                if db.query(RevokedTokenDB).filter(RevokedTokenDB.jti == jti).first() is not None:
                    _REVOKED_JTIS[jti] = now_ts + ttl
                    return False
                exp_dt = datetime.fromtimestamp(now_ts + ttl, tz=timezone.utc)
                db.add(RevokedTokenDB(jti=jti, expires_at=exp_dt))
                db.commit()
            except IntegrityError:
                db.rollback()
                _REVOKED_JTIS[jti] = now_ts + ttl
                return False
            except Exception as exc:
                logger.warning("Failed to persist consumed JTI in DB: %s", exc)
                try:
                    db.rollback()
                except Exception as rb_exc:
                    logger.debug("DB rollback failed after JTI consume error: %s", rb_exc)
                if not redis_claimed:
                    return False

        _REVOKED_JTIS[jti] = now_ts + ttl
        if len(_REVOKED_JTIS) > 5000:
            expired = [k for k, v in _REVOKED_JTIS.items() if v <= now_ts]
            for k in expired:
                _REVOKED_JTIS.pop(k, None)
        return True


def decode_access_token(token: str) -> dict | None:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except jwt.PyJWTError:
        return None
