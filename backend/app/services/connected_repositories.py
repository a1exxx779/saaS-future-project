"""The Git repositories an organization connected (v5 roadmap items 21 and 23).

Each has its own branch, folder and access token, and belongs to the clusters it describes: all of them, or the ones an admin
chose. The same repository can be connected more than once, with another folder or branch each time. What reads them:
- app.services.gitops_service compares the clusters of a repository with what it declares;
- app.services.fix_pull_requests sends a fix to a repository of the cluster it is for, where an admin allows that.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.cluster_access import allowed_clusters, only_allowed_clusters
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.egress import validate_outbound_url
from app.core.rbac import scoped_query
from app.db.models import ClusterDB, GitRepositoryDB, UserDB
from app.services.alerting import decode_list
from app.services.audit import record_audit_event
from app.services.git_manifests import clean_folder, is_manifest_file_url, safe_folder
from app.services.git_repository import (
    PushRefused,
    RepositoryUnreadable,
    check_can_push,
    discover_remote_branches,
    is_branch_name,
    is_other_hosts_token,
    place_of_page,
    repository_of_page,
    web_address,
)
from app.services.organizations import require_org_id
from app.services.secret_masking import mask_text

# Each is read from its Git server when somebody opens the GitOps page.
MAX_REPOSITORIES = 10

_REPO_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://|git@|(?:www\.)?(?:github|gitlab|bitbucket)\.(?:com|org)/", re.IGNORECASE)
_SSH_ADDRESS = re.compile(r"ssh://|(?![a-z][a-z0-9+.-]*://)[^/@]+@[^/:]+:(?!\d+/)", re.IGNORECASE)


@dataclass(frozen=True)
class ConnectedRepository:
    """A connected repository, to work with while no database connection is held."""

    id: str
    url: str
    branch: str
    branches: tuple[str, ...]
    folder: str
    token_enc: str
    pull_requests: bool
    all_clusters: bool
    cluster_ids: frozenset[str]

    @property
    def token(self) -> str:
        return (decrypt_secret(self.token_enc) or "") if self.token_enc else ""

    @property
    def takes_pull_requests(self) -> bool:
        """Whether an admin lets ZELQORA open pull requests there."""
        return bool(self.pull_requests and self.token_enc and not is_manifest_file_url(self.url))

    def covers(self, cluster_id: Optional[str]) -> bool:
        """Whether the cluster is one that this repository describes."""
        return self.all_clusters or cluster_id in self.cluster_ids


def _of(row: GitRepositoryDB) -> ConnectedRepository:
    return ConnectedRepository(
        id=row.id, url=row.url, branch=row.branch, branches=tuple(decode_list(row.branches_json)), folder=row.folder,
        token_enc=row.token_enc or "", pull_requests=bool(row.pull_requests), all_clusters=bool(row.all_clusters),
        cluster_ids=frozenset(decode_list(row.cluster_ids_json)),
    )


def _rows(db: Session, org_id: Optional[str]) -> list[GitRepositoryDB]:
    return (
        db.query(GitRepositoryDB).filter(GitRepositoryDB.org_id == require_org_id(org_id)).order_by(GitRepositoryDB.created_at, GitRepositoryDB.id).all()
    )


def _row(db: Session, org_id: Optional[str], repository_id: str) -> GitRepositoryDB:
    row = db.query(GitRepositoryDB).filter(GitRepositoryDB.org_id == require_org_id(org_id), GitRepositoryDB.id == repository_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="This repository isn't connected any more.")
    return row


def connected_repositories(db: Session, org_id: Optional[str]) -> list[ConnectedRepository]:
    """The organization's repositories, the one connected first at the start."""
    return [_of(row) for row in _rows(db, org_id)]


def repositories_for(db: Session, user: UserDB) -> list[ConnectedRepository]:
    """The repositories that describe a cluster the user may see."""
    allowed = allowed_clusters(user)
    return [r for r in connected_repositories(db, user.org_id) if allowed is None or r.all_clusters or r.cluster_ids & allowed]


