"""Keys for an organization's own scripts and dashboards (Growth item 4, part A).

An admin makes a key with a name, an end date and, if wanted, only some clusters. It is shown once and stored as a hash. A key
reads the public API (app.api.public_routes) and nothing else: no other address accepts one, and none of those changes anything.

For the code that answers, a key is a viewer limited to the key's clusters (`reader`), so the rules that hold for people
(app.core.cluster_access) hold for keys.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from typing import Any, Iterable, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.cluster_access import stored_limit
from app.core.replay_guard import claim_once
from app.core.time_utils import format_utc_iso, utc_now
from app.db.models import ApiKeyDB, UserDB
from app.services.audit import record_audit_event
from app.services.org_admin_service import active_admin_emails, chosen_clusters, known_clusters, limit_text, limit_view

KEY_PREFIX = "zq_api_"
MAX_KEYS_PER_ORG = 50
MAX_NAME = 80
MAX_DAYS = 365
LAST_USED_RESOLUTION = timedelta(minutes=5)
# The audit log says once a day from which address a key was used: an entry for each request would bury everything else.
# Whoever has a key could come from any number of addresses, so only the first ones of a day are written down.
AUDIT_EVERY_SECONDS = 24 * 3600
MAX_AUDITED_ADDRESSES = 20

NO_KEY = "Send a valid API key: Authorization: Bearer zq_api_..."


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()


def reader(key: ApiKeyDB) -> UserDB:
    """Who asks, for the code that answers. Never stored: it isn't added to a session."""
    return UserDB(
        id=f"api_key:{key.id}", email=f"api_key:{key.id}", org_id=key.org_id, role="viewer", is_active=True, cluster_ids_json=key.cluster_ids_json,
    )


def key_view(key: ApiKeyDB, known: set[str], admins: set[str]) -> dict[str, Any]:
    access = limit_view(reader(key), known)
    return {
        "id": key.id,
        "name": key.name,
        "hint": key.key_hint,
        "all_clusters": access["all_clusters"],
        "cluster_ids": access["cluster_ids"],
        "created_by": key.created_by,
        # Somebody who left may have kept the key. It isn't withdrawn with them: what uses it would stop without a warning.
        "creator_is_admin": (key.created_by or "").lower() in admins,
        "created_at": format_utc_iso(key.created_at),
        "expires_at": format_utc_iso(key.expires_at),
        "last_used_at": format_utc_iso(key.last_used_at),
    }


def keys_view(db: Session, org_id: str) -> dict[str, Any]:
    rows = db.query(ApiKeyDB).filter(ApiKeyDB.org_id == org_id).order_by(ApiKeyDB.created_at.desc(), ApiKeyDB.id).all()
    known, admins = known_clusters(db, org_id), active_admin_emails(db, org_id)
    return {"max_keys": MAX_KEYS_PER_ORG, "max_days": MAX_DAYS, "api_keys": [key_view(k, known, admins) for k in rows]}


def create_key(
    db: Session, *, actor: UserDB, name: str, expires_days: int, all_clusters: bool, cluster_ids: Iterable[str], client_ip: Optional[str]
) -> dict[str, Any]:
    name = " ".join(name.split())
    if not name or len(name) > MAX_NAME or not name.isprintable():
        raise HTTPException(status_code=400, detail=f"Give the key a name of at most {MAX_NAME} characters.")
    if not 1 <= expires_days <= MAX_DAYS:
        raise HTTPException(status_code=400, detail=f"A key can be valid for 1 to {MAX_DAYS} days.")
    org_id, clusters = actor.org_id, chosen_clusters(db, actor.org_id, "viewer", all_clusters, cluster_ids)
    if db.query(ApiKeyDB).filter(ApiKeyDB.org_id == org_id).count() >= MAX_KEYS_PER_ORG:
        raise HTTPException(status_code=400, detail=f"An organization can have at most {MAX_KEYS_PER_ORG} API keys. Withdraw one first.")
    raw = f"{KEY_PREFIX}{secrets.token_urlsafe(32)}"
    now = utc_now()
    key = ApiKeyDB(
        org_id=org_id, name=name, key_hash=_hash(raw), key_hint=raw[-4:], cluster_ids_json=clusters, created_by=actor.email,
        created_at=now, expires_at=now + timedelta(days=expires_days),
    )
    db.add(key)
    db.commit()
    db.refresh(key)
    answer = {**key_view(key, known_clusters(db, org_id), {actor.email.lower()}), "key": raw}  # shown once
    _audit_admin(
        db, "API_KEY_CREATE", actor, name, client_ip,
        f"key_id={key.id}, ends={format_utc_iso(key.expires_at)}, clusters={limit_text(stored_limit(clusters))}",
    )
    return answer


