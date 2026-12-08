"""Enforce append-only audit_logs at the database level with triggers.

Revision ID: 011_audit_append_only_triggers
Revises: 010_pre_p3_security_and_tenancy
Create Date: 2026-12-08 12:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.db.audit_guard import drop_audit_append_only_guards, install_audit_append_only_guards

revision: str = "011_audit_append_only_triggers"
down_revision: Union[str, None] = "010_pre_p3_security_and_tenancy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    # Same has_table guard style as 003; a table created later by create_all gets the triggers via after_create.
    if sa.inspect(bind).has_table("audit_logs"):
        install_audit_append_only_guards(bind)


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("audit_logs"):
        drop_audit_append_only_guards(bind)
