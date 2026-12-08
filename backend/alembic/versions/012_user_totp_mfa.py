"""Add TOTP MFA columns to users.

Revision ID: 012_user_totp_mfa
Revises: 011_audit_append_only_triggers
Create Date: 2026-12-08 21:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "012_user_totp_mfa"
down_revision: Union[str, None] = "011_audit_append_only_triggers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = (
    ("mfa_enabled", lambda: sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.false())),
    ("mfa_secret_enc", lambda: sa.Column("mfa_secret_enc", sa.String(), nullable=True)),
    ("mfa_pending_secret_enc", lambda: sa.Column("mfa_pending_secret_enc", sa.String(), nullable=True)),
    ("mfa_recovery_hashes", lambda: sa.Column("mfa_recovery_hashes", sa.Text(), nullable=True)),
    ("mfa_last_step", lambda: sa.Column("mfa_last_step", sa.Integer(), nullable=True)),
)


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("users"):
        return
    existing = {c["name"] for c in insp.get_columns("users")}
    for name, make in _COLUMNS:
        if name not in existing:
            op.add_column("users", make())


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("users"):
        return
    existing = {c["name"] for c in insp.get_columns("users")}
    with op.batch_alter_table("users") as batch:
        for name, _ in reversed(_COLUMNS):
            if name in existing:
                batch.drop_column(name)
