"""Daily partitions of `telemetry_snapshots` on PostgreSQL (v4 item 17, part A).

On PostgreSQL the snapshot history is a table partitioned by range of `ts`, one partition per UTC day
(`telemetry_snapshots_pYYYYMMDD`), plus a default partition that catches rows no daily partition covers. The worker
creates the coming days' partitions ahead of time, and the retention purge drops whole days instead of deleting
millions of rows one by one.

SQLite has no partitions: there the table is a plain table and retention deletes rows, as before. Every function here
does nothing on SQLite or on a PostgreSQL table that isn't partitioned.
"""

import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)

TABLE = "telemetry_snapshots"
DEFAULT_PARTITION = "telemetry_snapshots_default"
PARTITION_PREFIX = "telemetry_snapshots_p"
# Partitions are made for today and this many days after it, so a worker that stops for a while doesn't leave pushes
# without a partition (they would go to the default partition, which still works, just isn't dropped by day).
DAYS_AHEAD = 3

_DAY_PARTITION = re.compile(r"^telemetry_snapshots_p(\d{8})$")


def is_partition_table_name(name: Optional[str]) -> bool:
    """True for a partition of telemetry_snapshots (not the table itself). Alembic leaves these out of its comparison:
    they are made by the worker, not declared in the models."""
    return bool(name) and (name == DEFAULT_PARTITION or bool(_DAY_PARTITION.match(name)))


def partition_name(day: date) -> str:
    return f"{PARTITION_PREFIX}{day.strftime('%Y%m%d')}"


def partition_day(name: str) -> Optional[date]:
    match = _DAY_PARTITION.match(name or "")
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%d").date()
    except ValueError:
        return None


def _day_start(day: date) -> str:
    return datetime.combine(day, time.min, tzinfo=timezone.utc).isoformat()


def create_day_partition_sql(day: date) -> str:
    """DDL for the partition holding the snapshots of one UTC day. The name and bounds come from a date, never from
    input, so building the statement as text is safe."""
    return (
        f'CREATE TABLE IF NOT EXISTS "{partition_name(day)}" PARTITION OF "{TABLE}" '
        f"FOR VALUES FROM ('{_day_start(day)}') TO ('{_day_start(day + timedelta(days=1))}')"
    )


def create_default_partition_sql() -> str:
    return f'CREATE TABLE IF NOT EXISTS "{DEFAULT_PARTITION}" PARTITION OF "{TABLE}" DEFAULT'


def is_partitioned(conn) -> bool:
    if conn.dialect.name != "postgresql":
        return False
    row = conn.execute(
        text("SELECT 1 FROM pg_partitioned_table WHERE partrelid = to_regclass(:table)"), {"table": TABLE}
    ).first()
    return row is not None


def existing_partitions(conn) -> list[str]:
    rows = conn.execute(
        text(
            "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
            "WHERE i.inhparent = to_regclass(:table) ORDER BY c.relname"
        ),
        {"table": TABLE},
    )
    return [r[0] for r in rows]


def utc_today() -> date:
    return datetime.now(timezone.utc).date()


def ensure_partitions(conn, today: Optional[date] = None, days_ahead: int = DAYS_AHEAD) -> list[str]:
    """Creates the default partition and the daily partitions from `today` to `today + days_ahead` that don't exist.
    Returns the names created. A day whose snapshots already went to the default partition can't get its own
    partition (PostgreSQL refuses while the default holds rows of that day): it is logged and left in the default,
    which retention still empties by deleting rows."""
    if not is_partitioned(conn):
        return []
    today = today or utc_today()
    existing = set(existing_partitions(conn))
    created: list[str] = []
    if DEFAULT_PARTITION not in existing:
        conn.execute(text(create_default_partition_sql()))
        created.append(DEFAULT_PARTITION)
    for offset in range(max(0, days_ahead) + 1):
        day = today + timedelta(days=offset)
        name = partition_name(day)
        if name in existing:
            continue
        try:
            with conn.begin_nested():
                conn.execute(text(create_day_partition_sql(day)))
            created.append(name)
        except SQLAlchemyError as exc:
            if name in existing_partitions(conn):
                continue  # another worker created it at the same moment
            logger.warning("Could not create snapshot partition %s (its rows stay in %s): %s", name, DEFAULT_PARTITION, exc)
    if created:
        logger.info("Created telemetry snapshot partitions: %s", ", ".join(created))
    return created


def drop_expired_partitions(conn, cutoff: datetime) -> int:
    """Drops the daily partitions whose whole day is before `cutoff` and returns how many rows they held. Rows older
    than the cutoff elsewhere (the day the cutoff falls in, the default partition) are left to the row-by-row purge."""
    if not is_partitioned(conn):
        return 0
    dropped: list[str] = []
    for name in existing_partitions(conn):
        day = partition_day(name)
        if day is None:
            continue
        if datetime.combine(day + timedelta(days=1), time.min, tzinfo=timezone.utc) <= cutoff:
            dropped.append(name)
    # Counted before the first DROP: a DROP locks the whole table until the caller commits, so nothing slow runs after.
    rows = sum(conn.execute(text(f'SELECT count(*) FROM "{name}"')).scalar() or 0 for name in dropped)
    for name in dropped:
        conn.execute(text(f'DROP TABLE IF EXISTS "{name}"'))
    if dropped:
        logger.info("Dropped expired telemetry snapshot partitions (%d rows): %s", rows, ", ".join(dropped))
    return rows


def install_default_partition_after_create(target, connection, **_kw) -> None:
    """Tables made by metadata.create_all (tests, local dev) on PostgreSQL are partitioned like the migrated table;
    the default partition lets inserts work before the worker has made any daily partition."""
    if connection.dialect.name == "postgresql":
        connection.execute(text(create_default_partition_sql()))
