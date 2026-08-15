"""Initial database schema for ZELQORA: users, clusters, incidents, alert_configs, and remediation_actions.

Revision ID: 001_initial_schema
Revises: None
Create Date: 2026-08-15 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '001_initial_schema'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. users table
    op.create_table(
        'users',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('email', sa.String(), nullable=False),
        sa.Column('hashed_password', sa.String(), nullable=False),
        sa.Column('full_name', sa.String(), nullable=True),
        sa.Column('is_active', sa.Boolean(), default=True),
        sa.Column('created_at', sa.String(), nullable=True),
    )
    op.create_index('ix_users_id', 'users', ['id'], unique=False)
    op.create_index('ix_users_email', 'users', ['email'], unique=True)

    # 2. clusters table
    op.create_table(
        'clusters',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('owner_id', sa.String(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('provider', sa.String(), default='Azure AKS'),
        sa.Column('kubeconfig_content', sa.Text(), nullable=True),
        sa.Column('is_mock', sa.Boolean(), default=False),
        sa.Column('overall_status', sa.String(), default='Healthy'),
        sa.Column('total_nodes', sa.Integer(), default=0),
        sa.Column('ready_nodes', sa.Integer(), default=0),
        sa.Column('total_pods', sa.Integer(), default=0),
        sa.Column('problematic_pods_count', sa.Integer(), default=0),
        sa.Column('last_telemetry_pushed_at', sa.String(), nullable=True),
        sa.Column('raw_telemetry_json', sa.Text(), nullable=True),
        sa.Column('created_at', sa.String(), nullable=True),
        sa.Column('updated_at', sa.String(), nullable=True),
    )
    op.create_index('ix_clusters_id', 'clusters', ['id'], unique=False)
    op.create_index('ix_clusters_name', 'clusters', ['name'], unique=False)
    op.create_index('ix_clusters_overall_status', 'clusters', ['overall_status'], unique=False)
    op.create_index('ix_clusters_owner_id', 'clusters', ['owner_id'], unique=False)

    # 3. incidents table
    op.create_table(
        'incidents',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('cluster_id', sa.String(), sa.ForeignKey('clusters.id'), nullable=False),
        sa.Column('cluster_name', sa.String(), nullable=False),
        sa.Column('issue_type', sa.String(), nullable=False),
        sa.Column('namespace', sa.String(), nullable=True),
        sa.Column('pod_name', sa.String(), nullable=True),
        sa.Column('severity', sa.String(), default='CRITICAL'),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('status', sa.String(), default='ACTIVE'),
        sa.Column('created_at', sa.String(), nullable=True),
        sa.Column('resolved_at', sa.String(), nullable=True),
    )
    op.create_index('ix_incidents_id', 'incidents', ['id'], unique=False)
    op.create_index('ix_incidents_cluster_id', 'incidents', ['cluster_id'], unique=False)
    op.create_index('ix_incidents_status', 'incidents', ['status'], unique=False)
    op.create_index('ix_incidents_created_at', 'incidents', ['created_at'], unique=False)
    op.create_index('idx_incident_cluster_status', 'incidents', ['cluster_id', 'status'], unique=False)

    # 4. alert_configs table
    op.create_table(
        'alert_configs',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('cluster_id', sa.String(), nullable=False, unique=True),
        sa.Column('webhook_url', sa.String(), nullable=True),
        sa.Column('persona', sa.String(), default='devops_witty'),
        sa.Column('enabled', sa.Boolean(), default=True),
        sa.Column('notify_on_pod_crash', sa.Boolean(), default=True),
        sa.Column('notify_on_node_down', sa.Boolean(), default=True),
    )
    op.create_index('ix_alert_configs_id', 'alert_configs', ['id'], unique=False)
    op.create_index('ix_alert_configs_cluster_id', 'alert_configs', ['cluster_id'], unique=True)

    # 5. remediation_actions table
    op.create_table(
        'remediation_actions',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('cluster_id', sa.String(), sa.ForeignKey('clusters.id'), nullable=False),
        sa.Column('action_type', sa.String(), nullable=False),
        sa.Column('pod_name', sa.String(), nullable=False),
        sa.Column('namespace', sa.String(), default='default'),
        sa.Column('status', sa.String(), default='PENDING'),
        sa.Column('queued_at', sa.String(), nullable=True),
        sa.Column('dispatched_at', sa.String(), nullable=True),
        sa.Column('completed_at', sa.String(), nullable=True),
    )
    op.create_index('ix_remediation_actions_id', 'remediation_actions', ['id'], unique=False)
    op.create_index('ix_remediation_actions_cluster_id', 'remediation_actions', ['cluster_id'], unique=False)
    op.create_index('ix_remediation_actions_status', 'remediation_actions', ['status'], unique=False)
    op.create_index('idx_remediation_cluster_status', 'remediation_actions', ['cluster_id', 'status'], unique=False)


def downgrade() -> None:
    op.drop_table('remediation_actions')
    op.drop_table('alert_configs')
    op.drop_table('incidents')
    op.drop_table('clusters')
    op.drop_table('users')
