"""SCIM user provisioning (roadmap item 22, part D).

`scim_tokens`: the bearer tokens an organization's identity provider calls the SCIM API with, stored as SHA-256 hashes.
`users.scim_external_id`: the identity provider's own id for a user, which it may look the user up by.

Downgrade drops both: identity providers lose access until new tokens are made, and match users by email again.

Revision ID: 026_scim_provisioning
Revises: 025_organization_plans
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.time_utils import UTCDateTime

revision: str = "026_scim_provisioning"
down_revision: Union[str, None] = "025_organization_plans"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _user_columns() -> set[str] | None:
    insp = sa.inspect(op.get_bind())
    return {c["name"] for c in insp.get_columns("users")} if insp.has_table("users") else None


def upgrade() -> None:
    # A development database may already have both (app.db.database adds them at startup).
    if not sa.inspect(op.get_bind()).has_table("scim_tokens"):
        op.create_table(
            "scim_tokens",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("org_id", sa.String(), nullable=False),
            sa.Column("token_hash", sa.String(), nullable=False),
            sa.Column("token_hint", sa.String(), nullable=False),
            sa.Column("created_by", sa.String(), nullable=True),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("last_used_at", UTCDateTime(), nullable=True),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name="fk_scim_tokens_org_id"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_scim_tokens_org_id", "scim_tokens", ["org_id"])
        op.create_index("ix_scim_tokens_token_hash", "scim_tokens", ["token_hash"], unique=True)
    columns = _user_columns()
    if columns is not None and "scim_external_id" not in columns:
        op.add_column("users", sa.Column("scim_external_id", sa.String(), nullable=True))


def downgrade() -> None:
    columns = _user_columns()
    if columns is not None and "scim_external_id" in columns:
        # Not a batch: on SQLite that rebuilds the table, and other tables' rows point at it.
        op.drop_column("users", "scim_external_id")
    if sa.inspect(op.get_bind()).has_table("scim_tokens"):
        op.drop_table("scim_tokens")
