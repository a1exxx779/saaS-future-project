"""Runbooks: customer-defined fixes made of steps from a fixed set (roadmap item 20, part A).

A `runbooks` table (one name per organization, a version that goes up with each edit) and four nullable columns on
`remediation_actions` for a runbook run: the runbook's id, name and version, and a copy of its steps as JSON. NULL on
every older row: it is a single fix.

Revision ID: 022_runbooks
Revises: 021_remediation_dry_run
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "022_runbooks"
down_revision: Union[str, None] = "021_remediation_dry_run"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ACTION_COLUMNS = {
    "runbook_id": lambda: sa.String(),
    "runbook_name": lambda: sa.String(),
    "runbook_version": lambda: sa.Integer(),
    "runbook_steps": lambda: sa.Text(),
}


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("runbooks"):
        op.create_table(
            "runbooks",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("org_id", sa.String(), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("steps_json", sa.Text(), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("created_by", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_by", sa.String(), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name="fk_runbooks_org_id"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("org_id", "name", name="uq_runbooks_org_name"),
        )
        op.create_index("ix_runbooks_id", "runbooks", ["id"], unique=False)
        op.create_index("ix_runbooks_org_id", "runbooks", ["org_id"], unique=False)
    if insp.has_table("remediation_actions"):
        columns = {c["name"] for c in insp.get_columns("remediation_actions")}
        for name, type_ in _ACTION_COLUMNS.items():
            if name not in columns:
                op.add_column("remediation_actions", sa.Column(name, type_(), nullable=True))


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("remediation_actions"):
        columns = {c["name"] for c in insp.get_columns("remediation_actions")}
        present = [name for name in _ACTION_COLUMNS if name in columns]
        if present:
            with op.batch_alter_table("remediation_actions") as batch:
                for name in present:
                    batch.drop_column(name)
    if insp.has_table("runbooks"):
        op.drop_table("runbooks")
