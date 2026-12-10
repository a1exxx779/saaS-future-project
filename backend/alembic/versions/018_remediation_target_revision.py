"""Record the Deployment revision a fix was proposed for (roadmap item 26, part B).

A fix proposed for revision N must not run once the Deployment has moved on: a rollback approved after the team
shipped a fix would roll back the good release. `remediation_actions.target_revision` holds the revision the
failing pod's Deployment had when the fix was proposed; NULL when it wasn't known (older rows, other workloads).

Revision ID: 018_remediation_target_revision
Revises: 017_scrub_stored_agent_tokens
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "018_remediation_target_revision"
down_revision: Union[str, None] = "017_scrub_stored_agent_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> set[str] | None:
    """The table's column names, or None when the table doesn't exist."""
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("remediation_actions"):
        return None
    return {c["name"] for c in insp.get_columns("remediation_actions")}


def upgrade() -> None:
    columns = _columns()
    if columns is not None and "target_revision" not in columns:
        op.add_column("remediation_actions", sa.Column("target_revision", sa.String(), nullable=True))


def downgrade() -> None:
    columns = _columns()
    if columns is not None and "target_revision" in columns:
        with op.batch_alter_table("remediation_actions") as batch:
            batch.drop_column("target_revision")
