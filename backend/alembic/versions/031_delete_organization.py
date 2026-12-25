"""A deleted organization's audit log goes with it (v5 item 8).

The foreign key of `audit_logs` to `organizations` gets ON DELETE CASCADE, and the append-only triggers let an entry go
only when its organization is already gone. Single entries still can't be deleted, nor the log of the server's own
organizations (app.db.audit_guard). No row is changed.

Downgrade restores the plain foreign key and the triggers that refuse every delete.

Revision ID: 031_delete_organization
Revises: 030_workload_owner
"""

from __future__ import annotations

from typing import Optional, Sequence, Union

from alembic import op
from app.db.audit_guard import drop_audit_append_only_guards, install_audit_append_only_guards

revision: str = "031_delete_organization"
down_revision: Union[str, None] = "030_workload_owner"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FK = "fk_audit_logs_org_id"


def _replace_foreign_key(ondelete: Optional[str]) -> None:
    bind = op.get_bind()
    # SQLite rebuilds the table, which would drop the triggers. The guards read the new key: install them after it.
    drop_audit_append_only_guards(bind)
    with op.batch_alter_table("audit_logs") as batch:
        batch.drop_constraint(_FK, type_="foreignkey")
        batch.create_foreign_key(_FK, "organizations", ["org_id"], ["id"], ondelete=ondelete)
    install_audit_append_only_guards(bind)


def upgrade() -> None:
    _replace_foreign_key("CASCADE")


def downgrade() -> None:
    _replace_foreign_key(None)
