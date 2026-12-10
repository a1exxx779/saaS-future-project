"""Signed audit chain checkpoints and an (org_id, created_at) index on audit_logs (roadmap item 17, part B).

Checking an org's audit chain re-hashed every entry, and each new entry loaded the whole log to find the newest one.
`audit_chain_checkpoints` keeps each org's latest signed anchor, so the check re-hashes only the entries added since;
`idx_audit_org_created` makes finding the newest entry, and the entries since a checkpoint, an index lookup.

Revision ID: 020_audit_chain_checkpoints
Revises: 019_partition_snapshots
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.time_utils import UTCDateTime

revision: str = "020_audit_chain_checkpoints"
down_revision: Union[str, None] = "019_partition_snapshots"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("audit_chain_checkpoints"):
        op.create_table(
            "audit_chain_checkpoints",
            sa.Column("org_id", sa.String(), nullable=False),
            sa.Column("anchor_json", sa.Text(), nullable=False),
            sa.Column("full_verified_at", UTCDateTime(), nullable=True),
            sa.Column("updated_at", UTCDateTime(), nullable=True),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name="fk_audit_chain_checkpoints_org_id"),
            sa.PrimaryKeyConstraint("org_id"),
        )
    if insp.has_table("audit_logs") and "idx_audit_org_created" not in {i["name"] for i in insp.get_indexes("audit_logs")}:
        op.create_index("idx_audit_org_created", "audit_logs", ["org_id", "created_at"], unique=False)


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("audit_logs") and "idx_audit_org_created" in {i["name"] for i in insp.get_indexes("audit_logs")}:
        op.drop_index("idx_audit_org_created", table_name="audit_logs")
    if insp.has_table("audit_chain_checkpoints"):
        op.drop_table("audit_chain_checkpoints")
