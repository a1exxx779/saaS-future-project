"""Teams: a named group of members with a role and its clusters (Growth item 3, part B).

`teams` and `team_members`: the teams an admin makes here. `scim_groups.cluster_ids_json`: the clusters a group of the identity
provider gives its role for, NULL for all, as before. `users.team_access_json`: what somebody's teams give, when one of them chose
clusters. Nobody's access changes: there are no teams yet, and every group is for all clusters.

Downgrade drops all of it, and the version before this one doesn't know that access. So that nobody sees or changes more than an
admin decided, it suspends the members whose teams chose clusters, whom an admin can let back in. Everybody else keeps the role
they have, which is changed by hand again unless a group of the identity provider gives it.

Revision ID: 041_teams
Revises: 040_member_clusters
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.time_utils import UTCDateTime

revision: str = "041_teams"
down_revision: Union[str, None] = "040_member_clusters"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (("users", "team_access_json"), ("scim_groups", "cluster_ids_json"))


def _has(table: str, column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # A development database may already have them (app.db.database adds them at startup).
    if not sa.inspect(op.get_bind()).has_table("teams"):
        op.create_table(
            "teams",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("org_id", sa.String(), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("name_key", sa.String(), nullable=False),
            sa.Column("role", sa.String(), nullable=False),
            sa.Column("cluster_ids_json", sa.Text(), nullable=True),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name="fk_teams_org_id"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("org_id", "name_key", name="uq_teams_org_name"),
        )
        op.create_index("ix_teams_org_id", "teams", ["org_id"])
    if not sa.inspect(op.get_bind()).has_table("team_members"):
        op.create_table(
            "team_members",
            sa.Column("team_id", sa.String(), nullable=False),
            sa.Column("user_id", sa.String(), nullable=False),
            sa.Column("org_id", sa.String(), nullable=False),
            sa.ForeignKeyConstraint(["team_id"], ["teams.id"], name="fk_team_members_team_id", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_team_members_user_id", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name="fk_team_members_org_id"),
            sa.PrimaryKeyConstraint("team_id", "user_id"),
        )
        op.create_index("ix_team_members_user_id", "team_members", ["user_id"])
        op.create_index("ix_team_members_org_id", "team_members", ["org_id"])
    for table, column in COLUMNS:
        if not _has(table, column):
            op.add_column(table, sa.Column(column, sa.Text(), nullable=True))


def downgrade() -> None:
    op.execute(sa.text("UPDATE users SET is_active = false WHERE team_access_json IS NOT NULL AND COALESCE(role, 'viewer') <> 'admin'"))
    op.execute(sa.text(
        "UPDATE users SET role_from_group = false WHERE role_from_group AND NOT EXISTS (SELECT 1 FROM scim_group_members m "
        "JOIN scim_groups g ON g.id = m.group_id WHERE m.user_id = users.id AND g.role IS NOT NULL)"
    ))
    for table, column in COLUMNS:
        op.drop_column(table, column)  # not a batch: on SQLite that rebuilds the table, and other tables' rows point at it
    for table in ("team_members", "teams"):
        op.drop_table(table)
