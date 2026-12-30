"""Groups and roles from the identity provider (v5 item 22).

`scim_groups`: the groups an organization's identity provider sends, with the role an admin gave each one here (NULL:
none, so it decides nothing). `scim_group_members`: who is in them. `users.role_from_group`: the user's role came from a
group, so it changes with the groups and not by hand.

Existing accounts keep their role: nobody is in a group yet.

Downgrade drops all three. Everybody keeps the role they have at that moment, to be changed by hand again.

Revision ID: 038_scim_groups
Revises: 037_git_repositories
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.time_utils import UTCDateTime

revision: str = "038_scim_groups"
down_revision: Union[str, None] = "037_git_repositories"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _user_columns() -> set[str] | None:
    insp = sa.inspect(op.get_bind())
    return {c["name"] for c in insp.get_columns("users")} if insp.has_table("users") else None


def upgrade() -> None:
    # A development database may already have them (app.db.database adds them at startup).
    if not sa.inspect(op.get_bind()).has_table("scim_groups"):
        op.create_table(
            "scim_groups",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("org_id", sa.String(), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("name_key", sa.String(), nullable=False),
            sa.Column("external_id", sa.String(), nullable=True),
            sa.Column("role", sa.String(), nullable=True),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name="fk_scim_groups_org_id"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("org_id", "name_key", name="uq_scim_groups_org_name"),
        )
        op.create_index("ix_scim_groups_org_id", "scim_groups", ["org_id"])
    if not sa.inspect(op.get_bind()).has_table("scim_group_members"):
        op.create_table(
            "scim_group_members",
            sa.Column("group_id", sa.String(), nullable=False),
            sa.Column("user_id", sa.String(), nullable=False),
            sa.Column("org_id", sa.String(), nullable=False),
            sa.ForeignKeyConstraint(["group_id"], ["scim_groups.id"], name="fk_scim_group_members_group_id", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_scim_group_members_user_id", ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name="fk_scim_group_members_org_id"),
            sa.PrimaryKeyConstraint("group_id", "user_id"),
        )
        op.create_index("ix_scim_group_members_user_id", "scim_group_members", ["user_id"])
        op.create_index("ix_scim_group_members_org_id", "scim_group_members", ["org_id"])
    columns = _user_columns()
    if columns is not None and "role_from_group" not in columns:
        op.add_column("users", sa.Column("role_from_group", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    columns = _user_columns()
    if columns is not None and "role_from_group" in columns:
        # Not a batch: on SQLite that rebuilds the table, and other tables' rows point at it.
        op.drop_column("users", "role_from_group")
    for table in ("scim_group_members", "scim_groups"):
        if sa.inspect(op.get_bind()).has_table(table):
            op.drop_table(table)
