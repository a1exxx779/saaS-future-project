"""SCIM 2.0 groups (RFC 7643 section 4.2, RFC 7644; v5 item 22): the identity provider's groups and who is in them.

What a group may do here is an admin's decision (app.services.group_roles); this keeps the membership and settles the
roles of whoever joins or leaves a group that has one, in the same transaction.

- A token reaches only its own organization's groups, and only its users can be members. A group can't hold groups.
- `displayName` is unique in the organization, whatever its case: Entra ID looks groups up by it.
- A PATCH is answered without a body: with it, every change to a large group would list all its members.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Optional

from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.time_utils import format_utc_iso, utc_now
from app.db.models import ScimGroupDB, ScimGroupMemberDB, ScimTokenDB, UserDB
from app.services.group_roles import Settled, audit_changes, in_parts, lock_groups, member_ids, settle_roles
from app.services.scim import (
    GROUP_SCHEMA,
    ID_RE,
    LIST_SCHEMA,
    SCIM_PATH,
    ScimError,
    attribute_name,
    audit_scim,
    audited_refusals,
    base_url,
    page_of,
    patch_operations,
    text_value,
)

MAX_GROUPS_PER_ORG = 500
MAX_MEMBERS_PER_REQUEST = 10_000

_MEMBER_PATH_RE = re.compile(r'^members\[\s*value\s+eq\s+("(?:[^"\\]|\\.)*")\s*\]$', re.IGNORECASE)
_TERM = r'(\S+)\s+eq\s+("(?:[^"\\]|\\.)*")'
_TERM_RE = re.compile(_TERM, re.IGNORECASE)
_FILTER_RE = re.compile(rf"^\s*{_TERM}(?:\s+and\s+{_TERM})?\s*$", re.IGNORECASE)


def _attribute(name: Any) -> str:
    return attribute_name(name, GROUP_SCHEMA)


def _name_key(name: str) -> str:
    return name.casefold()


# ---------------------------------------------------------------------------
# Reading requests


def _name(value: Any) -> str:
    name = text_value(value, "displayName")
    if not name:
        raise ScimError(400, "displayName is required.", "invalidValue")
    return name


def _ids(value: Any) -> set[str]:
    """The users in a list of members, as in `[{"value": "<user id>"}]`. One of them alone needs no list."""
    items = value if isinstance(value, list) else [value]
    if len(items) > MAX_MEMBERS_PER_REQUEST:
        raise ScimError(413, f"At most {MAX_MEMBERS_PER_REQUEST} members fit in one request.", "tooMany")
    ids = set()
    for item in items:
        fields = {str(k).lower(): v for k, v in item.items()} if isinstance(item, dict) else {}
        user_id = fields.get("value")
        if not isinstance(user_id, str) or not user_id.strip():
            raise ScimError(400, "Each member needs the id of a user as its value.", "invalidValue")
        ids.add(user_id.strip())
    return ids


class _Changes:
    """What a request asks of a group: attributes to set, and steps that turn the old list of members into the new."""

    def __init__(self) -> None:
        self.attributes: dict[str, Any] = {}
        self.steps: list[tuple[str, set[str]]] = []  # "set", "add" or "remove"

    def stage(self, name: Any, value: Any, step: str) -> None:
        key = _attribute(name)
        if key == "members":
            self.steps.append((step, _ids(value)))
        elif key.startswith("members"):
            raise ScimError(400, f"The path {str(name)[:100]} isn't supported here.", "invalidPath")
        elif key in ("displayname", "externalid"):
            self.attributes[key] = value

    def members(self, before: set[str]) -> set[str]:
        after = set(before)
        for step, ids in self.steps:
            after = after | ids if step == "add" else after - ids if step == "remove" else set(ids)
        return after


def from_resource(body: dict[str, Any]) -> _Changes:
    """A whole group, from POST or PUT. What it leaves out keeps its value, for PUT too: a rename that doesn't mention
    the members must not empty the group. An empty list does."""
    changes = _Changes()
    for name, value in body.items():
        if value is not None:
            changes.stage(name, value, "set")
    return changes


def from_patch(body: dict[str, Any]) -> _Changes:
    changes = _Changes()
    for kind, path, value in patch_operations(body):
        if kind == "remove":
            _stage_removal(changes, path, value)
        elif path:
            changes.stage(path, value, "add" if kind == "add" else "set")
        elif isinstance(value, dict):
            for name, item in value.items():
                changes.stage(name, item, "add" if kind == "add" else "set")
        else:
            raise ScimError(400, "An operation without a path needs an object of attributes as its value.", "invalidValue")
    return changes


def _stage_removal(changes: _Changes, path: str, value: Any) -> None:
    """The members to remove are in the path (`members[value eq "<id>"]`: RFC 7644, Okta) or in the value (Entra ID
    unless its tenant URL carries the aadOptscim062020 flag). A path of just `members` with no value removes them all."""
    key = _attribute(path)
    selected = _MEMBER_PATH_RE.match(path.strip())
    if selected:
        changes.steps.append(("remove", {_quoted(selected.group(1), "invalidPath")}))
    elif key == "members" and value is None:
        changes.steps.append(("set", set()))
    elif key == "members":
        changes.steps.append(("remove", _ids(value)))
    elif key.startswith("members"):
        raise ScimError(400, f"The path {path[:100]} isn't supported here.", "invalidPath")
    elif key == "displayname":
        raise ScimError(400, f"{path} can't be removed.", "mutability")
    elif key == "externalid":
        changes.attributes[key] = None


def _quoted(raw: str, scim_type: str) -> str:
    try:
        return text_value(json.loads(raw), "The filter's value")
    except ValueError as exc:
        raise ScimError(400, "The filter's value couldn't be read.", scim_type) from exc


# ---------------------------------------------------------------------------
# Answers


def shows_members(attributes: Optional[str], excluded: Optional[str]) -> bool:
    """Whether the answer lists the members. Entra ID and Okta leave them out when they only look a group up."""
    def named(raw: Optional[str]) -> set[str]:
        return {_attribute(part).split(".")[0] for part in (raw or "").split(",") if part.strip()}

    return "members" in named(attributes) if named(attributes) else "members" not in named(excluded)


def group_resources(db: Session, groups: Iterable[ScimGroupDB], *, members: bool = True) -> list[dict[str, Any]]:
    groups = list(groups)
    root = base_url() or SCIM_PATH
    listed: dict[str, list[dict[str, Any]]] = {g.id: [] for g in groups}
    if members and groups:
        rows = (
            db.query(ScimGroupMemberDB.group_id, UserDB.id, UserDB.email)
            .join(UserDB, UserDB.id == ScimGroupMemberDB.user_id)
            .filter(ScimGroupMemberDB.group_id.in_(list(listed)))
            .order_by(UserDB.email.asc())
        )
        for group_id, user_id, email in rows:
            listed[group_id].append({"value": user_id, "display": email, "type": "User", "$ref": f"{root}/Users/{user_id}"})
    resources = []
    for group in groups:
        resource: dict[str, Any] = {
            "schemas": [GROUP_SCHEMA],
            "id": group.id,
            "displayName": group.name,
            "meta": {
                "resourceType": "Group",
                "location": f"{root}/Groups/{group.id}",
                "created": format_utc_iso(group.created_at),
                "lastModified": format_utc_iso(group.updated_at),
            },
        }
        if group.external_id:
            resource["externalId"] = group.external_id
        if members:
            resource["members"] = listed[group.id]
        resources.append(resource)
    return resources


def list_groups(
    db: Session, org_id: str, *, filter_text: Optional[str], start_index: Optional[str], count: Optional[str], members: bool
) -> dict[str, Any]:
    start, size = page_of(start_index, count)
    query = db.query(ScimGroupDB).filter(ScimGroupDB.org_id == org_id)
    if filter_text and filter_text.strip():
        query = query.filter(*_filter_clauses(org_id, filter_text))
    total = query.count()
    rows = query.order_by(ScimGroupDB.created_at.asc(), ScimGroupDB.id.asc()).offset(start - 1).limit(size).all() if size else []
    return {
        "schemas": [LIST_SCHEMA],
        "totalResults": total,
        "startIndex": start,
        "itemsPerPage": len(rows),
        "Resources": group_resources(db, rows, members=members),
    }


def _filter_clauses(org_id: str, text: str) -> list[Any]:
    """One `attribute eq "value"`, or two joined by `and`: Entra ID asks whether a user is in a group that way."""
    if len(text) > 1000 or not _FILTER_RE.match(text):
        raise ScimError(400, 'Only filters such as displayName eq "Platform admins" are supported.', "invalidFilter")
    clauses = []
    for name, raw in _TERM_RE.findall(text):
        key, value = _attribute(name), _quoted(raw, "invalidFilter")
        if key == "displayname":
            clauses.append(ScimGroupDB.name_key == _name_key(value))
        elif key == "externalid":
            clauses.append(ScimGroupDB.external_id == value)
        elif key == "id":
            clauses.append(ScimGroupDB.id == value)
        elif key in ("members", "members.value"):
            clauses.append(ScimGroupDB.members.any(ScimGroupMemberDB.user_id == value))
        else:
            raise ScimError(400, "Groups can be looked up by displayName, externalId, id or members.", "invalidFilter")
    return clauses


def get_group(db: Session, org_id: str, group_id: str) -> ScimGroupDB:
    group = None
    if ID_RE.match(group_id):
        group = db.query(ScimGroupDB).filter(ScimGroupDB.id == group_id, ScimGroupDB.org_id == org_id).first()
    if group is None:
        raise ScimError(404, "Group not found.")
    return group


# ---------------------------------------------------------------------------
# Changes


def _require_free_name(db: Session, org_id: str, name: str) -> None:
    if db.query(ScimGroupDB.id).filter(ScimGroupDB.org_id == org_id, ScimGroupDB.name_key == _name_key(name)).first():
        raise ScimError(409, "This organization already has a group with this displayName.", "uniqueness")


def _change_members(db: Session, group: ScimGroupDB, joined: set[str], gone: set[str]) -> None:
    known: set[str] = set()
    for ids in in_parts(joined):
        known |= {i for (i,) in db.query(UserDB.id).filter(UserDB.org_id == group.org_id, UserDB.id.in_(ids))}
    if joined - known:
        # The same answer whether the id is nobody's, a group's or another organization's.
        raise ScimError(400, "A member isn't a user of this organization. Provision the user first.", "invalidValue")
    for ids in in_parts(gone):
        db.query(ScimGroupMemberDB).filter(
            ScimGroupMemberDB.group_id == group.id, ScimGroupMemberDB.user_id.in_(ids)
        ).delete(synchronize_session=False)
    if joined:
        db.flush()
        db.execute(insert(ScimGroupMemberDB), [{"group_id": group.id, "user_id": i, "org_id": group.org_id} for i in sorted(joined)])


def _save(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        raise _changed_meanwhile() from exc


def _changed_meanwhile() -> ScimError:
    # Another request took the name, or a user was removed, since both were checked.
    return ScimError(409, "The group or one of its members changed at the same moment. Try again.", "uniqueness")


def create_group(db: Session, token: ScimTokenDB, body: dict[str, Any], client_ip: Optional[str]) -> ScimGroupDB:
    changes = from_resource(body)
    name = _name(changes.attributes.get("displayname", ""))
    external_id = text_value(changes.attributes.get("externalid", ""), "externalId") or None
    org_id, token_id = token.org_id, token.id
    with audited_refusals(db, token, "SCIM_GROUP_CREATE", name, client_ip):
        lock_groups(db, org_id)
        _require_free_name(db, org_id, name)
        if db.query(ScimGroupDB).filter(ScimGroupDB.org_id == org_id).count() >= MAX_GROUPS_PER_ORG:
            raise ScimError(400, f"An organization can have at most {MAX_GROUPS_PER_ORG} groups here. Send only the ones that give a role.", "tooMany")
        group = ScimGroupDB(org_id=org_id, name=name, name_key=_name_key(name), external_id=external_id)
        joined = changes.members(set())
        try:
            db.add(group)
            db.flush()
            _change_members(db, group, joined, set())
        except IntegrityError as exc:
            raise _changed_meanwhile() from exc
        _save(db)
    db.refresh(group)
    # No role changes: an admin hasn't given this group one yet.
    audit_scim(db, "SCIM_GROUP_CREATE", org_id, token_id, name, client_ip, f"group_id={group.id}, members={len(joined)}")
    return group


def update_group(db: Session, token: ScimTokenDB, group_id: str, changes: _Changes, client_ip: Optional[str]) -> ScimGroupDB:
    org_id, token_id = token.org_id, token.id
    lock_groups(db, org_id)
    group = get_group(db, org_id, group_id)
    old_name, notes, settled = group.name, [], Settled()
    with audited_refusals(db, token, "SCIM_GROUP_UPDATE", old_name, client_ip):
        if "displayname" in changes.attributes:
            name = _name(changes.attributes["displayname"])
            if name != old_name:
                if _name_key(name) != group.name_key:
                    _require_free_name(db, org_id, name)
                group.name, group.name_key = name, _name_key(name)
                notes.append(f"name:{old_name}->{name}")
        if "externalid" in changes.attributes:
            external_id = text_value(changes.attributes["externalid"] or "", "externalId") or None
            if external_id != group.external_id:
                group.external_id = external_id
                notes.append("externalId")
        before = member_ids(db, group_id) if changes.steps else set()
        after = changes.members(before)
        joined, gone = after - before, before - after
        if joined or gone:
            notes.append(f"members:+{len(joined)}-{len(gone)}")
        if not notes:  # identity providers repeat themselves; the audit log needn't
            return group
        group.updated_at = utc_now()
        try:
            _change_members(db, group, joined, gone)
            if group.role is not None:
                settled = settle_roles(db, org_id, joined | gone)
        except IntegrityError as exc:
            raise _changed_meanwhile() from exc
        _save(db)
    db.refresh(group)
    # The members first: a long name must not push them out of the entry.
    audit_scim(db, "SCIM_GROUP_UPDATE", org_id, token_id, group.name, client_ip, f"group_id={group_id}, {', '.join(reversed(notes))}"[:500])
    audit_changes(db, org_id, settled, group=group.name, actor_id=f"scim_token:{token_id}", actor_email="SCIM", client_ip=client_ip)
    return group


def delete_group(db: Session, token: ScimTokenDB, group_id: str, client_ip: Optional[str]) -> None:
    org_id, token_id = token.org_id, token.id
    lock_groups(db, org_id)
    group = get_group(db, org_id, group_id)
    name, settled = group.name, Settled()
    with audited_refusals(db, token, "SCIM_GROUP_DELETE", name, client_ip):
        gone, had_role = member_ids(db, group_id), group.role is not None
        _change_members(db, group, set(), gone)
        db.delete(group)
        if had_role:
            settled = settle_roles(db, org_id, gone)
        _save(db)
    audit_scim(db, "SCIM_GROUP_DELETE", org_id, token_id, name, client_ip, f"group_id={group_id}, members={len(gone)}")
    audit_changes(db, org_id, settled, group=name, actor_id=f"scim_token:{token_id}", actor_email="SCIM", client_ip=client_ip)
