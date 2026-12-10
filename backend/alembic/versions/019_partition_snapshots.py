"""Partition telemetry_snapshots by day on PostgreSQL (roadmap item 17, part A).

On the hosted service every customer's history grows in our database: one snapshot row per cluster per push, removed
after 7 days by DELETEs of millions of rows. On PostgreSQL the table becomes range-partitioned by `ts`, one partition
per UTC day plus a default partition, so retention drops whole days (app/db/snapshot_partitions.py). The primary key
becomes (id, ts): PostgreSQL requires the partition key in it.

The table is rebuilt: renamed, recreated as a partitioned table, the rows copied over, the old table dropped. Pushes
wait on the table's lock while the rows are copied; with 7 days kept that is at most a week of snapshots.

SQLite has no partitions: nothing changes there.

Revision ID: 019_partition_snapshots
Revises: 018_remediation_target_revision
"""

from __future__ import annotations

from datetime import timedelta
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.db.snapshot_partitions import (
    DAYS_AHEAD,
    create_day_partition_sql,
    create_default_partition_sql,
    is_partitioned,
    utc_today,
)

revision: str = "019_partition_snapshots"
down_revision: Union[str, None] = "018_remediation_target_revision"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = "id, cluster_id, org_id, ts, nodes, pods_total, issues_count, cpu_used, mem_used"
# Days before today that get their own partition when the rows are copied; older rows go to the default partition,
# which the retention purge empties row by row.
COPY_DAYS_BACK = 31

INDEXES = (
    ("ix_telemetry_snapshots_id", "id"),
    ("ix_telemetry_snapshots_cluster_id", "cluster_id"),
    ("ix_telemetry_snapshots_org_id", "org_id"),
    ("ix_telemetry_snapshots_ts", "ts"),
    ("idx_telemetry_snap_cluster_ts", "cluster_id, ts"),
)


def _table_sql(name: str, primary_key: str, partitioned: bool) -> str:
    return (
        f"CREATE TABLE {name} ("
        "id VARCHAR NOT NULL, "
        "cluster_id VARCHAR NOT NULL, "
        "org_id VARCHAR NOT NULL, "
        "ts TIMESTAMP WITH TIME ZONE NOT NULL, "
        "nodes INTEGER, "
        "pods_total INTEGER, "
        "issues_count INTEGER, "
        "cpu_used DOUBLE PRECISION, "
        "mem_used DOUBLE PRECISION, "
        f"CONSTRAINT telemetry_snapshots_pkey PRIMARY KEY ({primary_key}), "
        "CONSTRAINT telemetry_snapshots_cluster_id_fkey FOREIGN KEY (cluster_id) REFERENCES clusters (id), "
        "CONSTRAINT fk_telemetry_snapshots_org_id FOREIGN KEY (org_id) REFERENCES organizations (id)"
        ")" + (" PARTITION BY RANGE (ts)" if partitioned else "")
    )


def _create_indexes(bind) -> None:
    for index_name, columns in INDEXES:
        bind.execute(sa.text(f"CREATE INDEX {index_name} ON telemetry_snapshots ({columns})"))


def _drop_indexes(bind) -> None:
    for index_name, _columns in INDEXES:
        bind.execute(sa.text(f"DROP INDEX IF EXISTS {index_name}"))


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    if not sa.inspect(bind).has_table("telemetry_snapshots") or is_partitioned(bind):
        return

    # Free the names the new table takes: index names are global in a schema, the primary key is an index.
    bind.execute(sa.text("ALTER TABLE telemetry_snapshots RENAME TO telemetry_snapshots_unpartitioned"))
    bind.execute(
        sa.text(
            "ALTER TABLE telemetry_snapshots_unpartitioned "
            "RENAME CONSTRAINT telemetry_snapshots_pkey TO telemetry_snapshots_unpartitioned_pkey"
        )
    )
    _drop_indexes(bind)

    bind.execute(sa.text(_table_sql("telemetry_snapshots", "id, ts", partitioned=True)))
    _create_indexes(bind)
    bind.execute(sa.text(create_default_partition_sql()))

    today = utc_today()
    days = {today + timedelta(days=n) for n in range(DAYS_AHEAD + 1)}
    rows = bind.execute(
        sa.text(
            "SELECT DISTINCT (ts AT TIME ZONE 'UTC')::date FROM telemetry_snapshots_unpartitioned "
            "WHERE ts >= :since"
        ),
        {"since": today - timedelta(days=COPY_DAYS_BACK)},
    )
    days.update(r[0] for r in rows if r[0] is not None)
    for day in sorted(days):
        bind.execute(sa.text(create_day_partition_sql(day)))

    bind.execute(
        sa.text(f"INSERT INTO telemetry_snapshots ({COLUMNS}) SELECT {COLUMNS} FROM telemetry_snapshots_unpartitioned")
    )
    bind.execute(sa.text("DROP TABLE telemetry_snapshots_unpartitioned"))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql" or not is_partitioned(bind):
        return

    bind.execute(sa.text(_table_sql("telemetry_snapshots_plain", "id", partitioned=False).replace(
        "CONSTRAINT telemetry_snapshots_pkey", "CONSTRAINT telemetry_snapshots_plain_pkey"
    )))
    bind.execute(sa.text(f"INSERT INTO telemetry_snapshots_plain ({COLUMNS}) SELECT {COLUMNS} FROM telemetry_snapshots"))
    bind.execute(sa.text("DROP TABLE telemetry_snapshots CASCADE"))  # with its partitions
    bind.execute(sa.text("ALTER TABLE telemetry_snapshots_plain RENAME TO telemetry_snapshots"))
    bind.execute(
        sa.text("ALTER TABLE telemetry_snapshots RENAME CONSTRAINT telemetry_snapshots_plain_pkey TO telemetry_snapshots_pkey")
    )
    _create_indexes(bind)
