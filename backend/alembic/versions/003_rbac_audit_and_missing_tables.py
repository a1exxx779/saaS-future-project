"""Add RBAC/multi-tenancy columns, audit_logs, system_settings, incident_memories, and connection_mode.

Revision ID: 003_rbac_audit_and_missing_tables
Revises: 002_cluster_tokens
Create Date: 2026-11-14 22:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003_rbac_audit_and_missing_tables"
down_revision: Union[str, None] = "002_cluster_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    # 1. Users: org_id & role
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("org_id", sa.String(), nullable=False, server_default="org-default"))
        batch_op.add_column(sa.Column("role", sa.String(), nullable=False, server_default="admin"))
    op.create_index("ix_users_org_id", "users", ["org_id"], unique=False)

    # 2. Clusters: org_id & connection_mode
    with op.batch_alter_table("clusters") as batch_op:
        batch_op.add_column(sa.Column("org_id", sa.String(), nullable=True, server_default="org-default"))
        batch_op.add_column(sa.Column("connection_mode", sa.String(), nullable=True, server_default="direct"))
    op.create_index("ix_clusters_org_id", "clusters", ["org_id"], unique=False)

    # 3. Incidents: org_id
    with op.batch_alter_table("incidents") as batch_op:
        batch_op.add_column(sa.Column("org_id", sa.String(), nullable=True, server_default="org-default"))
    op.create_index("ix_incidents_org_id", "incidents", ["org_id"], unique=False)

    # 4. Remediation actions: org_id
    with op.batch_alter_table("remediation_actions") as batch_op:
        batch_op.add_column(sa.Column("org_id", sa.String(), nullable=True, server_default="org-default"))
    op.create_index("ix_remediation_actions_org_id", "remediation_actions", ["org_id"], unique=False)

    # 5. incident_memories table
    if not insp.has_table("incident_memories"):
        op.create_table(
            "incident_memories",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("cluster_id", sa.String(), nullable=True),
            sa.Column("error_signature", sa.String(), nullable=False),
            sa.Column("pod_name", sa.String(), nullable=True),
            sa.Column("namespace", sa.String(), server_default="default"),
            sa.Column("root_cause", sa.Text(), nullable=False),
            sa.Column("suggested_action", sa.String(), nullable=False),
            sa.Column("kubectl_fix_cmd", sa.Text(), nullable=False),
            sa.Column("success_count", sa.Integer(), server_default="1"),
            sa.Column("fail_count", sa.Integer(), server_default="0"),
            sa.Column("confidence_score", sa.Integer(), server_default="95"),
            sa.Column("learned_insights", sa.Text(), nullable=True),
            sa.Column("last_applied_at", sa.String(), nullable=True),
        )
        op.create_index("ix_incident_memories_id", "incident_memories", ["id"], unique=False)
        op.create_index("ix_incident_memories_cluster_id", "incident_memories", ["cluster_id"], unique=False)
        op.create_index("ix_incident_memories_error_signature", "incident_memories", ["error_signature"], unique=False)

    # 6. system_settings table
    if not insp.has_table("system_settings"):
        op.create_table(
            "system_settings",
            sa.Column("key", sa.String(), primary_key=True),
            sa.Column("value_json", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.String(), nullable=True),
        )
        op.create_index("ix_system_settings_key", "system_settings", ["key"], unique=False)

    # 7. audit_logs table
    if not insp.has_table("audit_logs"):
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("org_id", sa.String(), nullable=False, server_default="org-default"),
            sa.Column("actor_id", sa.String(), nullable=True),
            sa.Column("actor_email", sa.String(), nullable=True),
            sa.Column("action", sa.String(), nullable=False),
            sa.Column("target", sa.String(), nullable=True),
            sa.Column("result", sa.String(), nullable=False, server_default="SUCCESS"),
            sa.Column("ip_address", sa.String(), nullable=True),
            sa.Column("details", sa.Text(), nullable=True),
            sa.Column("created_at", sa.String(), nullable=True),
        )
        op.create_index("ix_audit_logs_id", "audit_logs", ["id"], unique=False)
        op.create_index("ix_audit_logs_org_id", "audit_logs", ["org_id"], unique=False)
        op.create_index("ix_audit_logs_actor_id", "audit_logs", ["actor_id"], unique=False)
        op.create_index("ix_audit_logs_action", "audit_logs", ["action"], unique=False)
        op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("system_settings")
    op.drop_table("incident_memories")

    op.drop_index("ix_remediation_actions_org_id", table_name="remediation_actions")
    with op.batch_alter_table("remediation_actions") as batch_op:
        batch_op.drop_column("org_id")

    op.drop_index("ix_incidents_org_id", table_name="incidents")
    with op.batch_alter_table("incidents") as batch_op:
        batch_op.drop_column("org_id")

    op.drop_index("ix_clusters_org_id", table_name="clusters")
    with op.batch_alter_table("clusters") as batch_op:
        batch_op.drop_column("connection_mode")
        batch_op.drop_column("org_id")

    op.drop_index("ix_users_org_id", table_name="users")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("role")
        batch_op.drop_column("org_id")
