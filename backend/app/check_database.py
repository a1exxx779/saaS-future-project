"""Says whether a database is complete and usable, for example after restoring a backup (v5 roadmap item 9).

    python -m app.check_database                         # is everything in this database usable?
    python -m app.check_database --save before.json      # also write what is in it ("-": to standard output)
    python -m app.check_database --compare before.json   # also: is it exactly what was saved? ("-": standard input)

It only reads. It checks that the schema fits this version of ZELQORA, that every stored secret can be read with this
server's key, that no audit log was changed, and that the audit log is still protected against changes. The saved file
has the number of rows of each table and a checksum of them, never their contents.

The exit code is 0 when all is well and 1 when something is wrong. Messages go to standard error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models
from app.db.audit_guard import audit_append_only_guards_installed
from app.db.database import Base, SessionLocal
from app.db.schema_check import SchemaNotCurrentError, check_schema_current
from app.services.audit import verify_org_audit_chain
from app.services.encryption_key import key_status

_ROWS_AT_A_TIME = 1000
_CHECKSUM_SIZE = 2**256


def _plain(value: Any) -> str:
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    return str(value)


def summarize(db: Session) -> dict[str, Any]:
    """The number of rows of every table and a checksum of them. The checksum doesn't depend on the order of the rows,
    which two databases may sort differently."""
    tables: dict[str, Any] = {}
    for table in sorted(Base.metadata.tables.values(), key=lambda t: t.name):
        columns = sorted(table.columns, key=lambda c: c.name)
        rows, checksum = 0, 0
        for row in db.execute(select(*columns), execution_options={"yield_per": _ROWS_AT_A_TIME}):
            content = json.dumps(list(row), default=_plain).encode("utf-8")
            checksum = (checksum + int.from_bytes(hashlib.sha256(content).digest(), "big")) % _CHECKSUM_SIZE
            rows += 1
        tables[table.name] = {"rows": rows, "checksum": f"{checksum:064x}"}
    return {"tables": tables}


def find_problems(db: Session) -> list[str]:
    """What is wrong with a database whose schema is current, in words; empty when all is well."""
    problems = [
        f"{lost['count']} stored secret(s) can't be read with this server's ZELQORA_ENC_KEY: {lost['what']}."
        for lost in key_status(db)["unreadable"]
    ]
    for (org_id,) in db.execute(select(models.OrganizationDB.id).order_by(models.OrganizationDB.id)).all():
        chain = verify_org_audit_chain(db, org_id)
        if not chain["valid"]:
            problems.append(f"The audit log of {org_id} is not intact. {chain['message']}")
    if not audit_append_only_guards_installed(db.connection()):
        problems.append("The audit log isn't protected against changes: its triggers are missing.")
    return problems


def differences(before: dict[str, Any], now: dict[str, Any]) -> list[str]:
    """What isn't as it was saved, table by table."""
    found = []
    for name in sorted(before["tables"].keys() | now["tables"].keys()):
        old, new = before["tables"].get(name), now["tables"].get(name)
        if old is None or new is None:
            found.append(f"{name}: this table is only in the {'saved file' if new is None else 'database'}.")
        elif old["rows"] != new["rows"]:
            found.append(f"{name}: {old['rows']} rows were saved, {new['rows']} are there now.")
        elif old["checksum"] != new["checksum"]:
            found.append(f"{name}: as many rows as were saved ({new['rows']}), but not the same contents.")
    return found


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def _read_saved(name: str) -> dict[str, Any]:
    if name == "-":
        saved = json.load(sys.stdin)
    else:
        with open(name, encoding="utf-8") as file:
            saved = json.load(file)
    if not isinstance(saved, dict) or not isinstance(saved.get("tables"), dict):
        raise ValueError("it has no tables")
    return saved


def main(argv: Optional[list[str]] = None, open_session: Any = SessionLocal) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.check_database", description="Checks that a database is complete and usable.")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--save", metavar="FILE", help='write what is in the database to FILE ("-": standard output)')
    choice.add_argument("--compare", metavar="FILE", help='compare the database with a file written by --save ("-": standard input)')
    args = parser.parse_args(argv)

    before = None
    if args.compare:
        try:
            before = _read_saved(args.compare)
        except (OSError, ValueError) as exc:
            _say(f"PROBLEM  {args.compare} isn't a file written by --save: {exc}")
            return 1

    with open_session() as db:
        try:
            check_schema_current(db.get_bind())
        except SchemaNotCurrentError as exc:
            _say(f"PROBLEM  {exc}")
            return 1
        if db.get_bind().dialect.name == "postgresql":
            # One moment for the whole check, also while the app is writing.
            db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        now = summarize(db)
        problems = find_problems(db)

    if before is not None:
        problems += differences(before, now)
    if args.save == "-":
        print(json.dumps(now, indent=1))
    elif args.save:
        with open(args.save, "w", encoding="utf-8") as file:
            json.dump(now, file, indent=1)

    for problem in problems:
        _say(f"PROBLEM  {problem}")
    if problems:
        return 1
    rows = sum(table["rows"] for table in now["tables"].values())
    _say(f"OK  {rows} rows in {len(now['tables'])} tables. Every stored secret is readable and every audit log is intact.")
    if before is not None:
        _say("OK  The database is exactly what was saved.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
