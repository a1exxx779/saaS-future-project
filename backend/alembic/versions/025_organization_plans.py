"""Each organization's plan (roadmap item 22, part B).

`organizations.plan`: `free`, `pro`, `enterprise`, or NULL for no plan and no limits. Existing organizations get NULL:
nothing changes for them until the operator assigns a plan (`python -m app.manage_plans`).

Downgrade drops the column: which organization had which plan is lost.

Revision ID: 025_organization_plans
Revises: 024_audit_exports
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "025_organization_plans"
down_revision: Union[str, None] = "024_audit_exports"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> set[str] | None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("organizations"):
        return None
    return {c["name"] for c in insp.get_columns("organizations")}


def upgrade() -> None:
    # A development database may already have it (app.db.database adds it at startup).
    columns = _columns()
    if columns is not None and "plan" not in columns:
        op.add_column("organizations", sa.Column("plan", sa.String(), nullable=True))


def downgrade() -> None:
    columns = _columns()
    if columns is not None and "plan" in columns:
        # Not a batch: on SQLite that rebuilds the table, and every tenant's rows point at it.
        op.drop_column("organizations", "plan")
