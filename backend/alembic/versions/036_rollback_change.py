"""Keep what a rollback changes with it, so it can go to Git as well (v5 item 11, part B).

`rollback_change` is JSON: the image each container goes back to and the one it has now, the names of anything else that
differs between the two versions, and whether the earlier one was seen working. It is NULL on every other fix, and on
rollbacks from agents before 1.23.0, which don't report it.

Downgrade drops the column: rollbacks then can't go to Git any more, and run in the cluster as before.

Revision ID: 036_rollback_change
Revises: 035_fix_pull_requests
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "036_rollback_change"
down_revision: Union[str, None] = "035_fix_pull_requests"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists() -> bool:
    return "rollback_change" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("remediation_actions")}


def upgrade() -> None:
    if not _exists():  # a development database may have it (app.db.database adds it at startup)
        op.add_column("remediation_actions", sa.Column("rollback_change", sa.Text(), nullable=True))


def downgrade() -> None:
    if _exists():
        with op.batch_alter_table("remediation_actions") as batch:
            batch.drop_column("rollback_change")
