"""Puts rows in every table of an empty, migrated TEST database, so a rehearsed restore has something of everything to
lose (scripts/backup_rehearsal.sh, test_v5_item9_backup_restore.py). A new table is filled without a change here.

    python -m tests.fill_every_table        # the database in DATABASE_URL; refused when it has an account already
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, Integer, Numeric, func, select
from sqlalchemy.orm import Session

from app.core.crypto import encrypt_secret
from app.db.database import Base, SessionLocal
from app.db.models import AuditLogDB, OrganizationDB, UserDB
from app.services.audit import record_audit_event
from app.services.encryption_key import PLACES

ROWS = 3
# What a backup could spoil: quotes, a backslash, a tab, a line break, other alphabets, and what COPY uses for NULL.
AWKWARD = "it's \"quoted\" \\N \\ 100%\tțară 漢字 🙂\nsecond line"
_ENCRYPTED = {(model.__tablename__, column) for model, column, _what in PLACES}
_START = datetime(2026, 12, 30, 23, 59, 58, 123456, tzinfo=timezone.utc)


def _value(table: str, column: Any, n: int) -> Any:
    """A value for the column in row n: different in every row, and as long as the column allows."""
    name, kind = column.name, column.type
    kind = getattr(kind, "impl", kind)
    if isinstance(kind, Boolean):
        return n % 2 == 0
    if isinstance(kind, Integer):
        return n + 1
    if isinstance(kind, (Float, Numeric)):
        return n + 0.1
    if isinstance(kind, DateTime):
        return _START + timedelta(days=n % 2, seconds=n)
    short = f"{table}-{name}-{n}"
    if (table, name) in _ENCRYPTED:
        secret = encrypt_secret(f"secret of {short}")
        return json.dumps({"token": secret}) if name.endswith("_json") else secret
    if name.endswith("_json"):
        return json.dumps([short, AWKWARD])
    if column.primary_key or column.unique or getattr(kind, "length", None):
        return short[-(getattr(kind, "length", None) or len(short)) :]
    return f"{short} {AWKWARD}"


def fill(db: Session) -> dict[str, int]:
    """Fills every table and returns the number of rows of each. The database must have no account."""
    if db.scalar(select(func.count()).select_from(UserDB)):
        raise RuntimeError("This database is in use: it has an account. Use a new, empty one.")
    rows: dict[str, list[dict[str, Any]]] = {}
    for table in Base.metadata.sorted_tables:
        if table.name == AuditLogDB.__tablename__:
            continue
        rows[table.name] = []
        for n in range(ROWS):
            row = {}
            for column in table.columns:
                parent = next(iter(column.foreign_keys), None)
                if parent is None:
                    row[column.name] = _value(table.name, column, n)
                elif parent.column.table is table:
                    row[column.name] = rows[table.name][0][parent.column.name] if n else None
                else:
                    row[column.name] = rows[parent.column.table.name][n][parent.column.name]
            db.execute(table.insert().values(**row))
            rows[table.name].append(row)
    db.commit()
    # The log is written the app's own way: each entry has the hash of the one before it.
    for n in range(ROWS * 4):
        org = rows[OrganizationDB.__tablename__][n % ROWS]["id"]
        record_audit_event(db, org_id=org, action="REHEARSAL", target=f"entry {n}", details=AWKWARD)
    counts = {t.name: db.scalar(select(func.count()).select_from(t)) for t in Base.metadata.sorted_tables}
    empty = sorted(name for name, count in counts.items() if not count)
    if empty:
        raise RuntimeError(f"These tables stayed empty: {', '.join(empty)}")
    return counts


if __name__ == "__main__":
    with SessionLocal() as session:
        filled = fill(session)
    print(f"Filled {len(filled)} tables with {sum(filled.values())} rows.", file=sys.stderr)
