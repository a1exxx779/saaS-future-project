"""The error types a runbook is proposed for (roadmap item 20, part B).

One nullable column, `runbooks.triggers_json`: a JSON list of fix-plan kinds (app.services.fix_planner, such as
"oom_killed"). When an error of one of them appears, the runbook is proposed for approval instead of the built-in fix.
NULL on older rows: the runbook is only run by hand.

Revision ID: 023_runbook_triggers
Revises: 022_runbooks
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "023_runbook_triggers"
down_revision: Union[str, None] = "022_runbooks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> set[str] | None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("runbooks"):
        return None
    return {c["name"] for c in insp.get_columns("runbooks")}


def upgrade() -> None:
    columns = _columns()
    if columns is not None and "triggers_json" not in columns:
        op.add_column("runbooks", sa.Column("triggers_json", sa.Text(), nullable=True))


def downgrade() -> None:
    columns = _columns()
    if columns is not None and "triggers_json" in columns:
        with op.batch_alter_table("runbooks") as batch:
            batch.drop_column("triggers_json")
