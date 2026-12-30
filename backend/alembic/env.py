import os
import sys
from logging.config import fileConfig

from sqlalchemy import String, Text, engine_from_config, pool

from alembic import context

# Ensure backend root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import app.db.models  # noqa: F401 (load all models for autogenerate)
from app.config import settings
from app.core.time_utils import UTCDateTime
from app.db.database import Base, normalize_database_url, sqlalchemy_engine_url
from app.db.snapshot_partitions import is_partition_table_name

# Alembic Config object
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    # Keep app loggers alive when migrations run in-process (init_db, tests).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def compare_type(context, inspected_column, metadata_column, inspected_type, metadata_type):
    """Column type comparison for `alembic check`, with one SQLite exception.

    SQLite has no date-time type: migration 008 converted the timestamp columns on PostgreSQL and left them as text
    on SQLite, where UTCDateTime stores and reads the same ISO-8601 text either way. Changing the declared type
    there would rebuild 17 tables (and SQLite's CAST turns '2026-...' into 2026), for no change in behaviour.
    """
    if (
        context.dialect.name == "sqlite"
        and isinstance(metadata_type, UTCDateTime)
        and isinstance(inspected_type, (String, Text))
    ):
        return False
    return None  # alembic's default comparison


def include_name(name, type_, parent_names):
    """Leaves the partitions of telemetry_snapshots out of `alembic check`: the worker makes them (one per day), the
    models declare only the partitioned table itself (v4 item 17, part A)."""
    if type_ == "table" and is_partition_table_name(name):
        return False
    return True


def get_url():
    return sqlalchemy_engine_url(normalize_database_url(os.getenv("DATABASE_URL", settings.DATABASE_URL)))


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True if "sqlite" in url else False,
        compare_type=compare_type,
        include_name=include_name,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = get_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        lock_timeout_ms = config.attributes.get("lock_timeout_ms")  # app.single_service, which tries again
        if lock_timeout_ms and connection.dialect.name == "postgresql":
            connection.exec_driver_sql(f"SET lock_timeout = {int(lock_timeout_ms)}")
            connection.commit()  # it holds for the connection, and Alembic starts a transaction of its own
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True if "sqlite" in get_url() else False,
            compare_type=compare_type,
            include_name=include_name,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
