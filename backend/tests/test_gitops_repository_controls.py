"""Changing and removing the organization's Git repository, and which branch names are saved."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, OrgSettingDB
from app.main import app
from app.services import gitops_service as gitops
from tests.db_cleanup import ensure_orgs

REPO = "https://github.com/acme/fleet"
OTHER = "https://github.com/acme/other"


@pytest.fixture
def org(monkeypatch):
    """A new organization, its signed-in user, and the branches `git ls-remote` would find in each repository."""
    org_id = f"org-gitc-{uuid.uuid4().hex[:8]}"
    user = SimpleNamespace(id="u-1", org_id=org_id, role="admin", email="admin@acme.test", is_active=True)
    branches = {REPO: ["main", "prod"], OTHER: ["main"]}
    reads: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        gitops, "discover_remote_branches", lambda repo, token=None, **k: reads.append((repo, token)) or list(branches.get(repo, []))
    )
    monkeypatch.setattr(
        "app.core.egress._resolve_and_validate_addrinfo",
        lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", int(port)))],
    )
    with SessionLocal() as db:
        ensure_orgs(db, org_id)
        db.commit()
    before = dict(app.dependency_overrides)
    app.dependency_overrides[require_current_user] = lambda: user
    yield SimpleNamespace(id=org_id, user=user, branches=branches, reads=reads, api=TestClient(app))
    app.dependency_overrides.clear()
    app.dependency_overrides.update(before)
    with SessionLocal() as db:
        db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id).delete()
        db.commit()


def _connect(org, repo=REPO, token=None):
    res = org.api.post("/api/v1/gitops/repository/connect", json={"repo_url": repo, "auth_token": token})
    assert res.status_code == 200, res.text


def _audit(org):
    with SessionLocal() as db:
        rows = db.query(AuditLogDB).filter(AuditLogDB.org_id == org.id, AuditLogDB.action.like("GITOPS_%")).all()
        rows.sort(key=lambda r: r.created_at)
        return [(r.action, r.target, r.details, r.actor_email) for r in rows]


def test_removing_the_repository_deletes_its_token_and_is_audited(org):
    _connect(org, token="ghp_secret")
    org.api.post("/api/v1/gitops/config", json={"target_branch": "prod", "manifest_path": "apps/web"})
    assert gitops.get_org_gitops_config(org.id)["auth_token_enc"]

    res = org.api.delete("/api/v1/gitops/repository")
    assert res.status_code == 200
    assert res.json() == {
        "repo_url": "", "target_branch": "main", "available_branches": [], "manifest_path": "k8s/overlays/production",
        "auto_sync_interval_sec": 30, "auth_token_configured": False, "pull_requests": False,
    }
    assert gitops.get_org_gitops_config(org.id)["auth_token_enc"] == ""
    assert org.api.get("/api/v1/gitops/drift").json()["git_status"] == "NOT_CONNECTED"
    assert _audit(org)[-1] == ("GITOPS_REPOSITORY_REMOVE", REPO, None, "admin@acme.test")

    # Again: nothing to remove, so nothing to record.
    assert org.api.delete("/api/v1/gitops/repository").status_code == 200
    assert [a for a, *_ in _audit(org)].count("GITOPS_REPOSITORY_REMOVE") == 1


def test_only_an_admin_can_remove_the_repository(org):
    _connect(org)
    for role in ("viewer", "operator"):
        org.user.role = role
        assert org.api.delete("/api/v1/gitops/repository").status_code == 403
    assert gitops.get_org_gitops_config(org.id)["repo_url"] == REPO


def test_connecting_and_changing_the_repository_are_audited_without_secrets(org):
    _connect(org, token="ghp_secret")
    _connect(org, OTHER)
    # An address with a password is refused. One saved before that isn't written to the audit log.
    with_password = "https://bob:hunter2secret@github.com/acme/third"
    org.branches[with_password] = ["main"]
    res = org.api.post("/api/v1/gitops/repository/connect", json={"repo_url": with_password})
    assert res.status_code == 400 and "hunter2secret" not in res.text
    gitops.save_org_gitops_config(org.id, {**gitops.get_org_gitops_config(org.id), "repo_url": with_password})
    _connect(org, REPO)
    events = _audit(org)
    assert [e[0] for e in events] == ["GITOPS_REPOSITORY_CONNECT"] * 3
    assert events[0][1:] == (REPO, "branch=main", "admin@acme.test")
    assert events[1][1:3] == (OTHER, f"branch=main, replaces={REPO}")
    assert events[2][1] == REPO and "replaces=https://bob:" in events[2][2]
    assert "ghp_secret" not in str(events) and "hunter2secret" not in str(events)


def test_a_repository_that_was_not_connected_is_not_audited(org):
    res = org.api.post("/api/v1/gitops/repository/connect", json={"repo_url": "https://github.com/acme/missing"})
    assert res.status_code == 400 and _audit(org) == []


@pytest.mark.parametrize("address", [OTHER, "http://example.com/x", "git@github.com:acme/other.git", "github.com/acme/other", "ssh://git@host/x"])
def test_a_repository_address_is_not_saved_as_a_branch(org, address):
    _connect(org)
    res = org.api.post("/api/v1/gitops/config", json={"target_branch": address})
    assert res.status_code == 400 and "repository's address" in res.json()["detail"] and "Change repository" in res.json()["detail"]
    assert gitops.get_org_gitops_config(org.id)["target_branch"] == "main"


@pytest.mark.parametrize(
    "name",
    ["", "  ", "two words", "a..b", "a~1", "a^", "a:b", "a?", "a*", "a[b", "a\\b", "a//b", "/a", "a/", "a.", ".a", "a/.b", "a.lock",
     "a.lock/b", "a@{1}", "@", "HEAD", "-a", "a\nb", "a" * 256],
)
def test_names_git_does_not_allow_are_refused(org, name):
    res = org.api.post("/api/v1/gitops/config", json={"target_branch": name})
    assert res.status_code == 400 and res.json()["detail"] == "That isn't a valid Git branch name."


@pytest.mark.parametrize("name", ["main", "release/v1.0", "feature/JIRA-12_x", "user@host", "a.locked", "dependabot/npm_and_yarn/x-1.2.3", "ünï"])
def test_usual_branch_names_are_saved(org, name):
    assert org.api.post("/api/v1/gitops/config", json={"target_branch": f" {name} "}).json()["target_branch"] == name


def test_a_branch_the_repository_does_not_have_is_refused_and_a_new_one_is_found(org):
    _connect(org, token="ghp_secret")
    org.reads.clear()
    assert org.api.post("/api/v1/gitops/config", json={"target_branch": "prod"}).status_code == 200
    assert org.reads == []  # already known

    res = org.api.post("/api/v1/gitops/config", json={"target_branch": "staging"})
    assert res.status_code == 400 and res.json()["detail"] == "The repository has no branch named 'staging'."
    assert org.reads == [(REPO, "ghp_secret")]
    assert gitops.get_org_gitops_config(org.id)["target_branch"] == "prod"

    org.branches[REPO] = ["main", "prod", "staging"]
    saved = org.api.post("/api/v1/gitops/config", json={"target_branch": "staging"}).json()
    assert saved["target_branch"] == "staging" and saved["available_branches"] == ["main", "prod", "staging"]


def test_a_repository_that_cannot_be_read_now_keeps_its_known_branches(org):
    _connect(org)
    org.branches[REPO] = []
    assert org.api.post("/api/v1/gitops/config", json={"target_branch": "staging"}).status_code == 400
    assert org.api.post("/api/v1/gitops/config", json={"target_branch": "prod"}).status_code == 200
    assert gitops.get_org_gitops_config(org.id)["available_branches"] == ["main", "prod"]


def test_repository_and_branch_saved_together_read_the_branches_once(org):
    res = org.api.post("/api/v1/gitops/config", json={"repo_url": REPO, "target_branch": "prod"})
    assert res.status_code == 200 and [r for r, _ in org.reads] == [REPO]
    assert org.api.post("/api/v1/gitops/config", json={"repo_url": OTHER, "target_branch": "prod"}).status_code == 400
    assert gitops.get_org_gitops_config(org.id)["repo_url"] == REPO


def test_a_single_file_has_no_branches_to_check(org):
    _connect(org, "https://raw.githubusercontent.com/acme/fleet/main/web.yaml")
    org.reads.clear()
    assert org.api.post("/api/v1/gitops/config", json={"target_branch": "any"}).status_code == 200 and org.reads == []
