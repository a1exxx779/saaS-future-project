"""Starts ZELQORA as one service: migrations, the first account, then the API, the background work and the website.

    python -m app.single_service

For a host that runs one container and has no step before the start and no shell, such as Render's free plan
(render.yaml, docs/DEPLOY_RENDER.md). docker-compose runs the same steps as separate services. Everything happens in
one Python process because loading the app is most of the start, and the free plan has a tenth of a processor.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]

# The version before still serves while this one migrates. A migration that waits for a table makes everybody else who
# needs that table wait behind it, so it gives up soon and tries again.
LOCK_TIMEOUT_MS = 5_000
RETRY_SECONDS = 5
GIVE_UP_AFTER_SECONDS = 300
LEFT_OPEN_SECONDS = 60
_LOCK_NOT_AVAILABLE = "55P03"


def set_public_address() -> None:
    """The address in emailed links and single sign-on, and the origin the browser may call from: the host's own
    (Render sets RENDER_EXTERNAL_URL) unless the operator set another, such as their own domain."""
    address = (os.getenv("SAML_SP_BASE_URL", "").strip() or os.getenv("RENDER_EXTERNAL_URL", "").strip()).rstrip("/")
    if not address:
        return
    os.environ["SAML_SP_BASE_URL"] = address
    if not os.getenv("CORS_ORIGINS", "").strip():
        os.environ["CORS_ORIGINS"] = address


def migrate() -> None:
    from alembic.config import Config
    from sqlalchemy.exc import OperationalError

    from alembic import command

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["lock_timeout_ms"] = LOCK_TIMEOUT_MS
    give_up_at = time.monotonic() + GIVE_UP_AFTER_SECONDS
    while True:
        try:
            command.upgrade(cfg, "head")  # all of it or nothing: one transaction
            return
        except OperationalError as exc:
            if getattr(exc.orig, "pgcode", None) != _LOCK_NOT_AVAILABLE or time.monotonic() >= give_up_at:
                raise
        ended = end_connections_left_open()
        print(
            f"The migration waits for a table another connection uses; {ended} left open without work were ended. Trying again.",
            file=sys.stderr, flush=True,
        )
        time.sleep(RETRY_SECONDS)


def end_connections_left_open() -> int:
    """Ends this database user's own connections that started a transaction and then did nothing for a while. They keep
    their locks for as long as they are open: up to version 2.8.0 every open page of the app had one. One that is at work, such
    as a backup, is left alone."""
    from sqlalchemy import create_engine, pool, text

    from app.db.database import normalize_database_url, sqlalchemy_engine_url

    engine = create_engine(sqlalchemy_engine_url(normalize_database_url(os.environ["DATABASE_URL"])), poolclass=pool.NullPool)
    with engine.connect() as conn:
        return len(
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = current_database() "
                    "AND usename = current_user AND pid <> pg_backend_pid() AND state LIKE 'idle in transaction%' "
                    "AND state_change < clock_timestamp() - make_interval(secs => :age)"
                ),
                {"age": LEFT_OPEN_SECONDS},
            ).all()
        )


def create_first_admin() -> None:
    """Creates the account in FIRST_ADMIN_EMAIL and FIRST_ADMIN_PASSWORD while there is no account at all. Once there
    is one the two settings do nothing, so they can't bring back an account or a password somebody changed. Without them
    the app starts all the same, and the log says that nobody can sign in yet."""
    email = os.environ.pop("FIRST_ADMIN_EMAIL", "").strip()
    password = os.environ.pop("FIRST_ADMIN_PASSWORD", "").strip()

    from app.db.database import SessionLocal
    from app.db.models import UserDB
    from app.manage_users import create_user

    with SessionLocal() as db:
        if db.query(UserDB.id).first() is not None:
            return
        settings = (("FIRST_ADMIN_EMAIL", email), ("FIRST_ADMIN_PASSWORD", password))
        missing = " and ".join(name for name, value in settings if not value)
        if missing:
            print(
                f"WARNING: there is no account yet and none was created, because {missing} is not set. "
                "Set it and deploy again to create the first admin.",
                file=sys.stderr, flush=True,
            )
            return
        create_user(db, email=email, password=password)
    print("The first admin account was created from FIRST_ADMIN_EMAIL.", flush=True)


def main() -> int:
    set_public_address()
    migrate()
    try:
        create_first_admin()
    except ValueError as exc:
        print(f"The first admin account could not be created: {exc}", file=sys.stderr)
        return 1

    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",  # noqa: S104 (the host's proxy connects from outside the container)
        port=int(os.getenv("PORT", "").strip() or 8000),
        # One process, whatever WEB_CONCURRENCY says (Render sets it, and uvicorn would read it): without Redis each
        # would poll the clusters, and count sign-in attempts, on its own.
        workers=1,
        proxy_headers=True,
        forwarded_allow_ips=os.getenv("TRUSTED_PROXY_IPS", "").strip() or "127.0.0.1",
        # Live-event streams never end by themselves, and the host kills what is still running after 30 seconds.
        timeout_graceful_shutdown=10,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