def repository_view(row: GitRepositoryDB) -> dict[str, Any]:
    """The API shape of a connected repository. Never includes the access token."""
    branches = decode_list(row.branches_json)
    return {
        "id": row.id,
        "repo_url": row.url,
        "target_branch": row.branch,
        "available_branches": branches if row.branch in branches else [row.branch, *branches],
        "manifest_path": row.folder,
        "auth_token_configured": bool(row.token_enc),
        "pull_requests": bool(row.pull_requests),
        "all_clusters": bool(row.all_clusters),
        "cluster_ids": decode_list(row.cluster_ids_json),
    }


def list_repositories_service(db: Session, org_id: Optional[str]) -> dict[str, Any]:
    return {"repositories": [repository_view(row) for row in _rows(db, org_id)], "limit": MAX_REPOSITORIES}


def list_repositories_for(db: Session, user: UserDB) -> dict[str, Any]:
    """The same list without what belongs only to clusters the user may not see."""
    listed = list_repositories_service(db, user.org_id)
    return {**listed, "repositories": only_allowed_clusters(listed["repositories"], user)}


# ---------------------------------------------------------------------------------------------- what may be connected


def validate_gitops_repo_url(repo_url: str, validator_fn: Callable[..., str] = validate_outbound_url) -> str:
    """Validate that a GitOps repository URL is a safe public HTTP(S) endpoint. The address is shown to everybody in the
    organization, so it never holds a password."""
    clean = (repo_url or "").strip()
    if not clean:
        raise ValueError("Repository URL is required.")
    if _SSH_ADDRESS.match(clean):
        raise ValueError("That is an SSH address. Use the repository's address that starts with https://.")
    parts = urlsplit(web_address(clean))
    if parts.password:
        raise ValueError("Leave the password or token out of the address, and enter it as the access token.")
    if parts.username:  # Azure DevOps puts the organization there
        clean = clean.replace(f"{parts.username}@", "", 1)
    validator_fn(web_address(clean), allow_local_ollama=False)
    return clean


def same_address(url: str) -> str:
    """The address in one way of writing it, to recognize a repository that is connected already."""
    parts = urlsplit(web_address(url))
    return parts._replace(scheme="https", netloc=parts.netloc.lower()).geturl().rstrip("/").removesuffix(".git")


def _folder(value: str) -> str:
    folder = value.strip().strip("/")
    if not safe_folder(folder):
        raise HTTPException(status_code=400, detail="That isn't a folder of the repository. Write it like k8s/overlays/production.")
    return folder


def _clusters(db: Session, user: UserDB, all_clusters: bool, cluster_ids: Iterable[str]) -> list[str]:
    if all_clusters:
        return []
    wanted = list(dict.fromkeys(c.strip() for c in cluster_ids if c and c.strip()))
    if not wanted:
        raise HTTPException(status_code=400, detail="Choose at least one cluster, or compare the repository with all of them.")
    known = {c for (c,) in scoped_query(db, ClusterDB, user).with_entities(ClusterDB.id).filter(ClusterDB.id.in_(wanted)).all()}
    if unknown := [c for c in wanted if c not in known]:
        raise HTTPException(status_code=400, detail=f"Unknown cluster(s): {', '.join(unknown[:5])}.")
    return wanted


def _refuse_twice(others: Iterable[ConnectedRepository], url: str, branch: str, folder: str) -> None:
    place = (same_address(url), branch, clean_folder(folder))
    if any((same_address(r.url), r.branch, clean_folder(r.folder)) == place for r in others):
        raise HTTPException(status_code=409, detail="This folder of the repository is connected already, on the same branch. Change its settings instead.")


def _checked_branch(name: str, url: str, token: str, known: list[str], validator_fn: Callable[..., str]) -> tuple[str, list[str]]:
    """The branch name to save and the repository's branches, or a 400 that says why it can't be compared."""
    name = name.strip()
    if _REPO_ADDRESS.match(name):
        raise HTTPException(status_code=400, detail="That is a repository's address, not a branch. To compare with it too, use Connect another repository.")
    if not is_branch_name(name):
        raise HTTPException(status_code=400, detail="That isn't a valid Git branch name.")
    if is_manifest_file_url(url):
        return name, known
    if name not in known:  # it may be newer than the saved list
        known = discover_remote_branches(url, token or None, validator_fn=validator_fn) or known
    if known and name not in known:
        raise HTTPException(status_code=400, detail=f"The repository has no branch named '{name}'.")
    return name, known


