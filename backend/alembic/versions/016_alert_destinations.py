"""Alert destinations per organization, replacing alert_configs (roadmap item 5).

alert_configs held one webhook per cluster with no organization, and nothing in the app wrote to it. Each row with a
webhook URL becomes a destination of its cluster's organization, scoped to that cluster, with the URL encrypted. Rows
whose cluster no longer exists are dropped and counted in the log. Then alert_configs is removed.

Downgrade recreates an empty alert_configs and drops alert_destinations: destinations are lost.

Revision ID: 016_alert_destinations
Revises: 015_system_organizations
"""

from __future__ import annotations

import json
import logging
import secrets
import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.crypto import encrypt_secret

revision: str = "016_alert_destinations"
down_revision: Union[str, None] = "015_system_organizations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")


def _on(value) -> bool:
    """A boolean column from alert_configs: NULL meant the default (on); SQLite returns 0/1, not False/True."""
    return True if value is None else bool(value)


def _channel_for(url: str) -> str:
    lower = url.lower()
    if "hooks.slack.com" in lower:
        return "slack"
    if any(k in lower for k in ("office.com", "logic.azure.com", "powerplatform.com")):
        return "teams"
    if "discord.com" in lower or "discordapp.com" in lower:
        return "discord"
    return "webhook"


def _hint(url: str) -> str:
    from urllib.parse import urlparse

    return f"{urlparse(url).hostname or ''}/…{url.rstrip('/')[-4:]}"


def upgrade() -> None:
    op.create_table(
        "alert_destinations",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("org_id", sa.String(), sa.ForeignKey("organizations.id", name="fk_alert_destinations_org_id"), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("channel", sa.String(), nullable=False),
        sa.Column("target_enc", sa.Text(), nullable=False),
        sa.Column("target_hint", sa.String(), nullable=False),
        sa.Column("signing_secret_enc", sa.Text(), nullable=True),
        sa.Column("min_severity", sa.String(), nullable=False),
        sa.Column("all_clusters", sa.Boolean(), nullable=False),
        sa.Column("cluster_ids_json", sa.Text(), nullable=False),
        sa.Column("events_json", sa.Text(), nullable=False),
        sa.Column("persona", sa.String(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_delivery_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_delivery_ok", sa.Boolean(), nullable=True),
        sa.Column("last_delivery_error", sa.String(), nullable=True),
    )
    op.create_index("ix_alert_destinations_id", "alert_destinations", ["id"])
    op.create_index("ix_alert_destinations_org_id", "alert_destinations", ["org_id"])

    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT a.cluster_id, a.webhook_url, a.persona, a.enabled, a.notify_on_pod_crash, a.notify_on_node_down, "
            "c.org_id, c.name FROM alert_configs a LEFT JOIN clusters c ON c.id = a.cluster_id "
            "WHERE a.webhook_url IS NOT NULL AND a.webhook_url != ''"
        )
    ).fetchall()
    table = sa.table(
        "alert_destinations",
        *(
            sa.column(n)
            for n in (
                "id", "org_id", "name", "channel", "target_enc", "target_hint", "signing_secret_enc", "min_severity",
                "cluster_ids_json", "events_json", "persona", "created_by",
            )
        ),
        sa.column("all_clusters", sa.Boolean()),
        sa.column("enabled", sa.Boolean()),
        sa.column("created_at", sa.DateTime(timezone=True)),  # typed, so SQLite stores them like the app does
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    now = datetime.now(timezone.utc)
    moved, orphaned = [], 0
    for cluster_id, url, persona, enabled, on_crash, on_down, org_id, cluster_name in rows:
        if not org_id:
            orphaned += 1
            continue
        channel = _channel_for(url)
        events = [e for e, on in (("incident", _on(on_crash)), ("agent_offline", _on(on_down))) if on] or ["incident"]
        moved.append(
            {
                "id": f"adst-{uuid.uuid4().hex[:10]}",
                "org_id": org_id,
                "name": f"{cluster_name or cluster_id} webhook"[:80],
                "channel": channel,
                "target_enc": encrypt_secret(url),
                "target_hint": _hint(url),
                "signing_secret_enc": encrypt_secret("zq_whsec_" + secrets.token_urlsafe(32)) if channel == "webhook" else None,
                "min_severity": "WARNING",
                "all_clusters": False,
                "cluster_ids_json": json.dumps([cluster_id]),
                "events_json": json.dumps(events),
                "persona": persona if persona in ("devops_witty", "executive", "standard") else "devops_witty",
                "enabled": _on(enabled),
                "created_by": "migration 016",
                "created_at": now,
                "updated_at": now,
            }
        )
    if moved:
        op.bulk_insert(table, moved)
    if moved or orphaned:
        logger.warning("016_alert_destinations: moved %d alert_configs row(s); dropped %d whose cluster no longer exists", len(moved), orphaned)

    op.drop_index("ix_alert_configs_cluster_id", table_name="alert_configs")
    op.drop_index("ix_alert_configs_id", table_name="alert_configs")
    op.drop_table("alert_configs")


def downgrade() -> None:
    op.create_table(
        "alert_configs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("cluster_id", sa.String(), nullable=False),
        sa.Column("webhook_url", sa.String(), nullable=True),
        sa.Column("persona", sa.String(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=True),
        sa.Column("notify_on_pod_crash", sa.Boolean(), nullable=True),
        sa.Column("notify_on_node_down", sa.Boolean(), nullable=True),
    )
    op.create_index("ix_alert_configs_id", "alert_configs", ["id"], unique=False)
    op.create_index("ix_alert_configs_cluster_id", "alert_configs", ["cluster_id"], unique=True)
    op.drop_index("ix_alert_destinations_org_id", table_name="alert_destinations")
    op.drop_index("ix_alert_destinations_id", table_name="alert_destinations")
    op.drop_table("alert_destinations")
