"""Invites from the server's operator to start a new organization (v5 item 24).

A table of its own and not a column of `org_invites`: a server from before this migration then refuses the invite,
instead of adding the customer to the operator's organization. `org_id` is the organization an invite started; it is
empty until then.

Downgrade drops the table: open invites stop working, and the organizations already started stay.

Revision ID: 033_new_org_invites
Revises: 032_rollback_to
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.time_utils import UTCDateTime

revision: str = "033_new_org_invites"
down_revision: Union[str, None] = "032_rollback_to"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "new_org_invites"


def _exists() -> bool:
    return sa.inspect(op.get_bind()).has_table(_TABLE)


def upgrade() -> None:
    if _exists():  # a development database may have it
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("org_id", sa.String(), nullable=True),
        sa.Column("org_name", sa.String(), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column("email_token_hash", sa.String(), nullable=True),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("expires_at", UTCDateTime(), nullable=False),
        sa.Column("used_at", UTCDateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name="fk_new_org_invites_org_id"),
    )
    op.create_index("ix_new_org_invites_org_id", _TABLE, ["org_id"])
    op.create_index("ix_new_org_invites_email", _TABLE, ["email"])
    op.create_index("ix_new_org_invites_token_hash", _TABLE, ["token_hash"], unique=True)
    op.create_index("ix_new_org_invites_email_token_hash", _TABLE, ["email_token_hash"], unique=True)


def downgrade() -> None:
    if _exists():
        op.drop_table(_TABLE)