def _check_pull_requests(url: str, token: str, validator_fn: Callable[..., str]) -> None:
    """Asks the Git server whether the token may push. 400 with why not."""
    if is_manifest_file_url(url):
        raise HTTPException(status_code=400, detail="A link to one file can't get pull requests. Connect its repository instead.")
    if not token or is_other_hosts_token(url, token):
        raise HTTPException(
            status_code=400, detail="ZELQORA has no access token for this repository. Enter one that is allowed to write to it in the repository's settings."
        )
    try:
        check_can_push(url, token, validator_fn=validator_fn)
    except (PushRefused, RepositoryUnreadable) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _scope(repo: ConnectedRepository) -> str:
    return "all" if repo.all_clusters else str(len(repo.cluster_ids))


def _record(db: Session, action: str, actor: tuple[str, str, str], url: str, client_ip: Optional[str], details: Optional[str] = None) -> None:
    org_id, user_id, email = actor
    record_audit_event(
        db, action=action, org_id=org_id, actor_id=user_id, actor_email=email, target=mask_text(url), ip_address=client_ip, details=details
    )


# ---------------------------------------------------------------------------------- connecting, changing and removing


def connect_repository_service(
    db: Session,
    *,
    user: UserDB,
    client_ip: Optional[str],
    repo_url: str,
    auth_token: Optional[str] = None,
    manifest_path: Optional[str] = None,
    all_clusters: bool = True,
    cluster_ids: Iterable[str] = (),
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> dict[str, Any]:
    """Reads the repository's branches and connects it. One that can't be read isn't connected.

    `manifest_path`: None takes the folder from the address, when that is the address of a folder's page."""
    actor = (user.org_id, user.id, user.email)
    try:
        repo = validate_gitops_repo_url(repo_url, validator_fn=validator_fn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    folder = None if manifest_path is None else _folder(manifest_path)
    clusters = _clusters(db, user, all_clusters, cluster_ids)
    others = connected_repositories(db, user.org_id)
    if len(others) >= MAX_REPOSITORIES:
        raise HTTPException(status_code=409, detail=f"{MAX_REPOSITORIES} repositories are connected, which is the most there can be. Remove one first.")
    db.rollback()  # the Git server can take seconds to answer: meanwhile the connection is free for others

    entered = (auth_token or "").strip()

    def token_for(url: str) -> str:
        """The one entered, or the one an admin already saved for this same repository."""
        return entered or next((r.token for r in others if r.token_enc and same_address(r.url) == same_address(url)), "")

    is_file = is_manifest_file_url(repo)
    branches = [] if is_file else discover_remote_branches(repo, token_for(repo) or None, validator_fn=validator_fn)
    branch = ""
    # As typed first: a repository's own address can look like a page, too.
    if not branches and not is_file and (page := repository_of_page(repo)):
        repo, place = page
        branches = discover_remote_branches(repo, token_for(repo) or None, validator_fn=validator_fn)
        branch, of_page = place_of_page(place, branches)
        if folder is None and safe_folder(of_page):
            folder = of_page
    token = token_for(repo)
    if not branches and not is_file:
        raise HTTPException(
            status_code=400,
            detail=(
                f"No branch could be read from '{repo}', so it wasn't connected. Check the address. "
                + (
                    "The access token is one of GitHub's, so it wasn't sent to this server."
                    if is_other_hosts_token(repo, token)
                    else "A private repository also needs an access token that can read it."
                )
            ),
        )
    branch = branch or next((b for b in ("main", "master") if b in branches), (branches or ["main"])[0])
    folder = "" if is_file else (folder or "")

    _refuse_twice(connected_repositories(db, actor[0]), repo, branch, folder)
    row = GitRepositoryDB(
        org_id=actor[0], url=repo, branch=branch, branches_json=json.dumps(branches), folder=folder, token_enc=encrypt_secret(token) if token else None,
        pull_requests=False, all_clusters=all_clusters, cluster_ids_json=json.dumps(clusters), created_by=actor[2],
    )
    db.add(row)
    db.commit()
    view = repository_view(row)
    _record(db, "GITOPS_REPOSITORY_CONNECT", actor, repo, client_ip, f"branch={branch}, folder={folder or '/'}, clusters={_scope(_of(row))}")
    found = "" if is_file else f" Found {len(branches)} branch{'' if len(branches) == 1 else 'es'}."
    reused = " It uses the access token that was saved for this repository before." if token and not entered else ""
    return {"repository": view, "message": f"Connected to '{repo}'.{found}{reused}"}


def update_repository_service(
    db: Session,
    *,
    user: UserDB,
    client_ip: Optional[str],
    repository_id: str,
    target_branch: Optional[str] = None,
    manifest_path: Optional[str] = None,
    auth_token: Optional[str] = None,
    all_clusters: Optional[bool] = None,
    cluster_ids: Iterable[str] = (),
    pull_requests: Optional[bool] = None,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> dict[str, Any]:
    """Changes the settings that are given. The address stays: another repository is connected on its own, so that no token
    ever goes to a server it isn't for. Nothing is saved unless all of it can be."""
    actor = (user.org_id, user.id, user.email)
    repo = _of(_row(db, user.org_id, repository_id))
    changes: dict[str, Any] = {}
    if all_clusters is not None:
        chosen = _clusters(db, user, all_clusters, cluster_ids)
        changes |= {"all_clusters": all_clusters, "cluster_ids_json": json.dumps(chosen)}
    if manifest_path is not None:
        changes["folder"] = _folder(manifest_path)
    db.rollback()  # the Git server can take seconds to answer

    token, branches = repo.token, list(repo.branches)
    if entered := (auth_token or "").strip():
        if not is_manifest_file_url(repo.url):
            branches = discover_remote_branches(repo.url, entered, validator_fn=validator_fn)
            if not branches:
                raise HTTPException(status_code=400, detail="The repository can't be read with that access token, so nothing was changed.")
        token = entered
        changes |= {"token_enc": encrypt_secret(entered), "branches_json": json.dumps(branches)}
    if target_branch is not None:
        branch, branches = _checked_branch(target_branch, repo.url, token, branches, validator_fn)
        changes |= {"branch": branch, "branches_json": json.dumps(branches)}
    if pull_requests:
        _check_pull_requests(repo.url, token, validator_fn)
    if pull_requests is not None:
        changes["pull_requests"] = pull_requests

    row = _row(db, actor[0], repository_id)
    if {"folder", "branch"} & changes.keys():
        others = [r for r in connected_repositories(db, actor[0]) if r.id != repository_id]
        _refuse_twice(others, row.url, changes.get("branch", row.branch), changes.get("folder", row.folder))
    for name, value in changes.items():
        setattr(row, name, value)
    db.commit()
    view, now = repository_view(row), _of(row)
    _record(
        db, "GITOPS_CONFIG_UPDATE", actor, now.url, client_ip,
        f"branch={now.branch}, folder={now.folder or '/'}, clusters={_scope(now)}, pull_requests={now.pull_requests}"
        + (", new access token" if entered else ""),
    )
    return view


def remove_repository_service(db: Session, *, user: UserDB, client_ip: Optional[str], repository_id: str) -> dict[str, Any]:
    """Disconnects a repository and deletes its saved access token. Nothing changes in Git."""
    actor = (user.org_id, user.id, user.email)
    row = _row(db, user.org_id, repository_id)
    url = row.url
    db.delete(row)
    db.commit()
    _record(db, "GITOPS_REPOSITORY_REMOVE", actor, url, client_ip)
    return list_repositories_service(db, actor[0])


def remove_cluster_from_repositories(db: Session, org_id: str, cluster_ids: Iterable[str]) -> None:
    """A deleted cluster leaves every repository's list. One left with an empty list then belongs to no cluster; it does not
    widen to all of them."""
    gone = set(cluster_ids)
    if not gone:
        return
    for row in db.query(GitRepositoryDB).filter(GitRepositoryDB.org_id == org_id, GitRepositoryDB.all_clusters.is_(False)).all():
        current = decode_list(row.cluster_ids_json)
        kept = [c for c in current if c not in gone]
        if kept != current:
            row.cluster_ids_json = json.dumps(kept)
