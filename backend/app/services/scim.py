"""SCIM 2.0 user provisioning (RFC 7643, RFC 7644; roadmap item 22, part D).

An organization's identity provider (Okta, Microsoft Entra ID, ...) creates, updates and deactivates its users here,
with a bearer token an admin of the organization made. A token reaches only its own organization's users.

- `userName` is the account's email address, the one users sign in with. `emails` repeats it.
- The rules of Settings, People hold here too: plan limits, the email domains single sign-on allows, no account
  taken from another organization, and always one active admin.
- A new user gets the default role of the organization's single sign-on settings. Groups can give another one
  (app.services.scim_groups, app.services.group_roles).
- Attributes with no counterpart here (title, phone numbers, passwords, ...) are ignored, as RFC 7644 allows.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from contextlib import contextmanager
from datetime import timedelta
from typing import Any, Iterator, Optional

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import get_password_hash
from app.core.time_utils import format_utc_iso, utc_now
from app.db.models import ScimGroupDB, ScimGroupMemberDB, ScimTokenDB, UserDB
from app.services.audit import record_audit_event
from app.services.oidc_service import get_org_oidc_config_raw
from app.services.org_admin_service import (
    VALID_ROLES,
    delete_member,
    follow_changed_email,
    refuse_losing_last_admin,
    revoke_open_invites_of,
)
from app.services.plans import require_room_for_account, require_room_for_user
from app.services.saml_service import get_org_saml_config_raw, saml_ready, sp_base_url
from app.services.server_operator import is_operator_address

USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"
LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"
SCIM_PATH = "/api/v1/scim/v2"

TOKEN_PREFIX = "zq_scim_"
MAX_TOKENS_PER_ORG = 2  # a second one while the identity provider is moved over to it
LAST_USED_RESOLUTION = timedelta(minutes=1)

MAX_PAGE = 200
DEFAULT_PAGE = 100
MAX_OPERATIONS = 100
MAX_TEXT = 256
MAX_EMAIL = 254

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_FILTER_RE = re.compile(r'^\s*(\S+|emails\[\s*type\s+eq\s+"work"\s*\]\.value)\s+eq\s+("(?:[^"\\]|\\.)*")\s*$', re.IGNORECASE)
_NAME_PARTS = {"formatted", "givenname", "familyname"}
_SCALARS = {"username", "externalid", "active", "displayname"}


class ScimError(Exception):
    """A refusal, answered in SCIM's own error format."""

    def __init__(self, status: int, detail: str, scim_type: Optional[str] = None):
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.scim_type = scim_type


def error_body(status: int, detail: str, scim_type: Optional[str] = None) -> dict[str, Any]:
    body: dict[str, Any] = {"schemas": [ERROR_SCHEMA], "status": str(status), "detail": detail}
    if scim_type:
        body["scimType"] = scim_type
    return body


# ---------------------------------------------------------------------------
# Tokens (managed by the organization's admins)


def base_url() -> Optional[str]:
    """The SCIM address to give the identity provider, or None when the operator hasn't set a public address."""
    try:
        return f"{sp_base_url()}{SCIM_PATH}"
    except HTTPException:
        return None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


def _token_view(row: ScimTokenDB, active_admins: set[str]) -> dict[str, Any]:
    return {
        "id": row.id,
        "hint": row.token_hint,
        "created_by": row.created_by,
        # Someone who left may have kept the token. It isn't revoked with them: that would stop all provisioning.
        "creator_is_admin": (row.created_by or "").lower() in active_admins,
        "created_at": format_utc_iso(row.created_at),
        "last_used_at": format_utc_iso(row.last_used_at) if row.last_used_at else None,
    }


def settings_view(db: Session, org_id: str) -> dict[str, Any]:
    rows = db.query(ScimTokenDB).filter(ScimTokenDB.org_id == org_id).order_by(ScimTokenDB.created_at.asc()).all()
    address = base_url()
    configs = active_sso(db, org_id)
    admins = db.query(UserDB.email).filter(
        UserDB.org_id == org_id, UserDB.role == "admin", or_(UserDB.is_active.is_(None), UserDB.is_active.is_(True))
    )
    active_admins = {email.lower() for (email,) in admins}
    return {
        "base_url": address,
        "problem": None if address else "The operator must set SAML_SP_BASE_URL to this service's public https address first.",
        "sso_enabled": bool(configs),
        "jit_enabled": any(c.get("auto_provision", True) for c in configs),
        "default_role": _default_role(configs),
        "max_tokens": MAX_TOKENS_PER_ORG,
        "tokens": [_token_view(r, active_admins) for r in rows],
    }


