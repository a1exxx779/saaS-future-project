"""Add cluster_tokens table for dynamic agent token registry.

Revision ID: 002_cluster_tokens
Revises: 001_initial_schema
Create Date: 2026-08-15 13:20:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002_cluster_tokens"
down_revision: Union[str, None] = "001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "cluster_tokens",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("cluster_id", sa.String(), sa.ForeignKey("clusters.id"), nullable=False),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column("token_prefix", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=True),
        sa.Column("last_used_at", sa.String(), nullable=True),
        sa.Column("is_revoked", sa.Boolean(), default=False),
    )
    op.create_index("ix_cluster_tokens_id", "cluster_tokens", ["id"], unique=False)
    op.create_index("ix_cluster_tokens_cluster_id", "cluster_tokens", ["cluster_id"], unique=True)
    op.create_index("ix_cluster_tokens_token_hash", "cluster_tokens", ["token_hash"], unique=False)


def downgrade() -> None:
    op.drop_table("cluster_tokens")
