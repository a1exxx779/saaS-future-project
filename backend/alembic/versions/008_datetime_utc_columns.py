"""Convert legacy string timestamp columns to timezone-aware DateTime(timezone=True).

Revision ID: 008_datetime_utc_columns
Revises: 007_integration_configs
Create Date: 2026-11-15 16:45:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "008_datetime_utc_columns"
down_revision: Union[str, None] = "007_integration_configs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table_name, column_name, nullable)
_TIMESTAMP_COLUMNS: list[tuple[str, str, bool]] = [
    ("users", "created_at", True),
    ("clusters", "last_telemetry_pushed_at", True),
    ("clusters", "created_at", True),
    ("clusters", "updated_at", True),
    ("incidents", "created_at", True),
    ("incidents", "resolved_at", True),
    ("remediation_actions", "approved_at", True),
    ("remediation_actions", "queued_at", True),
    ("remediation_actions", "dispatched_at", True),
    ("remediation_actions", "completed_at", True),
    ("telemetry_snapshots", "ts", False),
    ("incident_events", "ts", False),
    ("remediation_policies", "updated_at", True),
    ("cluster_tokens", "created_at", True),
    ("cluster_tokens", "last_used_at", True),
    ("incident_memories", "last_applied_at", True),
    ("system_settings", "updated_at", True),
    ("org_settings", "updated_at", True),
    ("org_invites", "expires_at", False),
    ("org_invites", "used_at", True),
    ("org_invites", "created_at", True),
    ("revoked_tokens", "expires_at", False),
    ("revoked_tokens", "revoked_at", True),
    ("integration_configs", "created_at", True),
    ("integration_configs", "last_used_at", True),
    ("audit_logs", "created_at", True),
]


def _pg_using_expr(col: str) -> str:
    return (
        f"CASE "
        f"WHEN {col} IS NULL OR btrim({col}) = '' THEN NULL "
        f"WHEN {col} LIKE '% UTC' THEN replace({col}, ' UTC', '')::timestamp AT TIME ZONE 'UTC' "
        f"ELSE {col}::timestamptz "
        f"END"
    )


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    dialect = bind.dialect.name

    for table, col, nullable in _TIMESTAMP_COLUMNS:
        if not insp.has_table(table):
            continue
        existing_cols = {c["name"] for c in insp.get_columns(table)}
        if col not in existing_cols:
            continue

        if dialect == "postgresql":
            op.execute(
                sa.text(
                    f'ALTER TABLE "{table}" ALTER COLUMN "{col}" '
                    f"TYPE TIMESTAMP WITH TIME ZONE USING {_pg_using_expr(col)}"
                )
            )
        else:
            # SQLite stores DateTime as ISO-8601 TEXT; batch_alter_table CAST(... AS DATETIME)
            # would coerce '2026-...' to integer 2026 due to SQLite NUMERIC affinity.
            # Normalize legacy 'YYYY-MM-DD HH:MM:SS UTC' strings in place for UTCDateTime.
            op.execute(
                sa.text(
                    f"UPDATE \"{table}\" SET \"{col}\" = replace(\"{col}\", ' UTC', '+00:00') "
                    f"WHERE \"{col}\" LIKE '% UTC'"
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    dialect = bind.dialect.name

    for table, col, nullable in reversed(_TIMESTAMP_COLUMNS):
        if not insp.has_table(table):
            continue
        existing_cols = {c["name"] for c in insp.get_columns(table)}
        if col not in existing_cols:
            continue

        if dialect == "postgresql":
            op.execute(
                sa.text(
                    f'ALTER TABLE "{table}" ALTER COLUMN "{col}" '
                    f"TYPE VARCHAR USING to_char(\"{col}\" AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')"
                )
            )
