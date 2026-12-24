"""Mask passwords, tokens and keys in text stored before the server masked it on arrival (issue #75 follow-up).

Error messages and events were stored as received, and log lines as masked by the agent, whose older versions know fewer
forms. This masks what is already stored: each cluster's last telemetry, incidents, their events, fixes and what was
learned from them. The audit log is left alone: its entries are chained by hash and must not change.

Rows are read in batches and only changed ones are written. Downgrade does nothing: a masked secret can't be restored.

Revision ID: 029_mask_stored_secrets
Revises: 028_session_version
"""

from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "029_mask_stored_secrets"
down_revision: Union[str, None] = "028_session_version"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TEXT_COLUMNS = {
    "incidents": ("message",),
    "incident_events": ("details",),
    "remediation_actions": ("reason", "verification_details"),
    "incident_memories": ("root_cause", "learned_insights"),
}
_BATCH = 500


def _batches(conn, table, size):
    last = ""
    while rows := conn.execute(sa.select(table).where(table.c.id > last).order_by(table.c.id).limit(size)).mappings().all():
        yield rows
        last = rows[-1]["id"]


def _masked_telemetry(raw: str | None) -> str | None:
    """The telemetry with its issues masked, or None when nothing changed (or it isn't a cluster's telemetry)."""
    from app.services.secret_masking import mask_issue

    try:
        telemetry = json.loads(raw or "")
        issues = telemetry.get("issues")
    except (ValueError, AttributeError):
        return None
    if not isinstance(issues, list):
        return None
    before = json.dumps(issues)
    for issue in issues:
        if isinstance(issue, dict):
            mask_issue(issue)
    return json.dumps(telemetry) if json.dumps(issues) != before else None


def upgrade() -> None:
    from app.services.secret_masking import mask_text

    conn = op.get_bind()
    tables = set(sa.inspect(conn).get_table_names())
    for name, columns in _TEXT_COLUMNS.items():
        if name not in tables:
            continue
        table = sa.table(name, sa.column("id", sa.String), *(sa.column(c, sa.Text) for c in columns))
        for rows in _batches(conn, table, _BATCH):
            for row in rows:
                changed = {c: masked for c in columns if (masked := mask_text(row[c])) != row[c]}
                if changed:
                    conn.execute(table.update().where(table.c.id == row["id"]).values(**changed))
    if "clusters" in tables:
        clusters = sa.table("clusters", sa.column("id", sa.String), sa.column("raw_telemetry_json", sa.Text))
        for rows in _batches(conn, clusters, 20):  # one cluster's telemetry can be several MB
            for row in rows:
                masked = _masked_telemetry(row["raw_telemetry_json"])
                if masked is not None:
                    conn.execute(clusters.update().where(clusters.c.id == row["id"]).values(raw_telemetry_json=masked))


def downgrade() -> None:
    pass  # the secrets are gone on purpose
