"""Distributed leader lock with Redis SET NX EX and DB lease fallback."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from typing import Any, Callable

from sqlalchemy.exc import IntegrityError

from app.db.database import SessionLocal
from app.db.models import SystemSettingDB

logger = logging.getLogger(__name__)

_LUA_RENEW = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("expire", KEYS[1], tonumber(ARGV[2]))
else
    return 0
end
"""

_LUA_RELEASE = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


class DistributedLeaderLock:
    """Leader election lock across replicas.

    Uses Redis ``SET NX EX`` + Lua compare-and-renew/release when ``REDIS_URL``
    or an explicit ``redis_client`` is configured. Falls back to a DB-backed
    lease row in ``SystemSettingDB`` when Redis is unavailable or unconfigured.
    """

    def __init__(
        self,
        lock_name: str,
        ttl_seconds: int = 55,
        owner_id: str | None = None,
        redis_client: Any = None,
        session_factory: Callable[[], Any] | None = None,
        allow_db_fallback: bool = False,
    ) -> None:
        self.lock_name = lock_name
        self.ttl_seconds = max(1, int(ttl_seconds))
        self.owner_id = owner_id or f"{os.getpid()}-{uuid.uuid4().hex[:12]}"
        self._redis_client = redis_client
        self._redis_init_attempted = redis_client is not None
        self._explicit_redis = redis_client is not None
        self._allow_db_fallback = bool(allow_db_fallback)
        self._session_factory = session_factory or SessionLocal
        self._local_mutex = threading.Lock()
        self._redis_key = f"zelqora:leader_lock:{lock_name}"
        self._db_key = f"leader_lock:{lock_name}"

    def _is_redis_configured(self) -> bool:
        return self._explicit_redis or bool(os.getenv("REDIS_URL", "").strip())

    def _get_redis(self) -> Any | None:
        if self._redis_client is not None:
            return self._redis_client
        if self._explicit_redis:
            return None
        redis_url = os.getenv("REDIS_URL", "").strip()
        if not redis_url:
            return None
        try:
            import redis

            self._redis_client = redis.Redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
            )
            return self._redis_client
        except Exception as exc:
            logger.warning("Failed to initialize Redis client for leader lock %s: %s", self.lock_name, exc)
            self._redis_client = None
            return None

    def _reset_transient_redis_client(self) -> None:
        if not self._explicit_redis:
            self._redis_client = None

    def try_acquire(self) -> bool:
        """Attempt to acquire or refresh the leader lease. Fails closed when Redis is configured but unreachable."""
        redis_configured = self._is_redis_configured()
        client = self._get_redis()
        if client is not None:
            try:
                acquired = client.set(self._redis_key, self.owner_id, nx=True, ex=self.ttl_seconds)
                if acquired:
                    return True
                # If we already hold the key, renew it so the same owner stays leader.
                return bool(client.eval(_LUA_RENEW, 1, self._redis_key, self.owner_id, str(self.ttl_seconds)))
            except Exception as exc:
                self._reset_transient_redis_client()
                if not self._allow_db_fallback:
                    logger.warning(
                        "Redis leader lock acquire failed for %s (%s); failing closed to prevent split-brain",
                        self.lock_name,
                        exc,
                    )
                    return False
                logger.warning("Redis leader lock acquire failed for %s (%s); falling back to DB lease", self.lock_name, exc)
        elif redis_configured and not self._allow_db_fallback:
            logger.warning(
                "Redis leader lock %s unavailable while REDIS_URL is configured; failing closed",
                self.lock_name,
            )
            return False

        return self._try_acquire_db()

    def renew(self) -> bool:
        """Renew an already-held leader lease. Fails closed when Redis is configured but unreachable."""
        redis_configured = self._is_redis_configured()
        client = self._get_redis()
        if client is not None:
            try:
                return bool(client.eval(_LUA_RENEW, 1, self._redis_key, self.owner_id, str(self.ttl_seconds)))
            except Exception as exc:
                self._reset_transient_redis_client()
                if not self._allow_db_fallback:
                    logger.warning(
                        "Redis leader lock renew failed for %s (%s); failing closed to prevent split-brain",
                        self.lock_name,
                        exc,
                    )
                    return False
                logger.warning("Redis leader lock renew failed for %s (%s); falling back to DB lease", self.lock_name, exc)
        elif redis_configured and not self._allow_db_fallback:
            return False

        return self._renew_db()

    def release(self) -> None:
        """Release the leader lease if owned by this instance."""
        redis_configured = self._is_redis_configured()
        client = self._get_redis()
        if client is not None:
            try:
                client.eval(_LUA_RELEASE, 1, self._redis_key, self.owner_id)
                return
            except Exception as exc:
                if not self._allow_db_fallback:
                    logger.warning("Redis leader lock release failed for %s (%s)", self.lock_name, exc)
                    return
                logger.warning("Redis leader lock release failed for %s (%s); falling back to DB lease", self.lock_name, exc)
        elif redis_configured and not self._allow_db_fallback:
            return

        self._release_db()

    @staticmethod
    def _parse_payload(raw_value: Any) -> dict[str, Any]:
        if isinstance(raw_value, dict):
            return raw_value
        if isinstance(raw_value, str) and raw_value:
            try:
                parsed = json.loads(raw_value)
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}
        return {}

    def _try_acquire_db(self) -> bool:
        now = time.time()
        expires_at = now + self.ttl_seconds
        encoded = json.dumps({"owner_id": self.owner_id, "expires_at": expires_at})
        with self._local_mutex:
            db = self._session_factory()
            try:
                row = db.query(SystemSettingDB).filter(SystemSettingDB.key == self._db_key).first()
                if row is None:
                    db.add(SystemSettingDB(key=self._db_key, value_json=encoded))
                    db.commit()
                    return True

                raw_existing = row.value_json
                payload = self._parse_payload(raw_existing)
                current_owner = payload.get("owner_id")
                current_exp = float(payload.get("expires_at") or 0.0)
                if current_owner == self.owner_id or current_exp <= now:
                    updated = (
                        db.query(SystemSettingDB)
                        .filter(
                            SystemSettingDB.key == self._db_key,
                            SystemSettingDB.value_json == raw_existing,
                        )
                        .update({"value_json": encoded}, synchronize_session=False)
                    )
                    db.commit()
                    return updated == 1
                return False
            except IntegrityError:
                db.rollback()
                return False
            except Exception as exc:
                db.rollback()
                logger.warning("DB leader lock acquire failed for %s: %s", self.lock_name, exc)
                return False
            finally:
                db.close()

    def _renew_db(self) -> bool:
        now = time.time()
        expires_at = now + self.ttl_seconds
        encoded = json.dumps({"owner_id": self.owner_id, "expires_at": expires_at})
        with self._local_mutex:
            db = self._session_factory()
            try:
                row = db.query(SystemSettingDB).filter(SystemSettingDB.key == self._db_key).first()
                if row is None:
                    return False
                payload = self._parse_payload(row.value_json)
                if payload.get("owner_id") != self.owner_id:
                    return False
                row.value_json = encoded
                db.commit()
                return True
            except Exception as exc:
                db.rollback()
                logger.warning("DB leader lock renew failed for %s: %s", self.lock_name, exc)
                return False
            finally:
                db.close()

    def _release_db(self) -> None:
        with self._local_mutex:
            db = self._session_factory()
            try:
                row = db.query(SystemSettingDB).filter(SystemSettingDB.key == self._db_key).first()
                if row is None:
                    return
                payload = self._parse_payload(row.value_json)
                if payload.get("owner_id") == self.owner_id:
                    db.delete(row)
                    db.commit()
            except Exception as exc:
                db.rollback()
                logger.warning("DB leader lock release failed for %s: %s", self.lock_name, exc)
            finally:
                db.close()
