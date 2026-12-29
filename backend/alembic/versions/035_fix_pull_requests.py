"""Keep the pull request a fix was sent to Git with (v5 item 11).

`pull_request_url` is its address in the organization's repository. `pull_request_opened` is false when only the branch
could be pushed, and the address is the page where somebody opens the request. Both are NULL on every other fix.

Downgrade drops the columns. The pull requests themselves stay in Git.

Revision ID: 035_fix_pull_requests
Revises: 034_target_size
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "035_fix_pull_requests"
down_revision: Union[str, None] = "034_target_size"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = {"pull_request_url": sa.String, "pull_request_opened": sa.Boolean}


def _existing() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns("remediation_actions")}


def upgrade() -> None:
    existing = _existing()  # a development database may have them (app.db.database adds them at startup)
    for name, kind in _COLUMNS.items():
        if name not in existing:
            op.add_column("remediation_actions", sa.Column(name, kind(), nullable=True))


def downgrade() -> None:
    dropped = [name for name in _COLUMNS if name in _existing()]
    if dropped:
        with op.batch_alter_table("remediation_actions") as batch:
            for name in dropped:
                batch.drop_column(name)
