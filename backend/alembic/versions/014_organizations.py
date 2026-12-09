"""Organizations table; org_id NOT NULL with a foreign key on every tenant table (roadmap item 4, part A).

Data handling (nothing is deleted, no existing org_id is changed):
1. Every org_id already in use becomes an organization with that same id, plus `org-default`. Ids are kept because
   audit-log entry hashes and issued tokens contain them.
2. A NULL or empty org_id is filled from an authoritative parent: a cluster's rows from the cluster, a cluster from
   its owner. A row with no such parent goes to `org-unassigned`, an organization nobody belongs to, instead of
   being shown to the default organization as before; the count per table is logged.
3. org_id becomes NOT NULL with a foreign key to organizations.id on the 12 tenant tables.

Downgrade drops the constraints and the table and makes the columns nullable again; the filled-in values stay.

Revision ID: 014_organizations
Revises: 013_alert_config_unique_once
Create Date: 2026-12-09 18:00:00.000000

"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.db.audit_guard import drop_audit_append_only_guards, install_audit_append_only_guards

revision: str = "014_organizations"
down_revision: Union[str, None] = "013_alert_config_unique_once"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

DEFAULT_ORG_ID = "org-default"
UNASSIGNED_ORG_ID = "org-unassigned"

# (table, org_id nullable before this migration)
TENANT_TABLES: list[tuple[str, bool]] = [
    ("users", False),
    ("clusters", True),
    ("incidents", True),
    ("remediation_actions", True),
    ("telemetry_snapshots", True),
    ("incident_events", True),
    ("remediation_policies", True),
    ("incident_memories", True),
    ("org_settings", False),
    ("org_invites", False),
    ("integration_configs", False),
    ("audit_logs", False),
]
# Tables whose rows belong to a cluster: a missing org comes from the cluster.
_CLUSTER_CHILDREN = [
    "incidents",
    "remediation_actions",
    "telemetry_snapshots",
    "incident_events",
    "remediation_policies",
    "incident_memories",
]


def _fk_name(table: str) -> str:
    return f"fk_{table}_org_id"


def _missing(table: str) -> str:
    return f"({table}.org_id IS NULL OR {table}.org_id = '')"


def _present_tables(bind) -> set[str]:
    insp = sa.inspect(bind)
    return {t for t, _ in TENANT_TABLES if insp.has_table(t)}


def _create_organizations(bind) -> None:
    if sa.inspect(bind).has_table("organizations"):
        return  # a development database where init_db made it already
    op.create_table(
        "organizations",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def _fill_missing_org_ids(bind, tables: set[str]) -> None:
    counts: dict[str, int] = {}

    def run(table: str, sql: str) -> None:
        result = bind.execute(sa.text(sql))
        if result.rowcount and result.rowcount > 0:
            counts[table] = counts.get(table, 0) + result.rowcount

    if "clusters" in tables:
        run(
            "clusters",
            "UPDATE clusters SET org_id = (SELECT users.org_id FROM users WHERE users.id = clusters.owner_id) "
            f"WHERE {_missing('clusters')} AND EXISTS (SELECT 1 FROM users WHERE users.id = clusters.owner_id "
            "AND users.org_id IS NOT NULL AND users.org_id != '')",
        )
    for table in _CLUSTER_CHILDREN:
        if table not in tables:
            continue
        run(
            table,
            f"UPDATE {table} SET org_id = (SELECT clusters.org_id FROM clusters WHERE clusters.id = {table}.cluster_id) "
            f"WHERE {_missing(table)} AND EXISTS (SELECT 1 FROM clusters WHERE clusters.id = {table}.cluster_id "
            "AND clusters.org_id IS NOT NULL AND clusters.org_id != '')",
        )

    unassigned: dict[str, int] = {}
    for table, nullable in TENANT_TABLES:
        if not nullable or table not in tables:
            continue  # NOT NULL already; audit_logs can't be updated anyway (append-only triggers)
        result = bind.execute(sa.text(f"UPDATE {table} SET org_id = :org WHERE {_missing(table)}"), {"org": UNASSIGNED_ORG_ID})
        if result.rowcount and result.rowcount > 0:
            unassigned[table] = result.rowcount

    for table, n in sorted(counts.items()):
        logger.info("014_organizations: %s: %d row(s) without an organization took their parent's", table, n)
    for table, n in sorted(unassigned.items()):
        logger.warning(
            "014_organizations: %s: %d row(s) without an organization and no parent organization to take were moved to "
            "'%s' (no members; review them before reassigning)",
            table,
            n,
            UNASSIGNED_ORG_ID,
        )


def _insert_organizations(bind, tables: set[str]) -> None:
    ids = {DEFAULT_ORG_ID}
    for table in tables:
        ids |= {r[0] for r in bind.execute(sa.text(f"SELECT DISTINCT org_id FROM {table} WHERE org_id IS NOT NULL"))}
    known = {r[0] for r in bind.execute(sa.text("SELECT id FROM organizations"))}
    now = datetime.now(timezone.utc)
    names = {DEFAULT_ORG_ID: "Default organization", UNASSIGNED_ORG_ID: "Unassigned (rows with no organization)"}
    org_table = sa.table(
        "organizations",
        sa.column("id", sa.String()),
        sa.column("name", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    rows = [{"id": i, "name": names.get(i, i), "created_at": now} for i in sorted(ids - known)]
    if rows:
        op.bulk_insert(org_table, rows)


def upgrade() -> None:
    bind = op.get_bind()
    tables = _present_tables(bind)
    _create_organizations(bind)
    _fill_missing_org_ids(bind, tables)
    _insert_organizations(bind, tables)

    sqlite = bind.dialect.name == "sqlite"
    for table, nullable in TENANT_TABLES:
        if table not in tables:
            continue
        # SQLite rebuilds the table to add a constraint, which would drop the audit triggers: put them back after.
        guarded = sqlite and table == "audit_logs"
        if guarded:
            drop_audit_append_only_guards(bind)
        with op.batch_alter_table(table) as batch:
            if nullable:
                batch.alter_column("org_id", existing_type=sa.String(), nullable=False)
            batch.create_foreign_key(_fk_name(table), "organizations", ["org_id"], ["id"])
        if guarded:
            install_audit_append_only_guards(bind)


def downgrade() -> None:
    bind = op.get_bind()
    tables = _present_tables(bind)
    sqlite = bind.dialect.name == "sqlite"
    for table, nullable in reversed(TENANT_TABLES):
        if table not in tables:
            continue
        guarded = sqlite and table == "audit_logs"
        if guarded:
            drop_audit_append_only_guards(bind)
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(_fk_name(table), type_="foreignkey")
            if nullable:
                batch.alter_column("org_id", existing_type=sa.String(), nullable=True)
        if guarded:
            install_audit_append_only_guards(bind)
    op.drop_table("organizations")
