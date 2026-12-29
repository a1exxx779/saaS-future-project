"""Connecting, changing and removing the organization's Git repositories, and which branch names are saved."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.db.database import SessionLocal
from app.db.models import AuditLogDB
from app.main import app
from app.services import connected_repositories
from tests.db_cleanup import ensure_orgs
from tests.git_fakes import connected, disconnected

REPO = "https://github.com/acme/fleet"
OTHER = "https://github.com/acme/other"
URL = "/api/v1/gitops/repositories"


@pytest.fixture
def org(monkeypatch):
    """A new organization, its signed-in user, and the branches `git ls-remote` would find in each repository."""
    org_id = f"org-gitc-{uuid.uuid4().hex[:8]}"
    user = SimpleNamespace(id="u-1", org_id=org_id, role="admin", email="admin@acme.test", is_active=True)
    branches = {REPO: ["main", "prod"], OTHER: ["main"]}
    reads: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        connected_repositories, "discover_remote_branches", lambda repo, token=None, **k: reads.append((repo, token)) or list(branches.get(repo, []))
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
    disconnected(org_id)


def _connect(org, repo=REPO, token=None, **more):
    res = org.api.post(URL, json={"repo_url": repo, "auth_token": token, **more})
    assert res.status_code == 200, res.text
    return res.json()["repository"]["id"]


def _saved(org, repository_id):
    with SessionLocal() as db:
        return next((r for r in connected_repositories.connected_repositories(db, org.id) if r.id == repository_id), None)


def _audit(org):
    with SessionLocal() as db:
        rows = db.query(AuditLogDB).filter(AuditLogDB.org_id == org.id, AuditLogDB.action.like("GITOPS_%")).all()
        rows.sort(key=lambda r: r.created_at)
        return [(r.action, r.target, r.details, r.actor_email) for r in rows]


def test_removing_the_repository_deletes_its_token_and_is_audited(org):
    repo = _connect(org, token="ghp_secret")
    changed = org.api.patch(f"{URL}/{repo}", json={"target_branch": "prod", "manifest_path": "/apps/web/"}).json()
    assert changed == {
        "id": repo, "repo_url": REPO, "target_branch": "prod", "available_branches": ["main", "prod"], "manifest_path": "apps/web",
        "auth_token_configured": True, "pull_requests": False, "all_clusters": True, "cluster_ids": [],
    }
    assert _saved(org, repo).token == "ghp_secret" and "ghp_secret" not in org.api.get(URL).text

    res = org.api.delete(f"{URL}/{repo}")
    assert res.status_code == 200 and res.json() == {"repositories": [], "limit": 10}
    assert _saved(org, repo) is None
    assert org.api.get("/api/v1/gitops/drift").json()["git_status"] == "NOT_CONNECTED"
    assert _audit(org)[-1] == ("GITOPS_REPOSITORY_REMOVE", REPO, None, "admin@acme.test")

    # Again: nothing to remove, so nothing to record.
    assert org.api.delete(f"{URL}/{repo}").status_code == 404
    assert [a for a, *_ in _audit(org)].count("GITOPS_REPOSITORY_REMOVE") == 1


def test_only_an_admin_connects_changes_and_removes_repositories(org):
    repo = _connect(org)
    for role in ("viewer", "operator"):
        org.user.role = role
        assert org.api.post(URL, json={"repo_url": OTHER}).status_code == 403
        assert org.api.patch(f"{URL}/{repo}", json={"target_branch": "prod"}).status_code == 403
        assert org.api.delete(f"{URL}/{repo}").status_code == 403
        assert [r["id"] for r in org.api.get(URL).json()["repositories"]] == [repo], "everybody sees which ones there are"
    assert (_saved(org, repo).url, _saved(org, repo).branch) == (REPO, "main")


def test_connecting_and_changing_the_repository_are_audited_without_secrets(org):
    repo = _connect(org, token="ghp_secret")
    _connect(org, OTHER, manifest_path="k8s")
    org.api.patch(f"{URL}/{repo}", json={"auth_token": "ghp_newsecret", "target_branch": "prod"})
    # An address with a password is refused. One saved before that isn't written to the audit log.
    with_password = "https://bob:hunter2secret@github.com/acme/third"
    org.branches[with_password] = ["main"]
    res = org.api.post(URL, json={"repo_url": with_password})
    assert res.status_code == 400 and "hunter2secret" not in res.text
    old = connected(org.id, with_password)
    assert org.api.delete(f"{URL}/{old}").status_code == 200
    events = _audit(org)
    assert [e[:3] for e in events[:3]] == [
        ("GITOPS_REPOSITORY_CONNECT", REPO, "branch=main, folder=/, clusters=all"),
        ("GITOPS_REPOSITORY_CONNECT", OTHER, "branch=main, folder=k8s, clusters=all"),
        ("GITOPS_CONFIG_UPDATE", REPO, "branch=prod, folder=/, clusters=all, pull_requests=False, new access token"),
    ]
    assert len(events) == 4 and events[3][0] == "GITOPS_REPOSITORY_REMOVE" and events[3][1].startswith("https://bob:")
    assert {e[3] for e in events} == {"admin@acme.test"}
    assert "ghp_" not in str(events) and "hunter2secret" not in str(events)


def test_a_repository_that_was_not_connected_is_not_audited(org):
    res = org.api.post(URL, json={"repo_url": "https://github.com/acme/missing"})
    assert res.status_code == 400 and _audit(org) == []


@pytest.mark.parametrize("address", [OTHER, "http://example.com/x", "git@github.com:acme/other.git", "github.com/acme/other", "ssh://git@host/x"])
def test_a_repository_address_is_not_saved_as_a_branch(org, address):
    repo = _connect(org)
    res = org.api.patch(f"{URL}/{repo}", json={"target_branch": address})
    assert res.status_code == 400 and "repository's address" in res.json()["detail"] and "Connect another repository" in res.json()["detail"]
    assert _saved(org, repo).branch == "main"


@pytest.mark.parametrize(
    "name",
    ["", "  ", "two words", "a..b", "a~1", "a^", "a:b", "a?", "a*", "a[b", "a\\b", "a//b", "/a", "a/", "a.", ".a", "a/.b", "a.lock",
     "a.lock/b", "a@{1}", "@", "HEAD", "-a", "a\nb", "a" * 256],
)
def test_names_git_does_not_allow_are_refused(org, name):
    repo = _connect(org)
    res = org.api.patch(f"{URL}/{repo}", json={"target_branch": name})
    assert res.status_code == 400 and res.json()["detail"] == "That isn't a valid Git branch name."


@pytest.mark.parametrize("name", ["main", "release/v1.0", "feature/JIRA-12_x", "user@host", "a.locked", "dependabot/npm_and_yarn/x-1.2.3", "ünï"])
def test_usual_branch_names_are_saved(org, name):
    org.branches[REPO].append(name)
    repo = _connect(org)
    assert org.api.patch(f"{URL}/{repo}", json={"target_branch": f" {name} "}).json()["target_branch"] == name


def test_a_branch_the_repository_does_not_have_is_refused_and_a_new_one_is_found(org):
    repo = f"{URL}/{_connect(org, token='ghp_secret')}"
    org.reads.clear()
    assert org.api.patch(repo, json={"target_branch": "prod"}).status_code == 200
    assert org.reads == []  # already known

    res = org.api.patch(repo, json={"target_branch": "staging"})
    assert res.status_code == 400 and res.json()["detail"] == "The repository has no branch named 'staging'."
    assert org.reads == [(REPO, "ghp_secret")]
    assert org.api.get(URL).json()["repositories"][0]["target_branch"] == "prod"

    org.branches[REPO] = ["main", "prod", "staging"]
    saved = org.api.patch(repo, json={"target_branch": "staging"}).json()
    assert saved["target_branch"] == "staging" and saved["available_branches"] == ["main", "prod", "staging"]


def test_a_repository_that_cannot_be_read_now_keeps_its_known_branches(org):
    repo = _connect(org)
    org.branches[REPO] = []
    assert org.api.patch(f"{URL}/{repo}", json={"target_branch": "staging"}).status_code == 400
    assert org.api.patch(f"{URL}/{repo}", json={"target_branch": "prod"}).status_code == 200
    assert _saved(org, repo).branches == ("main", "prod")


def test_a_new_token_and_a_branch_saved_together_read_the_branches_once(org):
    repo = _connect(org, token="ghp_old")
    org.reads.clear()
    org.branches[REPO] = ["main", "secret-branch"]
    assert org.api.patch(f"{URL}/{repo}", json={"auth_token": "ghp_new", "target_branch": "secret-branch"}).status_code == 200
    assert org.reads == [(REPO, "ghp_new")]
    assert (_saved(org, repo).token, _saved(org, repo).branch) == ("ghp_new", "secret-branch")


def test_the_address_of_a_repository_cant_be_changed_so_its_token_goes_nowhere_else(org):
    repo = _connect(org, token="ghp_secret")
    org.reads.clear()
    res = org.api.patch(f"{URL}/{repo}", json={"repo_url": "https://git.evil.test/x", "target_branch": "prod"})
    assert (res.json()["repo_url"], res.json()["target_branch"]) == (REPO, "prod")
    assert _saved(org, repo).url == REPO and org.reads == []


def test_a_token_that_cant_read_the_repository_isnt_saved(org):
    repo = _connect(org, token="ghp_old")
    org.branches[REPO] = []
    res = org.api.patch(f"{URL}/{repo}", json={"auth_token": "ghp_wrong", "manifest_path": "apps"})
    assert res.status_code == 400 and "nothing was changed" in res.json()["detail"] and "ghp_wrong" not in res.text
    assert (_saved(org, repo).token, _saved(org, repo).folder) == ("ghp_old", "")


def test_a_single_file_has_no_branches_to_check(org):
    repo = _connect(org, "https://raw.githubusercontent.com/acme/fleet/main/web.yaml")
    org.reads.clear()
    assert org.api.patch(f"{URL}/{repo}", json={"target_branch": "any"}).status_code == 200 and org.reads == []


@pytest.mark.parametrize(
    "address, repo, branch, folder",
    [
        ("https://github.com/acme/fleet/tree/main/k8s", "https://github.com/acme/fleet", "main", "k8s"),
        ("github.com/acme/fleet/tree/prod/apps/web/", "https://github.com/acme/fleet", "prod", "apps/web"),
        # Branches with slashes: the longest one that exists.
        ("https://github.com/acme/fleet/tree/release/v1/k8s", "https://github.com/acme/fleet", "release/v1", "k8s"),
        ("https://github.com/acme/fleet/tree/release%2Fv1/my%20apps", "https://github.com/acme/fleet", "release/v1", "my apps"),
        ("https://github.com/acme/fleet/tree/prod", "https://github.com/acme/fleet", "prod", None),
        # A tag or a commit isn't a branch, so where its folder begins isn't known either.
        ("https://github.com/acme/fleet/tree/v1.0/k8s", "https://github.com/acme/fleet", "main", None),
        ("https://github.com/acme/fleet?tab=readme-ov-file#install", "https://github.com/acme/fleet", "main", None),
        ("https://github.com/acme/fleet/tree/main/%2E%2E/x", "https://github.com/acme/fleet", "main", None),
        ("https://git.acme.test:8443/g/sub/fleet/-/tree/main/k8s?ref_type=heads", "https://git.acme.test:8443/g/sub/fleet", "main", "k8s"),
        ("https://bitbucket.org/acme/fleet/src/main/k8s/", "https://bitbucket.org/acme/fleet", "main", "k8s"),
        ("https://codeberg.org/acme/fleet/src/branch/main/k8s", "https://codeberg.org/acme/fleet", "main", "k8s"),
        ("https://dev.azure.com/acme/shop/_git/fleet?path=/k8s/web&version=GBprod", "https://dev.azure.com/acme/shop/_git/fleet", "prod", "k8s/web"),
        ("https://dev.azure.com/acme/shop/_git/fleet?path=%2Fk8s", "https://dev.azure.com/acme/shop/_git/fleet", "main", "k8s"),
    ],
)
def test_a_folders_page_copied_from_the_browser_connects_its_repository(org, address, repo, branch, folder):
    org.branches[repo] = ["main", "prod", "release", "release/v1"]
    saved = _saved(org, _connect(org, address, "tok"))
    assert (saved.url, saved.branch, saved.folder) == (repo, branch, folder or "")
    assert [read[1] for read in org.reads] == ["tok", "tok"]


def test_a_repository_whose_own_address_looks_like_a_page_is_connected_as_typed(org):
    address = "https://git.acme.test/platform/team/src/fleet"
    org.branches.update({address: ["main"], "https://git.acme.test/platform/team": ["main"]})
    assert _saved(org, _connect(org, address)).url == address and len(org.reads) == 1


def test_a_page_of_a_repository_that_cant_be_read_says_which_repository(org):
    res = org.api.post(URL, json={"repo_url": "https://github.com/acme/gone/tree/main/k8s"})
    assert res.status_code == 400 and "from 'https://github.com/acme/gone', so" in res.json()["detail"]
    assert org.api.get(URL).json()["repositories"] == []


def test_the_folder_that_was_typed_wins_over_the_one_in_the_address(org):
    page = f"{REPO}/tree/prod/k8s"
    assert _saved(org, _connect(org, page, manifest_path="charts/web")).folder == "charts/web"
    assert _saved(org, _connect(org, page, manifest_path="")).folder == ""
