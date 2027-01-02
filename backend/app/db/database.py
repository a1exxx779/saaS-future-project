import logging
import os
import re
from typing import Any, Dict

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.secret_policy import is_dev_environment

logger = logging.getLogger(__name__)


def normalize_database_url(raw_url: str) -> str:
    """Normalizes legacy database URLs (e.g. postgres:// from Heroku/Render/Supabase) to SQLAlchemy 2.0 compatible postgresql:// URLs."""
    if not raw_url:
        return "sqlite:///./k8s_pulse.db"

    trimmed = raw_url.strip()
    if trimmed.startswith("postgres://"):
        trimmed = re.sub(r"^postgres://", "postgresql://", trimmed, count=1)
    elif trimmed.startswith("postgresql+asyncpg://"):
        # If passed an asyncpg dialect string for sync SQLAlchemy sessions, normalize to standard postgresql
        trimmed = re.sub(r"^postgresql\+asyncpg://", "postgresql://", trimmed, count=1)

    return trimmed


def get_engine_kwargs(db_url: str) -> Dict[str, Any]:
    """Generates enterprise-ready connection pooling and timeout configurations based on the database engine dialect."""
    if db_url.startswith("sqlite"):
        return {
            "connect_args": {"check_same_thread": False, "timeout": 30.0},
            "pool_pre_ping": True,
        }

    # Production PostgreSQL / RDS / Cloud SQL pooling parameters
    return {
        "pool_size": int(os.getenv("DB_POOL_SIZE", "20")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "30")),
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "1800")),
        "pool_pre_ping": True,
    }


RAW_DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./k8s_pulse.db")
DATABASE_URL = normalize_database_url(RAW_DATABASE_URL)


def sqlalchemy_engine_url(db_url: str) -> str:
    """Ensures postgresql:// URLs explicitly use the installed psycopg2 driver."""
    if db_url.startswith("postgresql://"):
        return db_url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return db_url


def enforce_sqlite_foreign_keys(sa_engine: Any) -> None:
    """Makes SQLite check foreign keys, as PostgreSQL always does; SQLite ignores them unless asked per connection.

    Without it, writes that PostgreSQL rejects (an incident for a cluster that doesn't exist, deleting a cluster
    that still has rows) succeed on SQLite, so they pass in development and fail in production.
    """
    if sa_engine.dialect.name != "sqlite":
        return

    @event.listens_for(sa_engine, "connect")
    def _foreign_keys_on(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


engine_kwargs = get_engine_kwargs(DATABASE_URL)
engine = create_engine(sqlalchemy_engine_url(DATABASE_URL), **engine_kwargs)
enforce_sqlite_foreign_keys(engine)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """Dependency injection generator yielding an isolated database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Initializes database schema via Alembic (single source of truth) and configures SQLite WAL mode."""
    from pathlib import Path

    from sqlalchemy import inspect

    import app.db.models  # noqa: F401

    if DATABASE_URL.startswith("sqlite"):
        with engine.connect() as conn:
            try:
                conn.execute(text("PRAGMA journal_mode=WAL;"))
                conn.execute(text("PRAGMA synchronous=NORMAL;"))
                conn.execute(text("PRAGMA busy_timeout=30000;"))
                conn.commit()
            except Exception as exc:
                logger.warning("Failed to apply SQLite WAL/busy_timeout pragmas: %s", exc)

    if not is_dev_environment():
        # Every non-dev environment (production, staging, ...) relies strictly on `alembic upgrade head`
        # (the image runs it before startup); no create_all or ad-hoc ALTERs outside development.
        return

    inspector = inspect(engine)
    if not inspector.has_table("users"):
        alembic_ini = Path(__file__).resolve().parents[2] / "alembic.ini"
        if alembic_ini.exists():
            from alembic.config import Config

            from alembic import command

            cfg = Config(str(alembic_ini))
            cfg.set_main_option("script_location", str(alembic_ini.parent / "alembic"))
            command.upgrade(cfg, "head")
        else:
            Base.metadata.create_all(bind=engine)
    elif inspector.has_table("audit_logs"):
        audit_cols = {c["name"] for c in inspector.get_columns("audit_logs")}
        if "prev_hash" not in audit_cols or "entry_hash" not in audit_cols:
            with engine.begin() as conn:
                if "prev_hash" not in audit_cols:
                    conn.execute(
                        text("ALTER TABLE audit_logs ADD COLUMN prev_hash VARCHAR NOT NULL DEFAULT 'GENESIS'")
                    )
                if "entry_hash" not in audit_cols:
                    conn.execute(text("ALTER TABLE audit_logs ADD COLUMN entry_hash VARCHAR"))
            from app.services.audit import backfill_audit_hash_chain

            with SessionLocal() as db:
                backfill_audit_hash_chain(db)

    # Ensure incremental Pre-P3 columns/indexes exist on pre-existing local dev SQLite databases
    inspector = inspect(engine)
    if inspector.has_table("users"):
        user_cols = {c["name"] for c in inspector.get_columns("users")}
        if "oidc_issuer" not in user_cols or "oidc_sub" not in user_cols:
            with engine.begin() as conn:
                if "oidc_issuer" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN oidc_issuer VARCHAR"))
                if "oidc_sub" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN oidc_sub VARCHAR"))
                    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_oidc_sub ON users (oidc_sub)"))
        if "scim_external_id" not in user_cols:  # migration 026
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN scim_external_id VARCHAR"))
        if "role_from_group" not in user_cols:  # migration 038
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN role_from_group BOOLEAN NOT NULL DEFAULT FALSE"))
        if "cluster_ids_json" not in user_cols:  # migration 040
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN cluster_ids_json TEXT"))
        if "team_access_json" not in user_cols:  # migration 041
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN team_access_json TEXT"))
        if "session_version" not in user_cols:  # migration 028
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0"))
        mfa_cols = {
            "mfa_enabled": "BOOLEAN NOT NULL DEFAULT FALSE",  # FALSE works on SQLite and Postgres
            "mfa_secret_enc": "VARCHAR",
            "mfa_pending_secret_enc": "VARCHAR",
            "mfa_recovery_hashes": "TEXT",
            "mfa_last_step": "INTEGER",
        }
        missing_mfa = [c for c in mfa_cols if c not in user_cols]
        if missing_mfa:
            with engine.begin() as conn:
                for col in missing_mfa:
                    conn.execute(text(f"ALTER TABLE users ADD COLUMN {col} {mfa_cols[col]}"))
    if inspector.has_table("org_invites"):
        if "email_token_hash" not in {c["name"] for c in inspector.get_columns("org_invites")}:  # migration 027
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE org_invites ADD COLUMN email_token_hash VARCHAR"))
                conn.execute(text("CREATE UNIQUE INDEX ix_org_invites_email_token_hash ON org_invites (email_token_hash)"))
        if "cluster_ids_json" not in {c["name"] for c in inspector.get_columns("org_invites")}:  # migration 040
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE org_invites ADD COLUMN cluster_ids_json TEXT"))
    if inspector.has_table("scim_groups"):
        if "cluster_ids_json" not in {c["name"] for c in inspector.get_columns("scim_groups")}:  # migration 041
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE scim_groups ADD COLUMN cluster_ids_json TEXT"))
    for table in ("incidents", "remediation_actions"):  # migration 030
        if inspector.has_table(table):
            missing_owner = {"owner_kind", "owner_name"} - {c["name"] for c in inspector.get_columns(table)}
            with engine.begin() as conn:
                for col in sorted(missing_owner):
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} VARCHAR"))
    if inspector.has_table("remediation_actions"):
        if "rollback_to" not in {c["name"] for c in inspector.get_columns("remediation_actions")}:  # migration 032
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE remediation_actions ADD COLUMN rollback_to VARCHAR"))
        if "target_size" not in {c["name"] for c in inspector.get_columns("remediation_actions")}:  # migration 034
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE remediation_actions ADD COLUMN target_size VARCHAR"))
        for col, kind in (("pull_request_url", "VARCHAR"), ("pull_request_opened", "BOOLEAN"), ("rollback_change", "TEXT"), ("cost_facts", "TEXT")):  # migrations 035, 036 and 039
            if col not in {c["name"] for c in inspector.get_columns("remediation_actions")}:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE remediation_actions ADD COLUMN {col} {kind}"))
    if inspector.has_table("incident_memories"):
        mem_cols = {c["name"] for c in inspector.get_columns("incident_memories")}
        if "org_id" not in mem_cols:
            with engine.begin() as conn:
                conn.execute(
                    text("ALTER TABLE incident_memories ADD COLUMN org_id VARCHAR DEFAULT 'org-default'")
                )
                conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_incident_memories_org_id ON incident_memories (org_id)")
                )
                if inspector.has_table("clusters"):
                    conn.execute(
                        text(
                            "UPDATE incident_memories "
                            "SET org_id = COALESCE("
                            "  (SELECT clusters.org_id FROM clusters "
                            "   WHERE clusters.id = incident_memories.cluster_id "
                            "     AND clusters.org_id IS NOT NULL AND clusters.org_id != ''), "
                            "  'org-default'"
                            ") "
                            "WHERE org_id IS NULL OR org_id = '' OR (org_id = 'org-default' AND cluster_id IS NOT NULL)"
                        )
                    )
    _ensure_dev_organizations()


