"""Keep the server-side dry run of a fix waiting for approval (roadmap item 19, part A).

Four nullable columns on `remediation_actions`: `dry_run_status` (REQUESTED, SENT, PASSED or FAILED), when it was
asked for and when the agent answered, and the agent's report as JSON. NULL on every older row: no dry run was made.

Revision ID: 021_remediation_dry_run
Revises: 020_audit_chain_checkpoints
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "021_remediation_dry_run"
down_revision: Union[str, None] = "020_audit_chain_checkpoints"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = {
    "dry_run_status": lambda: sa.String(),
    "dry_run_requested_at": lambda: sa.DateTime(timezone=True),
    "dry_run_completed_at": lambda: sa.DateTime(timezone=True),
    "dry_run_result": lambda: sa.Text(),
}


def _columns() -> set[str] | None:
    """The table's column names, or None when the table doesn't exist."""
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("remediation_actions"):
        return None
    return {c["name"] for c in insp.get_columns("remediation_actions")}


def upgrade() -> None:
    columns = _columns()
    if columns is None:
        return
    for name, type_ in _COLUMNS.items():
        if name not in columns:
            op.add_column("remediation_actions", sa.Column(name, type_(), nullable=True))


def downgrade() -> None:
    columns = _columns()
    if columns is None:
        return
    present = [name for name in _COLUMNS if name in columns]
    if present:
        with op.batch_alter_table("remediation_actions") as batch:
            for name in present:
                batch.drop_column(name)
