"""Add org_settings and org_invites tables for multi-tenant isolation.

Revision ID: 005_org_invites_and_org_settings
Revises: 004_async_history_policy
Create Date: 2026-11-15 04:28:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "005_org_invites_and_org_settings"
down_revision: Union[str, None] = "004_async_history_policy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table("org_settings"):
        op.create_table(
            "org_settings",
            sa.Column("org_id", sa.String(), primary_key=True),
            sa.Column("key", sa.String(), primary_key=True),
            sa.Column("value_json", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.String(), nullable=True),
        )
        op.create_index("ix_org_settings_org_id", "org_settings", ["org_id"], unique=False)
        op.create_index("ix_org_settings_key", "org_settings", ["key"], unique=False)

    if not insp.has_table("org_invites"):
        op.create_table(
            "org_invites",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("org_id", sa.String(), nullable=False),
            sa.Column("email", sa.String(), nullable=True),
            sa.Column("role", sa.String(), nullable=False, server_default="viewer"),
            sa.Column("token_hash", sa.String(), nullable=False),
            sa.Column("created_by", sa.String(), nullable=True),
            sa.Column("expires_at", sa.String(), nullable=False),
            sa.Column("used_at", sa.String(), nullable=True),
            sa.Column("created_at", sa.String(), nullable=True),
        )
        op.create_index("ix_org_invites_id", "org_invites", ["id"], unique=False)
        op.create_index("ix_org_invites_org_id", "org_invites", ["org_id"], unique=False)
        op.create_index("ix_org_invites_email", "org_invites", ["email"], unique=False)
        op.create_index("ix_org_invites_token_hash", "org_invites", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_table("org_invites")
    op.drop_table("org_settings")
