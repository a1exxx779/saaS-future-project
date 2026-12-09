"""Drop the duplicate unique constraint on alert_configs.cluster_id.

Migration 001 made cluster_id unique twice on PostgreSQL: a column constraint (alert_configs_cluster_id_key) and the
unique index ix_alert_configs_cluster_id. The model declares only the index, so `alembic check` reported drift.
The index still enforces one alert config per cluster.

Revision ID: 013_alert_config_unique_once
Revises: 012_user_totp_mfa
Create Date: 2026-12-09 14:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "013_alert_config_unique_once"
down_revision: Union[str, None] = "012_user_totp_mfa"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "alert_configs"
_CONSTRAINT = "alert_configs_cluster_id_key"


def _has_constraint(bind) -> bool:
    insp = sa.inspect(bind)
    if not insp.has_table(_TABLE):
        return False
    return any(uc.get("name") == _CONSTRAINT for uc in insp.get_unique_constraints(_TABLE))


def upgrade() -> None:
    bind = op.get_bind()
    # SQLite keeps the constraint unnamed inside the table definition, where autogenerate doesn't see it.
    if bind.dialect.name == "postgresql" and _has_constraint(bind):
        op.drop_constraint(_CONSTRAINT, _TABLE, type_="unique")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql" and not _has_constraint(bind):
        op.create_unique_constraint(_CONSTRAINT, _TABLE, ["cluster_id"])
