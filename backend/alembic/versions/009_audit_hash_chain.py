"""Add prev_hash and entry_hash columns to audit_logs and backfill per-org SHA-256 hash chain.

Revision ID: 009_audit_hash_chain
Revises: 008_datetime_utc_columns
Create Date: 2026-11-23 03:10:00.000000

"""
from __future__ import annotations

import hashlib
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "009_audit_hash_chain"
down_revision: Union[str, None] = "008_datetime_utc_columns"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _compute_hash(
    *,
    entry_id: str,
    org_id: str,
    actor_id: str | None,
    actor_email: str | None,
    action: str,
    target: str | None,
    result: str,
    ip_address: str | None,
    details: str | None,
    prev_hash: str,
) -> str:
    canonical = "|".join(
        [
            str(entry_id or ""),
            str(org_id or "org-default"),
            str(actor_id or ""),
            str(actor_email or ""),
            str(action or ""),
            str(target or ""),
            str(result or "SUCCESS"),
            str(ip_address or ""),
            str(details or ""),
            str(prev_hash or "GENESIS"),
        ]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("audit_logs"):
        return

    existing_cols = {c["name"] for c in insp.get_columns("audit_logs")}
    if "prev_hash" not in existing_cols:
        op.add_column(
            "audit_logs",
            sa.Column("prev_hash", sa.String(), nullable=False, server_default="GENESIS"),
        )
    if "entry_hash" not in existing_cols:
        op.add_column(
            "audit_logs",
            sa.Column("entry_hash", sa.String(), nullable=True),
        )
        existing_indexes = {idx["name"] for idx in insp.get_indexes("audit_logs")}
        if "ix_audit_logs_entry_hash" not in existing_indexes:
            op.create_index("ix_audit_logs_entry_hash", "audit_logs", ["entry_hash"], unique=False)

    # Backfill existing rows per org_id in chronological order
    rows = bind.execute(
        sa.text(
            "SELECT id, org_id, actor_id, actor_email, action, target, result, ip_address, details "
            "FROM audit_logs ORDER BY created_at ASC, id ASC"
        )
    ).fetchall()

    prev_by_org: dict[str, str] = {}
    for row in rows:
        r_id = row[0]
        r_org = row[1] or "org-default"
        prev_h = prev_by_org.get(r_org, "GENESIS")
        entry_h = _compute_hash(
            entry_id=r_id,
            org_id=r_org,
            actor_id=row[2],
            actor_email=row[3],
            action=row[4],
            target=row[5],
            result=row[6] or "SUCCESS",
            ip_address=row[7],
            details=row[8],
            prev_hash=prev_h,
        )
        bind.execute(
            sa.text("UPDATE audit_logs SET prev_hash = :ph, entry_hash = :eh WHERE id = :id"),
            {"ph": prev_h, "eh": entry_h, "id": r_id},
        )
        prev_by_org[r_org] = entry_h


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("audit_logs"):
        return

    existing_indexes = {idx["name"] for idx in insp.get_indexes("audit_logs")}
    if "ix_audit_logs_entry_hash" in existing_indexes:
        op.drop_index("ix_audit_logs_entry_hash", table_name="audit_logs")

    existing_cols = {c["name"] for c in insp.get_columns("audit_logs")}
    with op.batch_alter_table("audit_logs") as batch_op:
        if "entry_hash" in existing_cols:
            batch_op.drop_column("entry_hash")
        if "prev_hash" in existing_cols:
            batch_op.drop_column("prev_hash")
