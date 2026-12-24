"""Keep the owner of the pod an incident or a fix is about (v5 item 6).

`owner_kind` and `owner_name` are the pod's controller as the agent reports it ("" when it has none), so fixes and
incidents are matched to a workload by its real owner, and a fix on a StatefulSet or DaemonSet can be checked against
its current version. NULL on existing rows and where nobody reported an owner: those are matched by the pod's name, as
before.

Downgrade drops the columns.

Revision ID: 030_workload_owner
Revises: 029_mask_stored_secrets
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "030_workload_owner"
down_revision: Union[str, None] = "029_mask_stored_secrets"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("incidents", "remediation_actions")
_COLUMNS = ("owner_kind", "owner_name")


def _existing(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table in _TABLES:
        existing = _existing(table)  # a development database may have them (app.db.database adds them at startup)
        for column in _COLUMNS:
            if column not in existing:
                op.add_column(table, sa.Column(column, sa.String(), nullable=True))


def downgrade() -> None:
    for table in _TABLES:
        existing = _existing(table)
        with op.batch_alter_table(table) as batch:
            for column in _COLUMNS:
                if column in existing:
                    batch.drop_column(column)