def create_token(db: Session, *, actor: UserDB, client_ip: Optional[str]) -> dict[str, Any]:
    if db.query(ScimTokenDB).filter(ScimTokenDB.org_id == actor.org_id).count() >= MAX_TOKENS_PER_ORG:
        raise HTTPException(status_code=400, detail=f"An organization can have at most {MAX_TOKENS_PER_ORG} SCIM tokens. Revoke one first.")
    raw = f"{TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
    row = ScimTokenDB(org_id=actor.org_id, token_hash=_hash(raw), token_hint=raw[-4:], created_by=actor.email)
    db.add(row)
    db.commit()
    db.refresh(row)
    _audit_token(db, "ORG_SCIM_TOKEN_CREATE", row.id, actor, client_ip)
    return {**_token_view(row, {actor.email.lower()}), "token": raw}  # shown once


def revoke_token(db: Session, *, actor: UserDB, token_id: str, client_ip: Optional[str]) -> dict[str, Any]:
    row = db.query(ScimTokenDB).filter(ScimTokenDB.id == token_id, ScimTokenDB.org_id == actor.org_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="SCIM token not found.")
    db.delete(row)
    db.commit()
    _audit_token(db, "ORG_SCIM_TOKEN_REVOKE", token_id, actor, client_ip)
    return {"status": "REVOKED", "id": token_id}


def _audit_token(db: Session, action: str, token_id: str, actor: UserDB, client_ip: Optional[str]) -> None:
    record_audit_event(
        db,
        action=action,
        org_id=actor.org_id,
        actor_id=actor.id,
        actor_email=actor.email,
        target=f"scim_token:{token_id}",
        result="SUCCESS",
        ip_address=client_ip,
    )


def authenticate(db: Session, raw: Optional[str]) -> Optional[ScimTokenDB]:
    if not raw or not raw.startswith(TOKEN_PREFIX):
        return None
    row = db.query(ScimTokenDB).filter(ScimTokenDB.token_hash == _hash(raw)).first()
    if row is None:
        return None
    now = utc_now()
    if row.last_used_at is None or now - row.last_used_at > LAST_USED_RESOLUTION:
        # An UPDATE by id: a token revoked in the meantime stays revoked, with no error.
        db.query(ScimTokenDB).filter(ScimTokenDB.id == row.id).update({"last_used_at": now}, synchronize_session=False)
        db.commit()
        row = db.query(ScimTokenDB).filter(ScimTokenDB.token_hash == _hash(raw)).first()
    return row


# ---------------------------------------------------------------------------
# Reading requests


def text_value(value: Any, name: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        raise ScimError(400, f"{name} must be a text.", "invalidValue")
    clean = value.strip()
    if len(clean) > limit:
        raise ScimError(400, f"{name} is longer than {limit} characters.", "invalidValue")
    if any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in clean):
        raise ScimError(400, f"{name} has characters that aren't allowed.", "invalidValue")
    return clean


