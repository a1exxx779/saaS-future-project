"""Transaction-scoped advisory locks (PostgreSQL) for code that reads, then inserts or updates on what it read."""

import hashlib

from sqlalchemy import text
from sqlalchemy.orm import Session


def advisory_xact_lock(db: Session, name: str) -> None:
    """On PostgreSQL, waits for and takes the lock called `name`, held until the session's transaction ends (commit or
    rollback). Two sessions taking the same name run one after the other from there; one session may take it again.

    SQLite (development and tests only) has no such lock: nothing is taken there.
    """
    try:
        dialect_name = db.get_bind().dialect.name
    except Exception:
        dialect_name = ""
    if dialect_name == "postgresql":
        digest = hashlib.sha256(name.encode("utf-8")).digest()
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": int.from_bytes(digest[:8], "big") & 0x7FFFFFFFFFFFFFFF})
