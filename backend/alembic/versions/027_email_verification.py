"""Email confirmation at sign-up, and emailed invites (roadmap item 31).

`pending_signups`: sign-ups whose email address isn't confirmed yet. The account and its organization are created when
the link in the email is used, so an unconfirmed sign-up never holds an address. Every account in `users` counts as
confirmed.
`org_invites.email_token_hash`: the token in the link ZELQORA emailed, which only that mailbox has seen. The token shown to
the admin stays in `token_hash`.

Downgrade drops both: unconfirmed sign-ups are lost (people sign up again) and emailed invite links stop working.

Revision ID: 027_email_verification
Revises: 026_scim_provisioning
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.time_utils import UTCDateTime

revision: str = "027_email_verification"
down_revision: Union[str, None] = "026_scim_provisioning"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INVITE_INDEX = "ix_org_invites_email_token_hash"


def _invite_columns() -> set[str] | None:
    insp = sa.inspect(op.get_bind())
    return {c["name"] for c in insp.get_columns("org_invites")} if insp.has_table("org_invites") else None


def upgrade() -> None:
    # A development database may already have both (app.db.database adds them at startup).
    if not sa.inspect(op.get_bind()).has_table("pending_signups"):
        op.create_table(
            "pending_signups",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("email", sa.String(), nullable=False),
            sa.Column("hashed_password", sa.String(), nullable=False),
            sa.Column("full_name", sa.String(), nullable=True),
            sa.Column("invite_id", sa.String(), nullable=True),
            sa.Column("token_hash", sa.String(), nullable=False),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("expires_at", UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_pending_signups_email", "pending_signups", ["email"])
        op.create_index("ix_pending_signups_token_hash", "pending_signups", ["token_hash"], unique=True)
        op.create_index("ix_pending_signups_expires_at", "pending_signups", ["expires_at"])
    columns = _invite_columns()
    if columns is not None and "email_token_hash" not in columns:
        op.add_column("org_invites", sa.Column("email_token_hash", sa.String(), nullable=True))
        op.create_index(_INVITE_INDEX, "org_invites", ["email_token_hash"], unique=True)


def downgrade() -> None:
    columns = _invite_columns()
    if columns is not None and "email_token_hash" in columns:
        op.drop_index(_INVITE_INDEX, table_name="org_invites")
        op.drop_column("org_invites", "email_token_hash")
    if sa.inspect(op.get_bind()).has_table("pending_signups"):
        op.drop_table("pending_signups")
