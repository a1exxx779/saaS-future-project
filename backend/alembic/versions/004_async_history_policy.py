"""Add telemetry_snapshots, incident_events, remediation_policies, and approval/rollback columns.

Revision ID: 004_async_history_policy
Revises: 003_rbac_audit_schema
Create Date: 2026-11-14 23:35:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "004_async_history_policy"
down_revision: Union[str, None] = "003_rbac_audit_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    # 1. Extend remediation_actions with approval, dynamic scaling, and rollback tracking
    existing_rem_cols = {c["name"] for c in insp.get_columns("remediation_actions")}
    with op.batch_alter_table("remediation_actions") as batch_op:
        if "proposed_command" not in existing_rem_cols:
            batch_op.add_column(sa.Column("proposed_command", sa.Text(), nullable=True))
        if "reason" not in existing_rem_cols:
            batch_op.add_column(sa.Column("reason", sa.Text(), nullable=True))
        if "target_memory_limit" not in existing_rem_cols:
            batch_op.add_column(sa.Column("target_memory_limit", sa.String(), nullable=True))
        if "approved_by" not in existing_rem_cols:
            batch_op.add_column(sa.Column("approved_by", sa.String(), nullable=True))
        if "approved_at" not in existing_rem_cols:
            batch_op.add_column(sa.Column("approved_at", sa.String(), nullable=True))
        if "verification_details" not in existing_rem_cols:
            batch_op.add_column(sa.Column("verification_details", sa.Text(), nullable=True))
        if "rolled_back" not in existing_rem_cols:
            batch_op.add_column(sa.Column("rolled_back", sa.Boolean(), server_default=sa.false(), nullable=True))

    # 2. telemetry_snapshots
    if not insp.has_table("telemetry_snapshots"):
        op.create_table(
            "telemetry_snapshots",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("cluster_id", sa.String(), sa.ForeignKey("clusters.id"), nullable=False),
            sa.Column("org_id", sa.String(), nullable=True, server_default="org-default"),
            sa.Column("ts", sa.String(), nullable=False),
            sa.Column("nodes", sa.Integer(), server_default="0"),
            sa.Column("pods_total", sa.Integer(), server_default="0"),
            sa.Column("issues_count", sa.Integer(), server_default="0"),
            sa.Column("cpu_used", sa.Float(), server_default="0.0"),
            sa.Column("mem_used", sa.Float(), server_default="0.0"),
        )
        op.create_index("ix_telemetry_snapshots_id", "telemetry_snapshots", ["id"], unique=False)
        op.create_index("ix_telemetry_snapshots_cluster_id", "telemetry_snapshots", ["cluster_id"], unique=False)
        op.create_index("ix_telemetry_snapshots_org_id", "telemetry_snapshots", ["org_id"], unique=False)
        op.create_index("ix_telemetry_snapshots_ts", "telemetry_snapshots", ["ts"], unique=False)
        op.create_index("idx_telemetry_snap_cluster_ts", "telemetry_snapshots", ["cluster_id", "ts"], unique=False)

    # 3. incident_events
    if not insp.has_table("incident_events"):
        op.create_table(
            "incident_events",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("incident_id", sa.String(), sa.ForeignKey("incidents.id"), nullable=True),
            sa.Column("cluster_id", sa.String(), sa.ForeignKey("clusters.id"), nullable=False),
            sa.Column("org_id", sa.String(), nullable=True, server_default="org-default"),
            sa.Column("pod_name", sa.String(), nullable=True),
            sa.Column("namespace", sa.String(), server_default="default"),
            sa.Column("event_type", sa.String(), nullable=False),
            sa.Column("details", sa.Text(), nullable=True),
            sa.Column("ts", sa.String(), nullable=False),
        )
        op.create_index("ix_incident_events_id", "incident_events", ["id"], unique=False)
        op.create_index("ix_incident_events_incident_id", "incident_events", ["incident_id"], unique=False)
        op.create_index("ix_incident_events_cluster_id", "incident_events", ["cluster_id"], unique=False)
        op.create_index("ix_incident_events_org_id", "incident_events", ["org_id"], unique=False)
        op.create_index("ix_incident_events_pod_name", "incident_events", ["pod_name"], unique=False)
        op.create_index("ix_incident_events_event_type", "incident_events", ["event_type"], unique=False)
        op.create_index("ix_incident_events_ts", "incident_events", ["ts"], unique=False)

    # 4. remediation_policies
    if not insp.has_table("remediation_policies"):
        op.create_table(
            "remediation_policies",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("cluster_id", sa.String(), sa.ForeignKey("clusters.id"), nullable=False),
            sa.Column("org_id", sa.String(), nullable=True, server_default="org-default"),
            sa.Column("mode", sa.String(), nullable=False, server_default="auto"),
            sa.Column(
                "allowed_actions_json",
                sa.Text(),
                nullable=False,
                server_default='["restart","scale_memory","rollback","delete","clear_finalizers","coredns_reload"]',
            ),
            sa.Column("allowed_namespaces_json", sa.Text(), nullable=False, server_default='["*"]'),
            sa.Column("max_actions_per_hour", sa.Integer(), nullable=False, server_default="6"),
            sa.Column("updated_at", sa.String(), nullable=True),
        )
        op.create_index("ix_remediation_policies_id", "remediation_policies", ["id"], unique=False)
        op.create_index("ix_remediation_policies_cluster_id", "remediation_policies", ["cluster_id"], unique=True)
        op.create_index("ix_remediation_policies_org_id", "remediation_policies", ["org_id"], unique=False)


def downgrade() -> None:
    op.drop_table("remediation_policies")
    op.drop_table("incident_events")
    op.drop_table("telemetry_snapshots")
    with op.batch_alter_table("remediation_actions") as batch_op:
        for col in [
            "rolled_back",
            "verification_details",
            "approved_at",
            "approved_by",
            "target_memory_limit",
            "reason",
            "proposed_command",
        ]:
            batch_op.drop_column(col)
