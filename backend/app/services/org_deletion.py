"""Deleting an organization with everything that belongs to it (v5 item 8). There is no way back but a database backup.

Every table with an `org_id` is emptied of the organization's rows, whichever tables there are: one added later is
covered without a change here. The audit log goes last, with the organization itself (ON DELETE CASCADE): the database
lets its entries go only then (app.db.audit_guard). What stays is one entry in the audit log of the server's own
organization, with the deleted organization's id and no personal data.

Nothing reaches the customers' clusters: their agents are refused from then on, and the customer uninstalls them.
"""

from __future__ import annotations

import logging
import os
import unicodedata

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.db.audit_guard import KEPT_ORG_IDS
from app.db.database import Base
from app.db.models import AuditLogDB, ClusterDB, OrganizationDB, OrgInviteDB, PendingSignupDB, UserDB
from app.services.audit import record_audit_event
from app.services.organizations import DEFAULT_ORG_ID
from app.services.server_operator import is_server_operator
from app.services.signup import invite_only

logger = logging.getLogger("zelqora.org_deletion")

_ATTEMPTS = 3


def why_not_deletable(db: Session, org_id: str) -> str | None:
    """The reason an organization can't be deleted, or None. The server needs its own organizations to run, and an
    invite-only one needs somebody who can sign in and invite."""
    if org_id in KEPT_ORG_IDS or org_id == os.getenv("OIDC_DEFAULT_ORG_ID", "").strip():
        return "This is the server's own organization, which ZELQORA needs to run. It can't be deleted."
    if any(is_server_operator(user) for user in db.query(UserDB).filter(UserDB.org_id == org_id)):
        return "The people who run this ZELQORA server (OPERATOR_EMAILS) are in this organization. It can't be deleted."
    others = db.query(UserDB.id).filter(UserDB.org_id != org_id, UserDB.is_active.isnot(False))
    if invite_only() and others.first() is None:
        return (
            "This is the only organization with active accounts on this server, and signing up needs an invite: nobody could get in "
            "any more. It can't be deleted."
        )
    return None


def is_typed_name(typed: str, name: str) -> bool:
    """Whether somebody typed the organization's name. Phones turn a straight apostrophe into a curly one, and a page
    shows several spaces as one: neither makes it another name."""

    def plain(text: str) -> str:
        return " ".join(unicodedata.normalize("NFC", text).replace("\u2018", "'").replace("\u2019", "'").split())

    return plain(typed) == plain(name)


def _delete_rows(db: Session, org_id: str) -> None:
    # Locked first: whatever writes a row for the organization meanwhile (an agent's report, a background job) waits,
    # then fails, instead of leaving a row behind. SQLite has one writer at a time and ignores this.
    if db.query(OrganizationDB.id).filter(OrganizationDB.id == org_id).with_for_update().first() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This organization no longer exists.")
    clusters = select(ClusterDB.id).where(ClusterDB.org_id == org_id)
    invites = select(OrgInviteDB.id).where(OrgInviteDB.org_id == org_id)
    users = select(UserDB.id).where(UserDB.org_id == org_id)
    db.query(PendingSignupDB).filter(PendingSignupDB.invite_id.in_(invites)).delete(synchronize_session=False)
    db.query(ClusterDB).filter(ClusterDB.owner_id.in_(users)).update({"owner_id": None}, synchronize_session=False)
    for table in reversed(Base.metadata.sorted_tables):  # children before their parents
        if table in (AuditLogDB.__table__, OrganizationDB.__table__):
            continue
        belongs = [table.c.org_id == org_id] if "org_id" in table.c else []
        if "cluster_id" in table.c:
            belongs.append(table.c.cluster_id.in_(clusters))
        if belongs:
            db.execute(table.delete().where(or_(*belongs)))
    db.execute(OrganizationDB.__table__.delete().where(OrganizationDB.id == org_id))


def delete_organization(db: Session, org_id: str) -> None:
    """Deletes the organization and all its data in one transaction: everything goes, or nothing does. Who may ask for it
    is checked by the caller."""
    problem = why_not_deletable(db, org_id)
    if problem:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=problem)
    db.rollback()  # nothing the request read or wrote so far takes part
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            _delete_rows(db, org_id)
            db.commit()
            break
        except (IntegrityError, OperationalError) as exc:
            # Something was writing to it at the same moment (a deadlock, or a row added on SQLite): start over.
            db.rollback()
            if attempt == _ATTEMPTS:
                logger.error("Organization %s could not be deleted: %s", org_id, exc.orig)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="The organization could not be deleted because it is busy. Nothing was deleted: try again.",
                ) from exc
        except BaseException:
            db.rollback()
            raise
    logger.warning("Organization %s was deleted with all its data", org_id)
    record_audit_event(db, action="ORG_DELETED", org_id=DEFAULT_ORG_ID, target=org_id)
