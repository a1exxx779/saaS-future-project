"""TOTP multi-factor authentication for local (password) accounts: enrollment, verification, recovery codes,
per-user attempt limiting, and the per-org "require MFA" setting.

SSO (OIDC) logins are not challenged here; MFA for them is the identity provider's job.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import threading
import time
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.totp import generate_totp_secret, provisioning_uri, verify_totp
from app.db.models import UserDB, load_org_setting, save_org_setting
from app.services.organizations import require_org_id

logger = logging.getLogger("zelqora.mfa")

ORG_SECURITY_SETTING_KEY = "security_policy"
RECOVERY_CODE_COUNT = 10
MFA_MAX_FAILURES = 5
MFA_FAILURE_WINDOW_SECONDS = 900
MFA_LOCKOUT_SECONDS = 900

_FAILS: dict[str, list[float]] = {}
_LOCKED_UNTIL: dict[str, float] = {}
_LOCK = threading.Lock()


# --- org policy -----------------------------------------------------------------------------------------------


def org_requires_mfa(db: Session, org_id: Optional[str]) -> bool:
    data = load_org_setting(require_org_id(org_id), ORG_SECURITY_SETTING_KEY, {}, db=db) or {}
    return bool(data.get("require_mfa"))


def set_org_requires_mfa(db: Session, org_id: str, required: bool) -> dict[str, Any]:
    current = load_org_setting(org_id, ORG_SECURITY_SETTING_KEY, {}, db=db) or {}
    current["require_mfa"] = bool(required)
    save_org_setting(org_id, ORG_SECURITY_SETTING_KEY, current, db=db)
    return {"org_id": org_id, "require_mfa": bool(required)}


# --- attempt limiting -----------------------------------------------------------------------------------------


def _redis():
    try:
        from app.api.auth import _get_redis_client

        return _get_redis_client()
    except Exception:
        return None


def ensure_not_locked(user_id: str) -> None:
    now = time.time()
    r = _redis()
    if r is not None:
        try:
            if r.exists(f"zelqora:mfa_lock:{user_id}"):
                raise _locked_error()
            return
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Redis MFA lock check failed (%s); using in-memory fallback", exc)
    with _LOCK:
        if _LOCKED_UNTIL.get(user_id, 0) > now:
            raise _locked_error()


def _locked_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many invalid verification codes. Try again in 15 minutes.",
    )


def record_failure(user_id: str) -> None:
    now = time.time()
    r = _redis()
    if r is not None:
        try:
            key = f"zelqora:mfa_fail:{user_id}"
            count = r.incr(key)
            if count == 1:
                r.expire(key, MFA_FAILURE_WINDOW_SECONDS)
            if count >= MFA_MAX_FAILURES:
                r.setex(f"zelqora:mfa_lock:{user_id}", MFA_LOCKOUT_SECONDS, "1")
                r.delete(key)
            return
        except Exception as exc:
            logger.warning("Redis MFA failure tracking failed (%s); using in-memory fallback", exc)
    with _LOCK:
        recent = [t for t in _FAILS.get(user_id, []) if now - t < MFA_FAILURE_WINDOW_SECONDS]
        recent.append(now)
        if len(recent) >= MFA_MAX_FAILURES:
            _LOCKED_UNTIL[user_id] = now + MFA_LOCKOUT_SECONDS
            recent = []
        _FAILS[user_id] = recent


def clear_failures(user_id: str) -> None:
    r = _redis()
    if r is not None:
        try:
            r.delete(f"zelqora:mfa_fail:{user_id}")
        except Exception as exc:
            logger.debug("Redis MFA failure reset failed: %s", exc)
    with _LOCK:
        _FAILS.pop(user_id, None)


# --- recovery codes -------------------------------------------------------------------------------------------


def _hash_recovery_code(code: str) -> str:
    normalized = code.strip().lower().replace("-", "").replace(" ", "")
    return hashlib.sha256(f"zelqora-recovery:{normalized}".encode("utf-8")).hexdigest()


def _new_recovery_codes() -> list[str]:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(alphabet) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes


def _load_hashes(user: UserDB) -> list[str]:
    try:
        return list(json.loads(user.mfa_recovery_hashes or "[]"))
    except (TypeError, ValueError):
        return []


def recovery_codes_remaining(user: UserDB) -> int:
    return len(_load_hashes(user))


# --- enrollment -----------------------------------------------------------------------------------------------


def begin_enrollment(db: Session, user: UserDB) -> dict[str, str]:
    """Creates a pending secret. It only takes effect once `complete_enrollment` sees a valid code from it."""
    if user.oidc_sub and not user.hashed_password:
        raise HTTPException(status_code=400, detail="SSO accounts use their identity provider's MFA.")
    secret = generate_totp_secret()
    user.mfa_pending_secret_enc = encrypt_secret(secret)
    db.commit()
    return {
        "secret": secret,
        "otpauth_uri": provisioning_uri(secret, user.email),
        "issuer": "ZELQORA",
        "account": user.email,
    }


def complete_enrollment(db: Session, user: UserDB, code: str) -> list[str]:
    """Activates MFA if `code` matches the pending secret. Returns the new recovery codes (shown once)."""
    ensure_not_locked(user.id)
    pending = decrypt_secret(user.mfa_pending_secret_enc) if user.mfa_pending_secret_enc else None
    if not pending:
        raise HTTPException(status_code=400, detail="Start MFA setup first.")
    step = verify_totp(pending, code)
    if step is None:
        record_failure(user.id)
        raise HTTPException(status_code=400, detail="Invalid verification code.")
    clear_failures(user.id)
    codes = _new_recovery_codes()
    user.mfa_secret_enc = encrypt_secret(pending)
    user.mfa_pending_secret_enc = None
    user.mfa_enabled = True
    user.mfa_last_step = step
    user.mfa_recovery_hashes = json.dumps([_hash_recovery_code(c) for c in codes])
    db.commit()
    return codes


def regenerate_recovery_codes(db: Session, user: UserDB, code: str) -> list[str]:
    verify_second_factor(db, user, code, allow_recovery=False)
    codes = _new_recovery_codes()
    user.mfa_recovery_hashes = json.dumps([_hash_recovery_code(c) for c in codes])
    db.commit()
    return codes


def disable_mfa(db: Session, user: UserDB) -> None:
    user.mfa_enabled = False
    user.mfa_secret_enc = None
    user.mfa_pending_secret_enc = None
    user.mfa_recovery_hashes = None
    user.mfa_last_step = None
    db.commit()


# --- verification ---------------------------------------------------------------------------------------------


def verify_second_factor(db: Session, user: UserDB, code: str, *, allow_recovery: bool = True) -> str:
    """Checks a TOTP code (refusing reuse) or, if allowed, a one-time recovery code.

    Returns "totp" or "recovery". Raises 400 on a wrong code and 429 when the user is locked out.
    """
    ensure_not_locked(user.id)
    if not user.mfa_enabled or not user.mfa_secret_enc:
        raise HTTPException(status_code=400, detail="MFA is not enabled for this account.")
    secret = decrypt_secret(user.mfa_secret_enc)
    candidate = (code or "").strip()

    if secret and candidate.replace(" ", "").isdigit():
        step = verify_totp(secret, candidate, last_used_step=user.mfa_last_step)
        if step is not None:
            # Compare-and-set so two concurrent requests cannot both spend the same code.
            claimed = (
                db.query(UserDB)
                .filter(UserDB.id == user.id, or_(UserDB.mfa_last_step.is_(None), UserDB.mfa_last_step < step))
                .update({UserDB.mfa_last_step: step}, synchronize_session=False)
            )
            db.commit()
            db.refresh(user)
            if claimed == 1:
                clear_failures(user.id)
                return "totp"
    elif allow_recovery and candidate:
        hashes = _load_hashes(user)
        h = _hash_recovery_code(candidate)
        if h in hashes:
            hashes.remove(h)
            user.mfa_recovery_hashes = json.dumps(hashes)
            db.commit()
            clear_failures(user.id)
            return "recovery"

    record_failure(user.id)
    raise HTTPException(status_code=400, detail="Invalid verification code.")


def mfa_status(db: Session, user: UserDB) -> dict[str, Any]:
    return {
        "enabled": bool(user.mfa_enabled),
        "pending_setup": bool(user.mfa_pending_secret_enc) and not bool(user.mfa_enabled),
        "recovery_codes_remaining": recovery_codes_remaining(user) if user.mfa_enabled else 0,
        "org_requires_mfa": org_requires_mfa(db, user.org_id),
        "sso_account": bool(user.oidc_sub),
    }
