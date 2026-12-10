"""Remove plaintext agent tokens from stored cluster telemetry (roadmap item 10).

Registering a demo cluster stored its overview in clusters.raw_telemetry_json after the one-time agent token had
been set on it, so the plaintext token was kept next to its SHA-256 hash. This removes the "agent_token" key from
every stored telemetry document. No schema change.

Downgrade does nothing: the removed tokens are not restored.

Revision ID: 017_scrub_stored_agent_tokens
Revises: 016_alert_destinations
"""

from __future__ import annotations

import json
import logging
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "017_scrub_stored_agent_tokens"
down_revision: Union[str, None] = "016_alert_destinations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    conn = op.get_bind()
    if not sa.inspect(conn).has_table("clusters"):
        return  # nothing stored to scrub (e.g. a test database whose tables were dropped)
    clusters = sa.table("clusters", sa.column("id", sa.String), sa.column("raw_telemetry_json", sa.Text))
    rows = conn.execute(
        sa.select(clusters.c.id, clusters.c.raw_telemetry_json).where(clusters.c.raw_telemetry_json.like('%"agent_token"%'))
    ).fetchall()
    scrubbed = 0
    for cluster_id, raw in rows:
        try:
            doc = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(doc, dict) or "agent_token" not in doc:
            continue
        doc.pop("agent_token")
        conn.execute(clusters.update().where(clusters.c.id == cluster_id).values(raw_telemetry_json=json.dumps(doc)))
        scrubbed += 1
    logger.info("Removed stored agent tokens from %d cluster telemetry documents", scrubbed)


def downgrade() -> None:
    pass