def withdraw_key(db: Session, *, actor: UserDB, key_id: str, client_ip: Optional[str]) -> dict[str, Any]:
    key = db.query(ApiKeyDB).filter(ApiKeyDB.id == key_id, ApiKeyDB.org_id == actor.org_id).first()
    if key is None:
        raise HTTPException(status_code=404, detail="API key not found.")
    name = key.name
    db.delete(key)
    db.commit()
    _audit_admin(db, "API_KEY_REVOKE", actor, name, client_ip, f"key_id={key_id}")
    return {"status": "WITHDRAWN", "id": key_id}


def _audit_admin(db: Session, action: str, actor: UserDB, name: str, client_ip: Optional[str], details: str) -> None:
    record_audit_event(
        db, action=action, org_id=actor.org_id, actor_id=actor.id, actor_email=actor.email, target=name, result="SUCCESS",
        ip_address=client_ip, details=details[:500],
    )


def authenticate(db: Session, raw: Optional[str], client_ip: Optional[str]) -> ApiKeyDB:
    """The key that was sent, or a 401. One that ended says so: whoever holds it has to ask for a new one."""
    refused = {"status_code": 401, "headers": {"WWW-Authenticate": "Bearer"}}
    key = db.query(ApiKeyDB).filter(ApiKeyDB.key_hash == _hash(raw)).first() if raw and raw.startswith(KEY_PREFIX) else None
    if key is None:
        raise HTTPException(detail=NO_KEY, **refused)
    db.expunge(key)  # a copy of what was read, whatever happens to the row while this request runs
    now, ended = utc_now(), format_utc_iso(key.expires_at)
    if key.expires_at <= now:
        _audit_use(db, key, client_ip, f"The key ended on {ended}.")
        raise HTTPException(detail=f"This API key ended on {ended}. An admin of your organization can make a new one.", **refused)
    if key.last_used_at is None or now - key.last_used_at > LAST_USED_RESOLUTION:
        # An UPDATE by id: a key withdrawn in the meantime stays withdrawn, with no error.
        db.query(ApiKeyDB).filter(ApiKeyDB.id == key.id).update({"last_used_at": now}, synchronize_session=False)
        db.commit()
    _audit_use(db, key, client_ip)
    return key


def _audit_use(db: Session, key: ApiKeyDB, client_ip: Optional[str], refused: str = "") -> None:
    what = f"{key.id}:{'ended' if refused else 'used'}"
    if not claim_once("api-key-address", f"{what}:{client_ip}", AUDIT_EVERY_SECONDS):
        return
    if not any(claim_once("api-key-entry", f"{what}:{n}", AUDIT_EVERY_SECONDS) for n in range(MAX_AUDITED_ADDRESSES)):
        return
    record_audit_event(
        db, action="API_KEY_USE", org_id=key.org_id, actor_id=f"api_key:{key.id}", target=key.name, result="FAILURE" if refused else "SUCCESS",
        ip_address=client_ip, details=refused or "First use from this address in 24 hours.",
    )
