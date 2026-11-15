"""Add integration_configs table for per-integration webhook tokens and signing secrets.

Revision ID: 007_integration_configs
Revises: 006_revoked_tokens
Create Date: 2026-11-15 15:42:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "007_integration_configs"
down_revision: Union[str, None] = "006_revoked_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("integration_configs"):
        op.create_table(
            "integration_configs",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("org_id", sa.String(), nullable=False),
            sa.Column("provider", sa.String(), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("token_hash", sa.String(), nullable=False),
            sa.Column("signing_secret_enc", sa.Text(), nullable=True),
            sa.Column("created_by", sa.String(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=True, server_default=sa.text("true")),
            sa.Column("created_at", sa.String(), nullable=True),
            sa.Column("last_used_at", sa.String(), nullable=True),
        )
        op.create_index("ix_integration_configs_id", "integration_configs", ["id"], unique=False)
        op.create_index("ix_integration_configs_org_id", "integration_configs", ["org_id"], unique=False)
        op.create_index("ix_integration_configs_provider", "integration_configs", ["provider"], unique=False)
        op.create_index("ix_integration_configs_token_hash", "integration_configs", ["token_hash"], unique=True)


def downgrade() -> None:
    op.drop_table("integration_configs")
