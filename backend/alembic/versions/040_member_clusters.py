"""Let an admin limit a member to chosen clusters (Growth item 3).

`users.cluster_ids_json` and `org_invites.cluster_ids_json` are JSON lists of cluster ids, NULL when somebody may see every
cluster of the organization, as everybody could before.

Downgrade drops the columns, and the version before this one shows every member everything. So that nobody sees more than an admin
decided, it suspends the limited members, whom an admin can let back in, and deletes their unused invites.

Revision ID: 040_member_clusters
Revises: 039_cost_facts
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "040_member_clusters"
down_revision: Union[str, None] = "039_cost_facts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMN = "cluster_ids_json"
TABLES = ("users", "org_invites")


def _exists(table: str) -> bool:
    return COLUMN in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table in TABLES:
        if not _exists(table):  # a development database may have it (app.db.database adds it at startup)
            op.add_column(table, sa.Column(COLUMN, sa.Text(), nullable=True))


def downgrade() -> None:
    if _exists("users"):
        op.execute(sa.text("UPDATE users SET is_active = false WHERE cluster_ids_json IS NOT NULL AND COALESCE(role, 'viewer') <> 'admin'"))
    if _exists("org_invites"):
        op.execute(sa.text("DELETE FROM org_invites WHERE cluster_ids_json IS NOT NULL AND used_at IS NULL"))
    for table in TABLES:
        if _exists(table):
            with op.batch_alter_table(table) as batch:
                batch.drop_column(COLUMN)
