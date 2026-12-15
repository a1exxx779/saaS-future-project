"""Exports of the audit log to an organization's security tools (roadmap item 22, part A).

`audit_exports`: one row per receiver (a Splunk HTTP Event Collector or a signed webhook), with its settings, the last
audit entry it accepted (`cursor_hash`) and how the last attempts went. The URL and the secret are encrypted.

Downgrade drops the table: the exports and their place in the log are lost.

Revision ID: 024_audit_exports
Revises: 023_runbook_triggers
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.time_utils import UTCDateTime

revision: str = "024_audit_exports"
down_revision: Union[str, None] = "023_runbook_triggers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("audit_exports"):
        return
    op.create_table(
        "audit_exports",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("org_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("url_enc", sa.Text(), nullable=False),
        sa.Column("url_hint", sa.String(), nullable=False),
        sa.Column("secret_enc", sa.Text(), nullable=False),
        sa.Column("splunk_index", sa.String(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("cursor_hash", sa.String(), nullable=False),
        sa.Column("cursor_at", UTCDateTime(), nullable=True),
        sa.Column("last_attempt_at", UTCDateTime(), nullable=True),
        sa.Column("last_success_at", UTCDateTime(), nullable=True),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name="fk_audit_exports_org_id"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_exports_org_id", "audit_exports", ["org_id"])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("audit_exports"):
        op.drop_table("audit_exports")
