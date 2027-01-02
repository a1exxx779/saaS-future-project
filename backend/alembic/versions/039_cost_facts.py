"""Keep why a lower request was proposed on the Costs page (Growth item 2).

`cost_facts` is JSON: what the container asked for, the most it used, for how long it was measured and the estimated saving a
month. It is NULL on every other fix, and that is how the two are told apart: one for a cost waits for approval whoever starts
it, belongs to no incident, and isn't run once the app has a problem.

Downgrade drops the column. A cost fix that still waits then looks like one for a pod that can't start.

Revision ID: 039_cost_facts
Revises: 038_scim_groups
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "039_cost_facts"
down_revision: Union[str, None] = "038_scim_groups"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists() -> bool:
    return "cost_facts" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("remediation_actions")}


def upgrade() -> None:
    if not _exists():  # a development database may have it (app.db.database adds it at startup)
        op.add_column("remediation_actions", sa.Column("cost_facts", sa.Text(), nullable=True))


def downgrade() -> None:
    if _exists():
        with op.batch_alter_table("remediation_actions") as batch:
            batch.drop_column("cost_facts")
