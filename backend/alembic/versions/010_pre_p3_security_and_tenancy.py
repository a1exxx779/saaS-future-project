"""Add OIDC subject binding columns, IncidentMemoryDB org_id scoping, nullable cluster_tokens.token_prefix, and audit chain uniqueness.

Revision ID: 010_pre_p3_security_and_tenancy
Revises: 009_audit_hash_chain
Create Date: 2026-12-03 14:15:00.000000

"""
from __future__ import annotations

import hashlib
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "010_pre_p3_security_and_tenancy"
down_revision: Union[str, None] = "009_audit_hash_chain"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _recompute_entry_hash(row: tuple, prev_hash: str) -> str:
    canonical = "|".join(
        [
            str(row[0] or ""),
            str(row[1] or "org-default"),
            str(row[2] or ""),
            str(row[3] or ""),
            str(row[4] or ""),
            str(row[5] or ""),
            str(row[6] or "SUCCESS"),
            str(row[7] or ""),
            str(row[8] or ""),
            str(prev_hash or "GENESIS"),
        ]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    # 1. users.oidc_issuer & users.oidc_sub
    if insp.has_table("users"):
        user_cols = {c["name"] for c in insp.get_columns("users")}
        if "oidc_issuer" not in user_cols:
            op.add_column("users", sa.Column("oidc_issuer", sa.String(), nullable=True))
        if "oidc_sub" not in user_cols:
            op.add_column("users", sa.Column("oidc_sub", sa.String(), nullable=True))
        user_indexes = {idx["name"] for idx in insp.get_indexes("users")}
        if "ix_users_oidc_sub" not in user_indexes:
            op.create_index("ix_users_oidc_sub", "users", ["oidc_sub"], unique=False)

    # 2. incident_memories.org_id + backfill from clusters.org_id
    if insp.has_table("incident_memories"):
        mem_cols = {c["name"] for c in insp.get_columns("incident_memories")}
        if "org_id" not in mem_cols:
            op.add_column(
                "incident_memories",
                sa.Column("org_id", sa.String(), nullable=True, server_default="org-default"),
            )
        mem_indexes = {idx["name"] for idx in insp.get_indexes("incident_memories")}
        if "ix_incident_memories_org_id" not in mem_indexes:
            op.create_index("ix_incident_memories_org_id", "incident_memories", ["org_id"], unique=False)
        if insp.has_table("clusters"):
            bind.execute(
                sa.text(
                    "UPDATE incident_memories "
                    "SET org_id = COALESCE("
                    "  (SELECT clusters.org_id FROM clusters "
                    "   WHERE clusters.id = incident_memories.cluster_id "
                    "     AND clusters.org_id IS NOT NULL AND clusters.org_id != ''), "
                    "  NULLIF(incident_memories.org_id, ''), "
                    "  'org-default'"
                    ") "
                    "WHERE org_id IS NULL OR org_id = '' OR (org_id = 'org-default' AND cluster_id IS NOT NULL)"
                )
            )

    # 3. Align cluster_tokens.token_prefix nullability with SQLAlchemy model (nullable=True)
    if insp.has_table("cluster_tokens"):
        ct_cols = {c["name"]: c for c in insp.get_columns("cluster_tokens")}
        if "token_prefix" in ct_cols and not ct_cols["token_prefix"].get("nullable", True):
            with op.batch_alter_table("cluster_tokens") as batch_op:
                batch_op.alter_column(
                    "token_prefix",
                    existing_type=sa.String(),
                    nullable=True,
                )

    # 4. revoked_tokens.expires_at index for fast expired-token cleanup
    if insp.has_table("revoked_tokens"):
        rt_indexes = {idx["name"] for idx in insp.get_indexes("revoked_tokens")}
        if "ix_revoked_tokens_expires_at" not in rt_indexes:
            op.create_index("ix_revoked_tokens_expires_at", "revoked_tokens", ["expires_at"], unique=False)

    # 5. audit_logs entry_hash index & unique (org_id, prev_hash) fork-prevention constraint
    if insp.has_table("audit_logs"):
        aud_indexes = {idx["name"] for idx in insp.get_indexes("audit_logs")}
        aud_uniques = {uc["name"] for uc in insp.get_unique_constraints("audit_logs") if uc.get("name")}
        if "ix_audit_logs_entry_hash" not in aud_indexes:
            op.create_index("ix_audit_logs_entry_hash", "audit_logs", ["entry_hash"], unique=False)

        if "uq_audit_org_prev_hash" not in aud_uniques and "uq_audit_org_prev_hash" not in aud_indexes:
            # Repair any legacy duplicate (org_id, prev_hash) forks before applying unique constraint
            dup_orgs = bind.execute(
                sa.text(
                    "SELECT DISTINCT org_id FROM audit_logs GROUP BY org_id, prev_hash HAVING COUNT(*) > 1"
                )
            ).fetchall()
            for (dup_org,) in dup_orgs:
                rows = bind.execute(
                    sa.text(
                        "SELECT id, org_id, actor_id, actor_email, action, target, result, ip_address, details "
                        "FROM audit_logs WHERE org_id = :org ORDER BY created_at ASC, id ASC"
                    ),
                    {"org": dup_org},
                ).fetchall()
                prev_h = "GENESIS"
                for r in rows:
                    eh = _recompute_entry_hash(r, prev_h)
                    bind.execute(
                        sa.text("UPDATE audit_logs SET prev_hash = :ph, entry_hash = :eh WHERE id = :id"),
                        {"ph": prev_h, "eh": eh, "id": r[0]},
                    )
                    prev_h = eh

            with op.batch_alter_table("audit_logs") as batch_op:
                batch_op.create_unique_constraint("uq_audit_org_prev_hash", ["org_id", "prev_hash"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if insp.has_table("audit_logs"):
        aud_uniques = {uc["name"] for uc in insp.get_unique_constraints("audit_logs") if uc.get("name")}
        if "uq_audit_org_prev_hash" in aud_uniques:
            with op.batch_alter_table("audit_logs") as batch_op:
                batch_op.drop_constraint("uq_audit_org_prev_hash", type_="unique")

    if insp.has_table("revoked_tokens"):
        rt_indexes = {idx["name"] for idx in insp.get_indexes("revoked_tokens")}
        if "ix_revoked_tokens_expires_at" in rt_indexes:
            op.drop_index("ix_revoked_tokens_expires_at", table_name="revoked_tokens")

    if insp.has_table("incident_memories"):
        mem_indexes = {idx["name"] for idx in insp.get_indexes("incident_memories")}
        if "ix_incident_memories_org_id" in mem_indexes:
            op.drop_index("ix_incident_memories_org_id", table_name="incident_memories")
        mem_cols = {c["name"] for c in insp.get_columns("incident_memories")}
        if "org_id" in mem_cols:
            with op.batch_alter_table("incident_memories") as batch_op:
                batch_op.drop_column("org_id")

    if insp.has_table("users"):
        user_indexes = {idx["name"] for idx in insp.get_indexes("users")}
        if "ix_users_oidc_sub" in user_indexes:
            op.drop_index("ix_users_oidc_sub", table_name="users")
        user_cols = {c["name"] for c in insp.get_columns("users")}
        with op.batch_alter_table("users") as batch_op:
            if "oidc_sub" in user_cols:
                batch_op.drop_column("oidc_sub")
            if "oidc_issuer" in user_cols:
                batch_op.drop_column("oidc_issuer")
