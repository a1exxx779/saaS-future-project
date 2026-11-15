"""Add revoked_tokens table for server-side JWT revocation.

Revision ID: 006_revoked_tokens
Revises: 005_org_invites_and_org_settings
Create Date: 2026-11-15 14:55:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "006_revoked_tokens"
down_revision: Union[str, None] = "005_org_invites_and_org_settings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("revoked_tokens"):
        op.create_table(
            "revoked_tokens",
            sa.Column("jti", sa.String(), primary_key=True),
            sa.Column("expires_at", sa.String(), nullable=False),
            sa.Column("revoked_at", sa.String(), nullable=True),
        )
        op.create_index("ix_revoked_tokens_jti", "revoked_tokens", ["jti"], unique=False)


def downgrade() -> None:
    op.drop_table("revoked_tokens")
