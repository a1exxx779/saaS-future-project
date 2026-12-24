"""End an account's sessions when its password changes (roadmap item 31, part B).

`users.session_version`: every token of a session carries it, and raising it ends the sessions started before. Sessions from
before this migration carry none and count as version 0, so nobody is signed out by it.

Downgrade drops it: sessions ended by a new password work again until they expire (an hour; 7 days for refresh tokens).

Revision ID: 028_session_version
Revises: 027_email_verification
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "028_session_version"
down_revision: Union[str, None] = "027_email_verification"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _user_columns() -> set[str] | None:
    insp = sa.inspect(op.get_bind())
    return {c["name"] for c in insp.get_columns("users")} if insp.has_table("users") else None


def upgrade() -> None:
    # A development database may already have it (app.db.database adds it at startup).
    columns = _user_columns()
    if columns is not None and "session_version" not in columns:
        op.add_column("users", sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    columns = _user_columns()
    if columns is not None and "session_version" in columns:
        op.drop_column("users", "session_version")
