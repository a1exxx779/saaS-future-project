"""Keep the size a volume is made (agent 1.20.0).

`target_size` is the size ZELQORA suggested for an almost full volume. The person approving sees it, and it is signed with
the fix. NULL on every other fix and on existing rows.

Downgrade drops the column.

Revision ID: 034_target_size
Revises: 033_new_org_invites
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "034_target_size"
down_revision: Union[str, None] = "033_new_org_invites"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _exists() -> bool:
    return "target_size" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("remediation_actions")}


def upgrade() -> None:
    if not _exists():  # a development database may have it (app.db.database adds it at startup)
        op.add_column("remediation_actions", sa.Column("target_size", sa.String(), nullable=True))


def downgrade() -> None:
    if _exists():
        with op.batch_alter_table("remediation_actions") as batch:
            batch.drop_column("target_size")
