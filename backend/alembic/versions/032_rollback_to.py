"""Keep the version a rollback goes back to (agent 1.16.0).

`rollback_to` is the Deployment revision ZELQORA chose, the last one that worked. The person approving sees it, and it is
signed with the fix. NULL on every other fix and on existing rows: the agent then goes back by itself, as before.

Downgrade drops the column.

Revision ID: 032_rollback_to
Revises: 031_delete_organization
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "032_rollback_to"
down_revision: Union[str, None] = "031_delete_organization"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists() -> bool:
    return "rollback_to" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("remediation_actions")}


def upgrade() -> None:
    if not _exists():  # a development database may have it (app.db.database adds it at startup)
        op.add_column("remediation_actions", sa.Column("rollback_to", sa.String(), nullable=True))


def downgrade() -> None:
    if _exists():
        with op.batch_alter_table("remediation_actions") as batch:
            batch.drop_column("rollback_to")
