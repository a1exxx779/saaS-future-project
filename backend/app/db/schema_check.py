"""Startup check that the database schema is at the migrations' head.

Migrations run as their own step (``alembic upgrade head``, the ``migrate`` service in docker-compose), not on
every start of the API: several API and worker processes would otherwise race to migrate. Outside development a
process refuses to start on a database whose schema is behind (or ahead of) the code, instead of failing later on
a missing column.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.engine import Engine

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


class SchemaNotCurrentError(RuntimeError):
    """The database schema doesn't match the migrations this code ships with."""


def _expected_heads() -> set[str]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    return set(ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_heads())


def _current_heads(engine: Engine) -> set[str]:
    from alembic.runtime.migration import MigrationContext

    with engine.connect() as conn:
        return set(MigrationContext.configure(conn).get_current_heads())


def check_schema_current(engine: Engine) -> None:
    """Raises SchemaNotCurrentError, saying what to run, unless the database is at the migrations' head."""
    expected = _expected_heads()
    current = _current_heads(engine)
    if current == expected:
        return
    found = ", ".join(sorted(current)) or "none (empty database)"
    raise SchemaNotCurrentError(
        f"The database schema is at revision {found}, but this version of ZELQORA needs "
        f"{', '.join(sorted(expected))}. Run the migrations first: `alembic upgrade head` in the backend image "
        "(with docker compose: `docker compose run --rm migrate`)."
    )
