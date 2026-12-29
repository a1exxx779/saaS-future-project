"""Several Git repositories for an organization (v5 item 23).

`git_repositories`: one row per connected repository, with its own branch, folder, access token (encrypted) and the clusters
it belongs to. Until now an organization had one, in its `gitops_config` setting. That one moves here with its token, and
belongs to every cluster, as before. The settings are deleted, so that no copy of the token stays behind.

Until 2.3.0 an organization that had connected nothing got an example repository, and one of two invented lists of branches.
Nobody chose them, so they don't move.

Downgrade puts the oldest repository of each organization back into its setting. The other ones are lost.

Revision ID: 037_git_repositories
Revises: 036_rollback_change
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Optional, Sequence, Union

import sqlalchemy as sa

from alembic import op
from app.core.time_utils import UTCDateTime

revision: str = "037_git_repositories"
down_revision: Union[str, None] = "036_rollback_change"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_KEY = "gitops_config"
_EXAMPLE_REPOSITORY = "https://github.com/a1exxx779/saaS-future-project"
_EXAMPLE_FOLDER = "k8s/overlays/production"  # also what a setting without a folder meant
_INVENTED_BRANCHES = (
    ["main", "develop", "master", "staging", "release/v1.0"],
    ["main", "master", "develop", "staging", "release/v1.0"],
)


def _table() -> sa.Table:
    return sa.Table(
        "git_repositories",
        sa.MetaData(),
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("org_id", sa.String(), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("branch", sa.String(), nullable=False),
        sa.Column("branches_json", sa.Text(), nullable=False),
        sa.Column("folder", sa.String(), nullable=False),
        sa.Column("token_enc", sa.Text(), nullable=True),
        sa.Column("pull_requests", sa.Boolean(), nullable=False),
        sa.Column("all_clusters", sa.Boolean(), nullable=False),
        sa.Column("cluster_ids_json", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


_org_settings = sa.table("org_settings", *(sa.column(n) for n in ("org_id", "key", "value_json")), sa.column("updated_at", UTCDateTime()))
_system_settings = sa.table("system_settings", sa.column("key"), sa.column("value_json"))
_organizations = sa.table("organizations", sa.column("id"))


def _setting(raw: Optional[str]) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _repository(org_id: str, setting: dict[str, Any], now: datetime) -> Optional[dict[str, Any]]:
    """The row for the repository in an organization's setting. None when it never connected one."""
    url = str(setting.get("repo_url") or "").strip()
    folder = setting.get("manifest_path")
    folder = _EXAMPLE_FOLDER if folder is None else str(folder).strip()
    if not url or (url.rstrip("/") == _EXAMPLE_REPOSITORY and folder == _EXAMPLE_FOLDER):
        return None
    branches = setting.get("available_branches")
    if not isinstance(branches, list) or branches in _INVENTED_BRANCHES:
        branches = []
    return {
        "id": f"repo-{uuid.uuid4().hex[:10]}",
        "org_id": org_id,
        "url": url,
        "branch": str(setting.get("target_branch") or "main").strip(),
        "branches_json": json.dumps([str(b) for b in branches]),
        "folder": folder,
        "token_enc": str(setting.get("auth_token_enc") or "") or None,
        "pull_requests": bool(setting.get("pull_requests")),
        "all_clusters": True,
        "cluster_ids_json": "[]",
        "created_by": "migration 037",
        "created_at": now,
        "updated_at": now,
    }


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    table = _table()
    if "git_repositories" not in tables:  # a development database may have it (app.db.database makes it at startup)
        op.create_table(
            table.name,
            *(sa.Column(c.name, c.type, nullable=c.nullable) for c in table.columns),
            sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], name="fk_git_repositories_org_id"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_git_repositories_org_id", table.name, ["org_id"])

    settings = {
        org_id: _setting(raw)
        for org_id, raw in bind.execute(sa.select(_org_settings.c.org_id, _org_settings.c.value_json).where(_org_settings.c.key == _KEY)).all()
    }
    if "system_settings" in tables and "org-default" not in settings:
        # Where the first organization's setting was before organizations had their own.
        raw = bind.execute(sa.select(_system_settings.c.value_json).where(_system_settings.c.key == _KEY)).scalar()
        if raw and bind.execute(sa.select(_organizations.c.id).where(_organizations.c.id == "org-default")).scalar():
            settings["org-default"] = _setting(raw)

    have_one = set(bind.execute(sa.select(table.c.org_id)).scalars())
    now = datetime.now(timezone.utc)
    rows = [row for org_id, setting in settings.items() if org_id not in have_one and (row := _repository(org_id, setting, now))]
    if rows:
        op.bulk_insert(table, rows)
    bind.execute(_org_settings.delete().where(_org_settings.c.key == _KEY))
    if "system_settings" in tables:
        bind.execute(_system_settings.delete().where(_system_settings.c.key == _KEY))


def downgrade() -> None:
    bind = op.get_bind()
    if "git_repositories" not in sa.inspect(bind).get_table_names():
        return
    table = _table()
    now = datetime.now(timezone.utc)
    done: set[str] = set()
    for row in bind.execute(sa.select(table).order_by(table.c.created_at, table.c.id)).mappings().all():
        if row["org_id"] in done:
            continue
        done.add(row["org_id"])
        setting = {
            "repo_url": row["url"],
            "target_branch": row["branch"],
            "available_branches": json.loads(row["branches_json"]),
            "manifest_path": row["folder"],
            "auto_sync_interval_sec": 30,
            "auth_token_enc": row["token_enc"] or "",
            "auth_token_configured": bool(row["token_enc"]),
            "pull_requests": bool(row["pull_requests"]),
        }
        bind.execute(_org_settings.delete().where(_org_settings.c.key == _KEY, _org_settings.c.org_id == row["org_id"]))
        bind.execute(_org_settings.insert().values(org_id=row["org_id"], key=_KEY, value_json=json.dumps(setting), updated_at=now))
    op.drop_table("git_repositories")
