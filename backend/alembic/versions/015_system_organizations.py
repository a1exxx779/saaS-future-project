"""Make sure the system organizations exist.

Failed sign-ins for an email with no account are audited under org-unknown. Since 014 audit_logs.org_id is a foreign
key, so org-unknown must be an organization, or those events are rejected and lost. 014 created it only where such
an event had already been recorded; this adds it everywhere.

Revision ID: 015_system_organizations
Revises: 014_organizations
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "015_system_organizations"
down_revision: Union[str, None] = "014_organizations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Copied, not imported: a migration must not change when application code does.
SYSTEM_ORGANIZATIONS = {"org-default": "Default organization", "org-unknown": "Sign-in attempts for unknown accounts"}


def upgrade() -> None:
    bind = op.get_bind()
    known = {r[0] for r in bind.execute(sa.text("SELECT id FROM organizations"))}
    org_table = sa.table("organizations", sa.column("id", sa.String()), sa.column("name", sa.String()), sa.column("created_at", sa.DateTime(timezone=True)))
    now = datetime.now(timezone.utc)
    rows = [{"id": i, "name": n, "created_at": now} for i, n in SYSTEM_ORGANIZATIONS.items() if i not in known]
    if rows:
        op.bulk_insert(org_table, rows)
    # Name org-unknown properly where 014 created it with its id as the name.
    bind.execute(
        sa.text("UPDATE organizations SET name = :name WHERE id = 'org-unknown' AND name = 'org-unknown'"),
        {"name": SYSTEM_ORGANIZATIONS["org-unknown"]},
    )


def downgrade() -> None:
    # Nothing to undo: audit rows reference org-unknown, and 014's downgrade drops the table anyway.
    pass