def _ensure_dev_organizations() -> None:
    """Development databases made before organizations existed: add the table and an organization for every org id
    in use and the system ones, so new rows can point at one. Other environments get this from migrations 014-015."""
    from datetime import datetime, timezone

    from sqlalchemy import inspect

    from app.db.models import ApiKeyDB, OrganizationDB, PendingSignupDB, ScimTokenDB, TeamDB, TeamMemberDB
    from app.services.organizations import SYSTEM_ORGANIZATIONS

    inspector = inspect(engine)
    if not inspector.has_table("users"):
        return
    OrganizationDB.__table__.create(bind=engine, checkfirst=True)
    ScimTokenDB.__table__.create(bind=engine, checkfirst=True)  # migration 026
    PendingSignupDB.__table__.create(bind=engine, checkfirst=True)  # migration 027
    for new_table in (TeamDB.__table__, TeamMemberDB.__table__, ApiKeyDB.__table__):  # migrations 041 and 042
        new_table.create(bind=engine, checkfirst=True)
    has_plan = "plan" in {c["name"] for c in inspect(engine).get_columns("organizations")}
    with engine.begin() as conn:
        if not has_plan:  # migration 025
            conn.execute(text("ALTER TABLE organizations ADD COLUMN plan VARCHAR"))
        ids = set(SYSTEM_ORGANIZATIONS)
        for table in ("users", "clusters"):
            if inspector.has_table(table):
                ids |= {
                    r[0]
                    for r in conn.execute(text(f"SELECT DISTINCT org_id FROM {table} WHERE org_id IS NOT NULL AND org_id != ''"))
                }
        known = {r[0] for r in conn.execute(text("SELECT id FROM organizations"))}
        now = datetime.now(timezone.utc).isoformat()
        for org_id in sorted(ids - known):
            conn.execute(
                text("INSERT INTO organizations (id, name, created_at) VALUES (:id, :name, :ts)"),
                {"id": org_id, "name": SYSTEM_ORGANIZATIONS.get(org_id, org_id), "ts": now},
            )