def _boolean(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    # Entra ID sends "True" and "False" as texts unless its tenant URL carries the aadOptscim062020 flag.
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    raise ScimError(400, f"{name} must be true or false.", "invalidValue")


def attribute_name(name: Any, schema: str = USER_SCHEMA) -> str:
    clean = str(name).strip().lower()
    prefix = schema.lower() + ":"
    return clean[len(prefix):] if clean.startswith(prefix) else clean


def _stage(staged: dict[str, Any], name: Any, value: Any) -> None:
    """Notes one attribute if it has a counterpart here. Names are case-insensitive; `name` is taken apart."""
    key = attribute_name(name)
    if key == "name" and isinstance(value, dict):
        for part, part_value in value.items():
            _stage(staged, f"name.{part}", part_value)
    elif key in _SCALARS or (key.startswith("name.") and key[5:] in _NAME_PARTS):
        staged[key] = value


def staged_from_resource(body: dict[str, Any]) -> dict[str, Any]:
    staged: dict[str, Any] = {}
    for name, value in body.items():
        _stage(staged, name, value)
    # An attribute sent as null is one left out (RFC 7643, section 2.5).
    return {k: v for k, v in staged.items() if v is not None}


def patch_operations(body: dict[str, Any]) -> Iterator[tuple[str, Optional[str], Any]]:
    """The op ("add", "replace" or "remove"), path and value of each operation of a PATCH."""
    operations = next((v for k, v in body.items() if str(k).lower() == "operations"), None)
    if not isinstance(operations, list) or not operations:
        raise ScimError(400, "A PATCH needs a list of Operations.", "invalidSyntax")
    if len(operations) > MAX_OPERATIONS:
        raise ScimError(400, f"At most {MAX_OPERATIONS} operations fit in one request.", "tooMany")
    for operation in operations:
        fields = {str(k).lower(): v for k, v in operation.items()} if isinstance(operation, dict) else {}
        kind = str(fields.get("op", "")).lower()
        path, value = fields.get("path"), fields.get("value")
        if kind not in ("add", "replace", "remove"):
            raise ScimError(400, "An operation's op must be add, replace or remove.", "invalidSyntax")
        if path is not None and not isinstance(path, str):
            raise ScimError(400, "An operation's path must be a text.", "invalidPath")
        if kind == "remove" and not path:
            raise ScimError(400, "A remove operation needs a path.", "noTarget")
        yield kind, path, value


def staged_from_patch(body: dict[str, Any]) -> dict[str, Any]:
    staged: dict[str, Any] = {}
    for kind, path, value in patch_operations(body):
        if kind == "remove":
            key = attribute_name(path)
            if key in ("username", "active"):
                raise ScimError(400, f"{path} can't be removed.", "mutability")
            if key in ("externalid", "displayname"):
                staged[key] = None
        elif path:
            _stage(staged, path, value)
        elif isinstance(value, dict):
            for name, item in value.items():
                _stage(staged, name, item)
        else:
            raise ScimError(400, "An operation without a path needs an object of attributes as its value.", "invalidValue")
    return staged


def _email(value: Any) -> str:
    email = text_value(value, "userName", MAX_EMAIL).lower()
    if not _EMAIL_RE.match(email):
        raise ScimError(400, "userName must be the email address the user signs in with.", "invalidValue")
    return email


def _full_name(staged: dict[str, Any], *, creating: bool) -> Optional[str]:
    """The one name kept here: displayName, else name.formatted, else the given and family names. None: not given.
    A change to only one of the two last ones can't be applied, since they aren't stored apart."""
    def part(key: str) -> str:
        return text_value(staged[key], key) if staged.get(key) is not None else ""

    whole = part("displayname") or part("name.formatted")
    given, family = part("name.givenname"), part("name.familyname")
    if not whole and (given and family or creating):
        whole = f"{given} {family}".strip()
    return whole[:MAX_TEXT] or None


# ---------------------------------------------------------------------------
# Users


def user_resource(db: Session, user: UserDB) -> dict[str, Any]:
    return user_resources(db, [user])[0]


def user_resources(db: Session, users: list[UserDB]) -> list[dict[str, Any]]:
    """With the groups each user is in, which only a change to the group can change (RFC 7643, section 4.1.2)."""
    root = base_url() or SCIM_PATH
    groups: dict[str, list[dict[str, Any]]] = {}
    rows = (
        db.query(ScimGroupMemberDB.user_id, ScimGroupDB.id, ScimGroupDB.name)
        .join(ScimGroupDB, ScimGroupDB.id == ScimGroupMemberDB.group_id)
        .filter(ScimGroupMemberDB.user_id.in_([u.id for u in users]))
        .order_by(ScimGroupDB.name_key.asc())
    )
    for user_id, group_id, name in rows:
        groups.setdefault(user_id, []).append({"value": group_id, "display": name, "$ref": f"{root}/Groups/{group_id}"})
    return [_user_resource(user, groups.get(user.id, [])) for user in users]


def _user_resource(user: UserDB, groups: list[dict[str, Any]]) -> dict[str, Any]:
    name = user.full_name or ""
    resource: dict[str, Any] = {
        "schemas": [USER_SCHEMA],
        "id": user.id,
        "userName": user.email,
        "active": user.is_active is not False,
        "emails": [{"value": user.email, "type": "work", "primary": True}],
        "groups": groups,
        "meta": {"resourceType": "User", "location": f"{base_url() or SCIM_PATH}/Users/{user.id}"},
    }
    if name:
        resource["displayName"] = name
        resource["name"] = {"formatted": name}
    if user.scim_external_id:
        resource["externalId"] = user.scim_external_id
    if user.created_at:
        resource["meta"]["created"] = format_utc_iso(user.created_at)
    return resource


def _whole_number(raw: Optional[str], default: int, name: str) -> int:
    if raw is None or raw == "":
        return default
    if not re.fullmatch(r"-?[0-9]{1,9}", raw):
        raise ScimError(400, f"{name} must be a whole number.", "invalidValue")
    return int(raw)


def page_of(start_index: Optional[str], count: Optional[str]) -> tuple[int, int]:
    """The first row a list request wants, counted from 1, and how many."""
    return (
        max(_whole_number(start_index, 1, "startIndex"), 1),
        min(max(_whole_number(count, DEFAULT_PAGE, "count"), 0), MAX_PAGE),
    )


def list_users(
    db: Session, org_id: str, *, filter_text: Optional[str], start_index: Optional[str], count: Optional[str]
) -> dict[str, Any]:
    start, size = page_of(start_index, count)
    query = db.query(UserDB).filter(UserDB.org_id == org_id)
    if filter_text and filter_text.strip():
        query = query.filter(_filter_clause(filter_text))
    total = query.count()
    rows = query.order_by(UserDB.created_at.asc(), UserDB.id.asc()).offset(start - 1).limit(size).all() if size else []
    return {
        "schemas": [LIST_SCHEMA],
        "totalResults": total,
        "startIndex": start,
        "itemsPerPage": len(rows),
        "Resources": user_resources(db, rows),
    }


def _filter_clause(text: str):
    match = _FILTER_RE.match(text) if len(text) <= 1000 else None
    if match is None:
        raise ScimError(400, 'Only filters such as userName eq "ana@acme.com" are supported.', "invalidFilter")
    name = attribute_name(match.group(1))
    try:
        value = text_value(json.loads(match.group(2)), "The filter's value")
    except ValueError as exc:
        raise ScimError(400, "The filter's value couldn't be read.", "invalidFilter") from exc
    if name in ("username", "emails", "emails.value") or name.startswith("emails["):
        return func.lower(UserDB.email) == value.lower()
    if name == "externalid":
        return UserDB.scim_external_id == value
    if name == "id":
        return UserDB.id == value
    raise ScimError(400, "Users can be looked up by userName, externalId, id or emails.value.", "invalidFilter")


def get_user(db: Session, org_id: str, user_id: str) -> UserDB:
    user = None
    if ID_RE.match(user_id):
        user = db.query(UserDB).filter(UserDB.id == user_id, UserDB.org_id == org_id).first()
    if user is None:
        raise ScimError(404, "User not found.")
    return user


def active_sso(db: Session, org_id: str) -> list[dict[str, Any]]:
    saml, oidc = get_org_saml_config_raw(db, org_id), get_org_oidc_config_raw(db, org_id)
    return [cfg for cfg, on in ((saml, saml_ready(saml)), (oidc, oidc.get("enabled"))) if on]


def _default_role(configs: list[dict[str, Any]]) -> str:
    role = configs[0].get("default_role") if configs else None
    return role if role in VALID_ROLES else "viewer"


def new_user_role(db: Session, org_id: str) -> str:
    """The role somebody gets whom no group gives one: the default of the single sign-on settings."""
    return _default_role(active_sso(db, org_id))


def _require_allowed_domain(configs: list[dict[str, Any]], email: str) -> None:
    """The email must be one that some single sign-on of the organization lets in."""
    if not configs or any(not c.get("allowed_domains") for c in configs):
        return
    domain = email.split("@")[-1]
    if not any(domain in c["allowed_domains"] for c in configs):
        raise ScimError(400, f"Email domain '{domain}' is not permitted by the organization's single sign-on settings.", "invalidValue")


def _require_free_email(db: Session, org_id: str, email: str) -> None:
    if is_operator_address(email):  # an identity provider must not make somebody the server's operator
        raise ScimError(409, "This userName can't be used here.", "uniqueness")
    owner = db.query(UserDB.org_id).filter(func.lower(UserDB.email) == email).first()
    if owner is not None:
        where = "in this organization" if owner[0] == org_id else "in a different organization"
        raise ScimError(409, f"This userName already has an account {where}.", "uniqueness")


@contextmanager
def audited_refusals(db: Session, token: ScimTokenDB, action: str, target: Optional[str], client_ip: Optional[str]) -> Iterator[None]:
    """Records why a change was refused: the identity provider's own log is the only other place that shows it."""
    org_id, token_id = token.org_id, token.id
    try:
        yield
    except (ScimError, HTTPException) as exc:
        db.rollback()  # nothing half-changed is saved with the audit entry
        audit_scim(db, action, org_id, token_id, target, client_ip, str(exc.detail)[:300], result="FAILURE")
        raise


def audit_scim(
    db: Session, action: str, org_id: str, token_id: str, target: Optional[str], client_ip: Optional[str], details: str,
    result: str = "SUCCESS",
) -> None:
    record_audit_event(
        db,
        action=action,
        org_id=org_id,
        actor_id=f"scim_token:{token_id}",
        actor_email="SCIM",
        target=target,
        result=result,
        ip_address=client_ip,
        details=details,
    )


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:  # someone took the email since it was checked
        db.rollback()
        raise ScimError(409, "This userName already has an account.", "uniqueness") from exc


def create_user(db: Session, token: ScimTokenDB, body: dict[str, Any], client_ip: Optional[str]) -> UserDB:
    staged = staged_from_resource(body)
    if "username" not in staged:
        raise ScimError(400, "userName is required.", "invalidValue")
    email = _email(staged["username"])
    external_id = text_value(staged["externalid"], "externalId") if "externalid" in staged else None
    full_name = _full_name(staged, creating=True) or email.split("@")[0].capitalize()
    active = _boolean(staged.get("active", True), "active")
    org_id, token_id = token.org_id, token.id
    with audited_refusals(db, token, "SCIM_USER_CREATE", email, client_ip):
        configs = active_sso(db, org_id)
        _require_allowed_domain(configs, email)
        _require_free_email(db, org_id, email)
        # Hashed before the plan's lock is taken: it is slow on purpose.
        password = get_password_hash(secrets.token_urlsafe(32))
        require_room_for_account(db, org_id)
        if active:
            require_room_for_user(db, org_id)
        user = UserDB(
            id=f"usr-{uuid.uuid4().hex}",
            email=email,
            hashed_password=password,  # nobody knows it: the user signs in through the identity provider
            full_name=full_name,
            org_id=org_id,
            role=_default_role(configs),
            is_active=active,
            scim_external_id=external_id or None,
        )
        db.add(user)
        _commit(db)
    db.refresh(user)
    audit_scim(db, "SCIM_USER_CREATE", org_id, token_id, email, client_ip, f"member_id={user.id}, role={user.role}, active={active}")
    return user


def update_user(db: Session, token: ScimTokenDB, user_id: str, staged: dict[str, Any], client_ip: Optional[str]) -> UserDB:
    """Applies the attributes in `staged`; one left out keeps its value, for PUT too: a request that doesn't mention
    `active` must not let a deactivated user back in."""
    org_id, token_id = token.org_id, token.id
    user = get_user(db, org_id, user_id)
    was_active, old_email = user.is_active is not False, user.email
    email = _email(staged["username"]) if "username" in staged else old_email
    active = _boolean(staged["active"], "active") if "active" in staged else was_active
    changes, invites = [], ""
    with audited_refusals(db, token, "SCIM_USER_UPDATE", old_email, client_ip):
        if email != old_email.lower():
            _require_allowed_domain(active_sso(db, org_id), email)
            _require_free_email(db, org_id, email)
            follow_changed_email(db, org_id, old_email, email)
            user.email = email
            changes.append(f"email:{old_email}->{email}")
        full_name = _full_name(staged, creating=False)
        if full_name and full_name != user.full_name:
            user.full_name = full_name
            changes.append("name")
        if "externalid" in staged:
            external_id = text_value(staged["externalid"], "externalId") or None if staged["externalid"] is not None else None
            if external_id != user.scim_external_id:
                user.scim_external_id = external_id
                changes.append("externalId")
        if active != was_active:
            if active:
                require_room_for_user(db, org_id)
            else:
                refuse_losing_last_admin(db, user, "Cannot deactivate the last active admin of the organization.")
                invites = revoke_open_invites_of(db, user)
            user.is_active = active
            changes.append(f"active:{was_active}->{active}")
        if not changes:  # identity providers repeat themselves; the audit log needn't
            return user
        _commit(db)
    db.refresh(user)
    audit_scim(db, "SCIM_USER_UPDATE", org_id, token_id, user.email, client_ip, f"member_id={user.id}, {', '.join(changes)}{invites}"[:500])
    return user


def delete_user(db: Session, token: ScimTokenDB, user_id: str, client_ip: Optional[str]) -> None:
    org_id, token_id = token.org_id, token.id
    user = get_user(db, org_id, user_id)
    email = user.email
    with audited_refusals(db, token, "SCIM_USER_DELETE", email, client_ip):
        refuse_losing_last_admin(db, user, "Cannot remove the last active admin of the organization.")
        invites = delete_member(db, user)
    audit_scim(db, "SCIM_USER_DELETE", org_id, token_id, email, client_ip, f"member_id={user_id}{invites}")


# ---------------------------------------------------------------------------
# What this service supports (RFC 7644, section 4)


def service_provider_config() -> dict[str, Any]:
    no = {"supported": False}
    return {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
        "patch": {"supported": True},
        "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
        "filter": {"supported": True, "maxResults": MAX_PAGE},
        "changePassword": no,
        "sort": no,
        "etag": no,
        "authenticationSchemes": [
            {
                "type": "oauthbearertoken",
                "name": "Bearer token",
                "description": "A SCIM token made in ZELQORA's Settings, under Sign-in.",
                "primary": True,
            }
        ],
    }


def _listed(resources: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schemas": [LIST_SCHEMA],
        "totalResults": len(resources),
        "startIndex": 1,
        "itemsPerPage": len(resources),
        "Resources": resources,
    }


def resource_types() -> dict[str, Any]:
    return _listed([
        {
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"],
            "id": "User",
            "name": "User",
            "endpoint": "/Users",
            "description": "A member of the organization",
            "schema": USER_SCHEMA,
        },
        {
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"],
            "id": "Group",
            "name": "Group",
            "endpoint": "/Groups",
            "description": "A group of members, which an admin of the organization can give a role",
            "schema": GROUP_SCHEMA,
        },
    ])


def _schema_attribute(name: str, kind: str = "string", **extra: Any) -> dict[str, Any]:
    return {
        "name": name, "type": kind, "multiValued": False, "description": "", "required": False, "caseExact": False,
        "mutability": "readWrite", "returned": "default", "uniqueness": "none", **extra,
    }


def schemas() -> dict[str, Any]:
    return _listed([
        {
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:Schema"],
            "id": USER_SCHEMA,
            "name": "User",
            "description": "User account",
            "attributes": [
                _schema_attribute("userName", description="The email address the user signs in with", required=True, uniqueness="global"),
                _schema_attribute("displayName"),
                _schema_attribute("name", "complex", subAttributes=[
                    _schema_attribute("formatted"),
                    _schema_attribute("givenName", mutability="writeOnly", returned="never"),
                    _schema_attribute("familyName", mutability="writeOnly", returned="never"),
                ]),
                _schema_attribute("active", "boolean"),
                _schema_attribute("emails", "complex", multiValued=True, mutability="readOnly", subAttributes=[
                    _schema_attribute("value", mutability="readOnly"),
                    _schema_attribute("type", mutability="readOnly"),
                    _schema_attribute("primary", "boolean", mutability="readOnly"),
                ]),
                _schema_attribute("groups", "complex", multiValued=True, mutability="readOnly", subAttributes=[
                    _schema_attribute("value", mutability="readOnly"),
                    _schema_attribute("display", mutability="readOnly"),
                ]),
            ],
        },
        {
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:Schema"],
            "id": GROUP_SCHEMA,
            "name": "Group",
            "description": "Group of users",
            "attributes": [
                _schema_attribute("displayName", description="Unique in the organization", required=True, uniqueness="server"),
                _schema_attribute("members", "complex", multiValued=True, subAttributes=[
                    _schema_attribute("value", description="The id of a user", mutability="immutable"),
                    _schema_attribute("display", mutability="readOnly"),
                ]),
            ],
        },
    ])
