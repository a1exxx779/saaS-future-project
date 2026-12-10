"""Database-level append-only enforcement for `audit_logs`.

The ORM `before_update` / `before_delete` hooks in `app.services.audit` only stop changes made through
SQLAlchemy objects. Raw SQL, bulk `Query.delete()` / `Query.update()` and other clients skip them. The
triggers installed here make the database itself reject:

* every DELETE (and TRUNCATE on PostgreSQL), and
* every UPDATE, except the one-time legacy backfill that fills in `prev_hash` / `entry_hash` on a row whose
  `entry_hash` is still NULL, with every other column left as it was.

Triggers stop the application, its bugs and SQL injection through it. They do not stop a database owner or
superuser, who can drop them. Spotting that case is the job of the signed chain-head anchors
(`app.services.audit_anchor`), which are kept outside the database.

`audit_maintenance_window()` is the one deliberate way around the triggers (test cleanup, a throwaway
benchmark database). It drops and re-creates the triggers, so it needs table-owner rights, the same rights
that could drop them anyway.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

logger = logging.getLogger("zelqora.audit.guard")

APPEND_ONLY_MESSAGE = "audit_logs is append-only"

_IMMUTABLE_COLUMNS = (
    "id",
    "org_id",
    "actor_id",
    "actor_email",
    "action",
    "target",
    "result",
    "ip_address",
    "details",
    "created_at",
)

# --- PostgreSQL ---------------------------------------------------------------------------------------------

_PG_FUNCTION = (
    """
CREATE OR REPLACE FUNCTION zelqora_audit_logs_append_only() RETURNS trigger AS $$
BEGIN
    -- Nested so OLD/NEW are only read for row-level UPDATEs (they are NULL for TRUNCATE).
    IF TG_OP = 'UPDATE' THEN
        IF OLD.entry_hash IS NULL AND """
    + " AND ".join(f"NEW.{c} IS NOT DISTINCT FROM OLD.{c}" for c in _IMMUTABLE_COLUMNS)
    + f""" THEN
            RETURN NEW;
        END IF;
    END IF;
    -- Concatenation instead of a format placeholder: psycopg2 would read one as a bind marker.
    RAISE EXCEPTION USING MESSAGE = '{APPEND_ONLY_MESSAGE} (' || TG_OP || ' blocked)', ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;
"""
)

_PG_INSTALL = [
    _PG_FUNCTION,
    "DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON audit_logs",
    "DROP TRIGGER IF EXISTS trg_audit_logs_no_truncate ON audit_logs",
    "CREATE TRIGGER trg_audit_logs_append_only BEFORE UPDATE OR DELETE ON audit_logs "
    "FOR EACH ROW EXECUTE PROCEDURE zelqora_audit_logs_append_only()",
    "CREATE TRIGGER trg_audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs "
    "FOR EACH STATEMENT EXECUTE PROCEDURE zelqora_audit_logs_append_only()",
]

_PG_DROP = [
    "DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON audit_logs",
    "DROP TRIGGER IF EXISTS trg_audit_logs_no_truncate ON audit_logs",
]

# --- SQLite -------------------------------------------------------------------------------------------------

_SQLITE_INSTALL = [
    "DROP TRIGGER IF EXISTS trg_audit_logs_no_delete",
    "DROP TRIGGER IF EXISTS trg_audit_logs_no_update",
    "CREATE TRIGGER trg_audit_logs_no_delete BEFORE DELETE ON audit_logs "
    f"BEGIN SELECT RAISE(ABORT, '{APPEND_ONLY_MESSAGE} (DELETE blocked)'); END",
    "CREATE TRIGGER trg_audit_logs_no_update BEFORE UPDATE ON audit_logs WHEN OLD.entry_hash IS NOT NULL OR "
    + " OR ".join(f"NEW.{c} IS NOT OLD.{c}" for c in _IMMUTABLE_COLUMNS)
    + f" BEGIN SELECT RAISE(ABORT, '{APPEND_ONLY_MESSAGE} (UPDATE blocked)'); END",
]

_SQLITE_DROP = [
    "DROP TRIGGER IF EXISTS trg_audit_logs_no_delete",
    "DROP TRIGGER IF EXISTS trg_audit_logs_no_update",
]


def _statements(dialect_name: str, *, install: bool) -> list[str]:
    if dialect_name == "postgresql":
        return _PG_INSTALL if install else _PG_DROP
    if dialect_name == "sqlite":
        return _SQLITE_INSTALL if install else _SQLITE_DROP
    return []


def install_audit_append_only_guards(connection: Connection) -> bool:
    """Creates (or re-creates) the append-only triggers on `audit_logs`. Returns False for unsupported dialects."""
    stmts = _statements(connection.dialect.name, install=True)
    if not stmts:
        logger.warning(
            "No database-level audit_logs append-only guard for dialect '%s'; only ORM hooks apply.",
            connection.dialect.name,
        )
        return False
    for stmt in stmts:
        connection.exec_driver_sql(stmt)
    return True


def drop_audit_append_only_guards(connection: Connection) -> None:
    for stmt in _statements(connection.dialect.name, install=False):
        connection.exec_driver_sql(stmt)


def audit_append_only_guards_installed(connection: Connection) -> bool:
    name = connection.dialect.name
    if name == "postgresql":
        rows = connection.execute(
            text(
                "SELECT tgname FROM pg_trigger WHERE tgrelid = 'audit_logs'::regclass "
                "AND tgname IN ('trg_audit_logs_append_only', 'trg_audit_logs_no_truncate')"
            )
        ).fetchall()
        return len(rows) == 2
    if name == "sqlite":
        rows = connection.execute(
            text(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'audit_logs' "
                "AND name IN ('trg_audit_logs_no_delete', 'trg_audit_logs_no_update')"
            )
        ).fetchall()
        return len(rows) == 2
    return False


@contextmanager
def audit_maintenance_window(db: Session, *, reason: str) -> Iterator[None]:
    """Lifts the append-only triggers for one deliberate maintenance step, then puts them back and commits.

    Only for test cleanup and throwaway databases. On PostgreSQL the DDL runs in the caller's transaction,
    so other sessions never see the table without its triggers unless the caller commits inside the block.
    """
    if not reason or not reason.strip():
        raise ValueError("audit_maintenance_window requires a reason.")
    logger.warning("Opening audit_logs maintenance window: %s", reason)
    conn = db.connection()
    drop_audit_append_only_guards(conn)
    try:
        yield
    except BaseException:
        # Throw away the block's partial work, but never leave the table unguarded.
        db.rollback()
        install_audit_append_only_guards(db.connection())
        db.commit()
        raise
    install_audit_append_only_guards(db.connection())
    db.commit()
    logger.warning("Closed audit_logs maintenance window: %s", reason)


def purge_audit_logs_for_orgs(db: Session, org_ids: list[str], *, reason: str) -> int:
    """Deletes every audit row for the given orgs inside a maintenance window. Test and benchmark use only."""
    ids = [o for o in org_ids if o]
    if not ids:
        return 0
    with audit_maintenance_window(db, reason=reason):
        params = {f"o{i}": o for i, o in enumerate(ids)}
        placeholders = ", ".join(f":o{i}" for i in range(len(ids)))
        res = db.execute(text(f"DELETE FROM audit_logs WHERE org_id IN ({placeholders})"), params)
        deleted = int(res.rowcount or 0)
        # Their checkpoints end at records that are gone now (v4 item 17, part B).
        db.execute(text(f"DELETE FROM audit_chain_checkpoints WHERE org_id IN ({placeholders})"), params)
    return deleted
