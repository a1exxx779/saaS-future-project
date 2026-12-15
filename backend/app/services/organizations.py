"""Organizations: the tenants every tenant-owned row belongs to (roadmap item 4).

An organization id is opaque and immutable: audit-log hashes and issued tokens contain it, so it is never rewritten.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.db.models import OrganizationDB
from app.services.plans import signup_plan

DEFAULT_ORG_ID = "org-default"
DEFAULT_ORG_NAME = "Default organization"
# Rows from before organizations existed that no parent row could attribute to a tenant. Nobody belongs to it.
UNASSIGNED_ORG_ID = "org-unassigned"
# Failed sign-ins for an email with no account have no tenant; their audit events are kept here. Nobody belongs to it.
UNKNOWN_ACCOUNT_ORG_ID = "org-unknown"
# Organizations every database has (migrations 014 and 015; init_db for development databases).
SYSTEM_ORGANIZATIONS = {DEFAULT_ORG_ID: DEFAULT_ORG_NAME, UNKNOWN_ACCOUNT_ORG_ID: "Sign-in attempts for unknown accounts"}


def require_org_id(org_id: str | None) -> str:
    """The organization id, stripped. A missing one is a bug in the caller, so it raises instead of filing the work
    under the default organization (which made one tenant's data visible to another before item 4)."""
    clean = (org_id or "").strip()
    if not clean:
        raise ValueError("An organization id is required")
    return clean


def new_org_id() -> str:
    """A fresh organization id: `org-` and a random UUID (122 random bits, where `org-` + 8 hex had 32)."""
    return f"org-{uuid.uuid4()}"


def create_organization(db: Session, name: str) -> OrganizationDB:
    """Adds a new organization, on the sign-up plan, to the session and flushes it, so the caller can point rows at it in the same
    transaction. The id is the primary key: a duplicate fails the flush instead of merging two tenants."""
    org = OrganizationDB(id=new_org_id(), name=(name or "").strip()[:200] or "Organization", plan=signup_plan())
    db.add(org)
    db.flush()
    return org


def ensure_organization(db: Session, org_id: str, name: str | None = None) -> OrganizationDB:
    """Returns the organization `org_id`, creating it (without a plan: no limits) when it doesn't exist yet.

    Only for ids the operator configured (the default organization, `OIDC_DEFAULT_ORG_ID`), never for an id taken
    from a request: a client must not be able to create a tenant by naming one.
    """
    org = db.get(OrganizationDB, org_id)
    if org is None:
        org = OrganizationDB(id=org_id, name=name or (DEFAULT_ORG_NAME if org_id == DEFAULT_ORG_ID else org_id))
        db.add(org)
        db.flush()
    return org
