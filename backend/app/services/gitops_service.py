"""Domain service for GitOps repository discovery, org config, manifest fetching, drift detection, and Argo/Flux controller status."""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import shlex
from typing import Any, Callable, Optional
from urllib.parse import unquote, urlparse

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.egress import validate_outbound_url
from app.core.rbac import scoped_query
from app.db.database import SessionLocal
from app.db.models import (
    ClusterDB,
    OrgSettingDB,
    UserDB,
    get_persisted_setting_raw,
    load_org_setting,
    load_persisted_setting_with_raw,
    save_org_setting,
    save_persisted_setting,
    sync_persisted_setting,
)
from app.services.audit import record_audit_event
from app.services.gitops_controllers_service import (
    _extract_bounded_yaml_text,
    _extract_workload_from_doc,
    bounded_sync_http_get,
    fetch_live_argocd_applications,
    fetch_live_flux_resources,
    get_org_gitops_controllers_raw,
    render_helm_workloads_from_base,
    render_kustomize_workloads_from_base,
    safe_load_all_manifest_yaml,
)
from app.services.organizations import require_org_id
from app.services.secret_masking import mask_text

logger = logging.getLogger(__name__)

_DEFAULT_GITOPS_CONFIG = {
    "repo_url": "",  # no repository connected
    "target_branch": "main",
    "available_branches": [],
    "manifest_path": "k8s/overlays/production",
    "auto_sync_interval_sec": 30,
    "auth_token_configured": False,
}
# Until 2.3.0 an organization that had connected nothing got this repository and one of these branch lists, and saving any
# GitOps setting stored them. Nobody chose them, so they are read as "not connected" and "branches unknown".
_OLD_DEFAULT_REPO_URL = "https://github.com/a1exxx779/saaS-future-project"
_OLD_INVENTED_BRANCHES = (
    ["main", "develop", "master", "staging", "release/v1.0"],
    ["main", "master", "develop", "staging", "release/v1.0"],
)
_GITOPS_CONFIG, _LAST_SYNCED_GITOPS_JSON = load_persisted_setting_with_raw("gitops_config", _DEFAULT_GITOPS_CONFIG)


def _sync_gitops_config_from_db() -> None:
    global _LAST_SYNCED_GITOPS_JSON
    _LAST_SYNCED_GITOPS_JSON = sync_persisted_setting(
        "gitops_config", _DEFAULT_GITOPS_CONFIG, _GITOPS_CONFIG, _LAST_SYNCED_GITOPS_JSON
    )


def _without_old_defaults(cfg: dict[str, Any]) -> dict[str, Any]:
    if (
        str(cfg.get("repo_url") or "").strip().rstrip("/") == _OLD_DEFAULT_REPO_URL
        and cfg.get("manifest_path") == _DEFAULT_GITOPS_CONFIG["manifest_path"]
    ):
        cfg["repo_url"] = ""
    if cfg.get("available_branches") in _OLD_INVENTED_BRANCHES:
        cfg["available_branches"] = []
    return cfg


def get_org_gitops_config(org_id: Optional[str]) -> dict[str, Any]:
    """The organization's GitOps configuration (`repo_url` is empty when no repository is connected)."""
    return _without_old_defaults(_load_org_gitops_config(org_id))


def _load_org_gitops_config(org_id: Optional[str]) -> dict[str, Any]:
    """The stored configuration, falling back to legacy env defaults for the operator's org-default."""
    target_org = require_org_id(org_id)
    if target_org == "org-default":
        with SessionLocal() as db:
            row = (
                db.query(OrgSettingDB)
                .filter(OrgSettingDB.org_id == target_org, OrgSettingDB.key == "gitops_config")
                .first()
            )
            if row is not None:
                return load_org_setting(target_org, "gitops_config", _DEFAULT_GITOPS_CONFIG) or dict(
                    _DEFAULT_GITOPS_CONFIG
                )
        _sync_gitops_config_from_db()
        return dict(_GITOPS_CONFIG)
    return load_org_setting(target_org, "gitops_config", _DEFAULT_GITOPS_CONFIG) or dict(_DEFAULT_GITOPS_CONFIG)


def save_org_gitops_config(org_id: Optional[str], cfg: dict[str, Any]) -> None:
    """Persist GitOps configuration scoped to org_id."""
    target_org = require_org_id(org_id)
    save_org_setting(target_org, "gitops_config", cfg)
    if target_org == "org-default":
        global _LAST_SYNCED_GITOPS_JSON
        _GITOPS_CONFIG.update(cfg)
        saved_raw = save_persisted_setting("gitops_config", _GITOPS_CONFIG)
        _LAST_SYNCED_GITOPS_JSON = (
            saved_raw if isinstance(saved_raw, str) else get_persisted_setting_raw("gitops_config")
        )


def validate_gitops_repo_url(
    repo_url: str,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> str:
    """Validate that a GitOps repository URL is a safe public HTTP(S) endpoint."""
    clean = (repo_url or "").strip()
    if not clean:
        raise ValueError("Repository URL is required.")
    candidate = clean if "://" in clean else f"https://{clean}"
    validator_fn(candidate, allow_local_ollama=False)
    return clean


def discover_remote_branches(
    repo_url: str,
    auth_token: Optional[str] = None,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> list[str]:
    """The repository's branches, read with git ls-remote. Empty when they can't be read."""
    repo = repo_url.strip() if repo_url else ""
    if not repo:
        return []

    clean_url = repo
    if "://" not in clean_url and not clean_url.startswith("git@"):
        clean_url = f"https://{clean_url}"

    try:
        validator_fn(clean_url, allow_local_ollama=False)
    except ValueError:
        return []

    parsed_url = urlparse(clean_url)
    git_env = os.environ.copy()
    git_env["GIT_TERMINAL_PROMPT"] = "0"
    if (
        auth_token
        and auth_token.strip()
        and parsed_url.scheme == "https"
        and (parsed_url.hostname or "").lower() == "github.com"
        and not parsed_url.username
    ):
        basic_creds = base64.b64encode(f"x-access-token:{auth_token.strip()}".encode("utf-8")).decode("ascii")
        git_env["GIT_CONFIG_COUNT"] = "1"
        git_env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
        git_env["GIT_CONFIG_VALUE_0"] = f"Authorization: Basic {basic_creds}"

    discovered_branches = []
    try:
        import subprocess

        res = subprocess.run(
            [
                "git",
                "-c",
                "http.followRedirects=false",
                "-c",
                "protocol.allow=never",
                "-c",
                "protocol.https.allow=always",
                "ls-remote",
                "--heads",
                "--",
                clean_url,
            ],
            capture_output=True,
            text=True,
            timeout=4,
            env=git_env,
        )
        if res.returncode == 0 and res.stdout.strip():
            for line in res.stdout.strip().splitlines():
                parts = line.split("\t")
                if len(parts) == 2 and parts[1].startswith("refs/heads/"):
                    b_name = parts[1].replace("refs/heads/", "").strip()
                    if b_name and b_name not in discovered_branches:
                        discovered_branches.append(b_name)
        elif res.returncode != 0:
            reason = (mask_text(res.stderr) or "").strip().splitlines()[:1]
            logger.warning("Git couldn't list the branches of a repository (exit status %s): %s", res.returncode, *(reason or [""]))
    except Exception as exc:
        logger.warning("Remote Git branch discovery failed (%s)", type(exc).__name__)

    return discovered_branches


def _is_manifest_file_url(repo_url: str) -> bool:
    """Whether the address is one YAML file rather than a repository, so it has no branches to list."""
    parsed = urlparse(repo_url if "://" in repo_url else f"https://{repo_url}")
    return (parsed.hostname or "").lower() == "raw.githubusercontent.com" or parsed.path.lower().endswith((".yaml", ".yml"))


_REPO_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://|git@|(?:www\.)?(?:github|gitlab|bitbucket)\.(?:com|org)/", re.IGNORECASE)
# What git doesn't allow in a branch name (git check-ref-format).
_NOT_IN_A_BRANCH_NAME = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]|\.\.|//|@\{|^[-/]|[/.]$|(?:^|/)\.|\.lock(?:/|$)|^(?:@|HEAD)$")


def _checked_branch(cfg: dict[str, Any], branch: str, validator_fn: Callable[..., str], *, just_read: bool) -> str:
    """The branch name to save, or a 400 that says why it can't be compared. `cfg` gets the branches read on the way."""
    name = branch.strip()
    if _REPO_ADDRESS.match(name):
        raise HTTPException(
            status_code=400,
            detail="That is a repository's address, not a branch. To compare with it, use Change repository.",
        )
    if not name or len(name) > 255 or _NOT_IN_A_BRANCH_NAME.search(name):
        raise HTTPException(status_code=400, detail="That isn't a valid Git branch name.")
    repo = str(cfg.get("repo_url") or "").strip()
    if not repo or _is_manifest_file_url(repo):
        return name
    if name not in (cfg.get("available_branches") or []) and not just_read:
        # It may be newer than the saved list.
        token = decrypt_secret(str(cfg.get("auth_token_enc") or "")) or None
        cfg["available_branches"] = (
            discover_remote_branches(repo, token, validator_fn=validator_fn) or cfg.get("available_branches") or []
        )
    known = cfg.get("available_branches") or []
    if known and name not in known:
        raise HTTPException(status_code=400, detail=f"The repository has no branch named '{name}'.")
    return name


def connect_gitops_repository_service(
    db: Session,
    *,
    user: UserDB,
    client_ip: Optional[str],
    repo_url: str,
    auth_token: Optional[str] = None,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> dict[str, Any]:
    """Reads the repository's branches and saves it as the organization's. One that can't be read isn't saved."""
    org_id = user.org_id
    try:
        repo = validate_gitops_repo_url(repo_url, validator_fn=validator_fn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    is_file = _is_manifest_file_url(repo)
    discovered_branches = [] if is_file else discover_remote_branches(repo, auth_token, validator_fn=validator_fn)
    if not discovered_branches and not is_file:
        raise HTTPException(
            status_code=400,
            detail=(
                f"No branch could be read from '{repo}', so it wasn't connected. Check the address. A private GitHub "
                "repository also needs an access token that can read it."
            ),
        )
    default_branch = next((b for b in ("main", "master") if b in discovered_branches), (discovered_branches or ["main"])[0])

    cfg = get_org_gitops_config(org_id)
    old_repo = str(cfg.get("repo_url") or "").strip().rstrip("/")
    cfg["repo_url"] = repo
    cfg["target_branch"] = default_branch
    cfg["available_branches"] = discovered_branches
    if auth_token and auth_token.strip():
        cfg["auth_token_enc"] = encrypt_secret(auth_token.strip())
        cfg["auth_token_configured"] = True
    elif old_repo and old_repo != repo.rstrip("/"):
        cfg["auth_token_enc"] = ""
        cfg["auth_token_configured"] = False
    save_org_gitops_config(org_id, cfg)
    replaced = f", replaces={mask_text(old_repo)}" if old_repo and old_repo != repo.rstrip("/") else ""
    record_audit_event(
        db,
        action="GITOPS_REPOSITORY_CONNECT",
        org_id=org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=mask_text(repo),
        ip_address=client_ip,
        details=f"branch={default_branch}{replaced}",
    )

    return {
        "ok": True,
        "repo_url": repo,
        "branches": discovered_branches,
        "default_branch": default_branch,
        "message": f"Connected to '{repo}'."
        + ("" if is_file else f" Found {len(discovered_branches)} branch{'' if len(discovered_branches) == 1 else 'es'}."),
    }


def remove_gitops_repository_service(db: Session, *, user: UserDB, client_ip: Optional[str]) -> dict[str, Any]:
    """Disconnects the organization's repository and deletes its saved access token. Nothing changes in Git."""
    cfg = get_org_gitops_config(user.org_id)
    old_repo = str(cfg.get("repo_url") or "").strip()
    if old_repo:
        kept = {"auto_sync_interval_sec": cfg["auto_sync_interval_sec"]}
        save_org_gitops_config(user.org_id, {**_DEFAULT_GITOPS_CONFIG, **kept, "available_branches": [], "auth_token_enc": ""})
        record_audit_event(
            db,
            action="GITOPS_REPOSITORY_REMOVE",
            org_id=user.org_id,
            actor_id=user.id,
            actor_email=user.email,
            target=mask_text(old_repo),
            ip_address=client_ip,
        )
    return get_gitops_configuration_service(user.org_id)


def get_gitops_configuration_service(
    org_id: Optional[str],
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> dict[str, Any]:
    """Returns the active GitOps target repository, branch, and available branches for an organization."""
    cfg = get_org_gitops_config(org_id)
    active_repo = cfg["repo_url"]
    branches = list(cfg.get("available_branches") or [])
    curr_branch = cfg["target_branch"]
    if active_repo and curr_branch not in branches:
        branches.insert(0, curr_branch)

    return {
        "repo_url": active_repo,
        "target_branch": curr_branch,
        "available_branches": branches,
        "manifest_path": cfg["manifest_path"],
        "auto_sync_interval_sec": cfg["auto_sync_interval_sec"],
        "auth_token_configured": cfg.get("auth_token_configured", False),
    }


def update_gitops_configuration_service(
    db: Session,
    *,
    user: UserDB,
    client_ip: Optional[str],
    repo_url: Optional[str] = None,
    target_branch: Optional[str] = None,
    manifest_path: Optional[str] = None,
    auto_sync_interval_sec: Optional[int] = None,
    auth_token: Optional[str] = None,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> dict[str, Any]:
    """Updates an organization's GitOps configuration and records an audit event."""
    cfg = get_org_gitops_config(user.org_id)
    old_repo = str(cfg.get("repo_url") or "").strip().rstrip("/")
    repo_changed = False
    has_fresh_token = bool(
        auth_token is not None and auth_token.strip() and "..." not in auth_token and "••" not in auth_token
    )
    if repo_url is not None and repo_url.strip():
        try:
            new_repo = validate_gitops_repo_url(repo_url, validator_fn=validator_fn)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        repo_changed = bool(old_repo) and old_repo != new_repo.rstrip("/")
        effective_tok = (
            auth_token.strip()
            if has_fresh_token and auth_token is not None
            else ("" if repo_changed else (decrypt_secret(str(cfg.get("auth_token_enc") or "")) or ""))
        )
        cfg["repo_url"] = new_repo
        cfg["available_branches"] = discover_remote_branches(
            new_repo, effective_tok or None, validator_fn=validator_fn
        )
    if target_branch is not None:
        cfg["target_branch"] = _checked_branch(cfg, target_branch, validator_fn, just_read=bool(repo_url and repo_url.strip()))
    if manifest_path is not None:
        cfg["manifest_path"] = manifest_path.strip()
    if auto_sync_interval_sec is not None:
        cfg["auto_sync_interval_sec"] = auto_sync_interval_sec
    if has_fresh_token and auth_token is not None:
        cfg["auth_token_enc"] = encrypt_secret(auth_token.strip())
        cfg["auth_token_configured"] = True
    elif repo_changed:
        cfg["auth_token_enc"] = ""
        cfg["auth_token_configured"] = False
    save_org_gitops_config(user.org_id, cfg)
    record_audit_event(
        db,
        action="GITOPS_CONFIG_UPDATE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=mask_text(cfg["repo_url"]),
        result="SUCCESS",
        ip_address=client_ip,
        details=f"branch={cfg['target_branch']}",
    )
    return get_gitops_configuration_service(user.org_id, validator_fn=validator_fn)


def _is_safe_git_ref_or_subpath(val: str) -> bool:
    if not val:
        return True
    if "%" in val or ".." in val or ".." in unquote(val):
        return False
    return not ("://" in val or any(ch in val for ch in ("?", "#", "\\", "\r", "\n", "\x00")))


def fetch_git_manifest_workloads(
    repo_url: str,
    branch: str,
    manifest_path: str,
    *,
    http_get_fn: Callable[..., Any] = httpx.get,
    auth_token: Optional[str] = None,
    allow_env_token: bool = False,
) -> tuple[dict[tuple[str, str], dict[str, Any]], Optional[str]]:
    """The workloads declared in a GitHub repository or one YAML file, and how they were read: KUSTOMIZE_RENDERED,
    HELM_RENDERED or LIVE_GIT_FETCH (plain YAML). Nothing and None when none could be read."""
    clean_repo = (repo_url or "").strip().rstrip("/")
    clean_branch = (branch or "main").strip().strip("/")
    clean_path = (manifest_path or "").strip().lstrip("/")
    if not clean_repo or "github.com/org/" in clean_repo:
        return {}, None
    if not _is_safe_git_ref_or_subpath(clean_branch) or not _is_safe_git_ref_or_subpath(clean_path):
        return {}, None

    if clean_repo.endswith(".git"):
        clean_repo = clean_repo[:-4]

    parsed_repo = urlparse(clean_repo if "://" in clean_repo else f"https://{clean_repo}")
    repo_host = (parsed_repo.hostname or "").lower()
    repo_path_trimmed = (parsed_repo.path or "").strip("/")

    candidate_urls: list[str] = []
    dir_base_url: Optional[str] = None
    is_trusted_github_raw = False
    if repo_host == "raw.githubusercontent.com" or clean_repo.endswith((".yaml", ".yml")):
        candidate_urls.append(clean_repo if "://" in clean_repo else f"https://{clean_repo}")
        is_trusted_github_raw = repo_host == "raw.githubusercontent.com"
    elif repo_host == "github.com":
        parts = [p for p in repo_path_trimmed.split("/") if p]
        if len(parts) >= 2 and all(_is_safe_git_ref_or_subpath(p) for p in parts[:2]):
            base = f"https://raw.githubusercontent.com/{parts[0]}/{parts[1]}/{clean_branch}"
            is_trusted_github_raw = True
            if clean_path.endswith((".yaml", ".yml")):
                candidate_urls.append(f"{base}/{clean_path}")
            elif clean_path:
                dir_base_url = f"{base}/{clean_path}"
                candidate_urls.append(f"{base}/{clean_path}/deployment.yaml")
                candidate_urls.append(f"{base}/{clean_path}/manifests.yaml")
            else:
                dir_base_url = base
                candidate_urls.append(f"{base}/deployment.yaml")

    if not candidate_urls and not dir_base_url:
        return {}, None

    headers = {"User-Agent": "ZelqoraGitOpsSentinel/1.0"}
    resolved_token = (auth_token or "").strip()
    if not resolved_token and allow_env_token:
        resolved_token = os.getenv("GITOPS_TOKEN", "").strip()
    if resolved_token and is_trusted_github_raw:
        headers["Authorization"] = f"Bearer {resolved_token}"

    # 1. Rendered GitOps overlays: try Kustomize first, then Helm Chart/Values
    if dir_base_url:
        kust_workloads = render_kustomize_workloads_from_base(dir_base_url, headers, http_get_fn=http_get_fn)
        if kust_workloads:
            return kust_workloads, "KUSTOMIZE_RENDERED"
        helm_workloads = render_helm_workloads_from_base(dir_base_url, headers, http_get_fn=http_get_fn)
        if helm_workloads:
            return helm_workloads, "HELM_RENDERED"

    workloads: dict[tuple[str, str], dict[str, Any]] = {}
    for raw_url in candidate_urls:
        try:
            resp = bounded_sync_http_get(
                raw_url,
                http_get_fn=http_get_fn,
                headers=headers,
                timeout=2.0,
                follow_redirects=False,
            )
            if resp.status_code != 200:
                continue
            raw_manifest = _extract_bounded_yaml_text(resp)
            if not raw_manifest.strip():
                continue
            for doc in safe_load_all_manifest_yaml(raw_manifest):
                if not isinstance(doc, dict):
                    continue
                extracted = _extract_workload_from_doc(doc, render_engine="raw_yaml")
                if extracted:
                    workloads[extracted[0]] = extracted[1]
            if workloads:
                return workloads, "LIVE_GIT_FETCH"
        except Exception:
            continue
    return {}, None


# What `git_status` says about the comparison.
GIT_NOT_CONNECTED = "NOT_CONNECTED"  # no repository is connected: nothing was compared
GIT_NOT_READ = "NOT_READ"  # connected, but no manifest could be read from it: nothing was compared
GIT_READ = "READ"


def _whole_number(value: Any) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (ValueError, TypeError):
        return None


# What Kubernetes adds to a workload's name to name its pods.
_POD_SUFFIX = {"Deployment": r"-[a-z0-9]{1,10}-[a-z0-9]{5}", "StatefulSet": r"-[0-9]+", "DaemonSet": r"-[a-z0-9]{5}"}


def _live_workload(telemetry: dict[str, Any], ns: str, name: str, kind: str) -> Optional[dict[str, Any]]:
    """The image a workload runs and, for a Deployment, the number of copies asked for. None when it isn't running.

    Deployments come from the agent's own list. Other workloads are only known by their pods, which tell the image but not
    the number of copies: a pod's "1/1" counts its containers."""
    deployment = None
    if kind == "Deployment":
        deployment = next(
            (
                d for d in telemetry.get("deployments") or []
                if isinstance(d, dict) and d.get("name") == name and (d.get("namespace") or "default") == ns
            ),
            None,
        )
    pod_name = re.compile(re.escape(name) + _POD_SUFFIX.get(kind, ""))
    pod = next(
        (
            p for p in telemetry.get("workloads") or []
            if isinstance(p, dict) and (p.get("namespace") or "default") == ns
            and pod_name.fullmatch(str(p.get("pod_name") or ""))
        ),
        None,
    )
    if deployment is None and pod is None:
        return None
    return {
        "image": str((deployment or {}).get("image") or (pod or {}).get("image") or "").strip(),
        "replicas": _whole_number((deployment or {}).get("replicas")),
    }


def _workload_drifts(
    cluster: ClusterDB, ns: str, name: str, declared: dict[str, Any], live: dict[str, Any], branch: str
) -> list[dict[str, Any]]:
    """Where a running workload differs from its manifest in Git: its image and its number of copies."""
    kind = str(declared.get("kind") or "Deployment")
    # Names and images come from a repository and end up in a command to paste into a shell.
    target = shlex.quote(f"{kind.lower()}/{name}")
    namespace = shlex.quote(ns)
    common = {
        "deployment": name,
        "resource_name": name,
        "resource_type": kind,
        "namespace": ns,
        "cluster_id": cluster.id,
        "cluster_name": cluster.name,
        "cluster": cluster.name,
        "render_engine": str(declared.get("render_engine") or "raw_yaml"),
        "status": "Drift Detected",
    }
    drifts = []
    git_image, live_image = str(declared.get("image") or "").strip(), live["image"]
    if git_image and live_image and live_image != git_image:
        container = str(declared.get("container") or "*")
        drifts.append(
            {
                **common,
                "drift_type": f"GIT_IMAGE_MISMATCH ({branch})",
                "git_declared": f"image: {git_image}",
                "live_cluster_state": f"image: {live_image}",
                "live_value": live_image,
                "git_value": git_image,
                "severity": "CRITICAL",
                "gitops_sync_command": f"kubectl set image {target} {shlex.quote(f'{container}={git_image}')} -n {namespace}",
            }
        )
    git_replicas, live_replicas = _whole_number(declared.get("replicas")), live["replicas"]
    if git_replicas is not None and live_replicas is not None and live_replicas != git_replicas:
        drifts.append(
            {
                **common,
                "drift_type": f"GIT_REPLICA_DRIFT ({branch})",
                "git_declared": f"replicas: {git_replicas}",
                "live_cluster_state": f"replicas: {live_replicas}",
                "live_value": str(live_replicas),
                "git_value": str(git_replicas),
                "severity": "WARNING",
                "gitops_sync_command": f"kubectl scale {target} --replicas={git_replicas} -n {namespace}",
            }
        )
    return drifts


def detect_gitops_drift_service(
    db: Session,
    *,
    user: UserDB,
    cluster_id: Optional[str] = None,
    branch: Optional[str] = None,
    repo_url: Optional[str] = None,
    manifest_path: Optional[str] = None,
    http_get_fn: Callable[..., Any] = httpx.get,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> dict[str, Any]:
    """Compares running workloads with the manifests in the organization's Git repository.

    Only what was read from Git is reported. Without a repository, or when it can't be read, `git_status` says so, there
    are no drifts and no sync score. Failing pods aren't drift: they are on the Incidents page."""
    cfg = get_org_gitops_config(user.org_id)
    configured_repo = str(cfg.get("repo_url") or "").strip().rstrip("/")
    if repo_url and repo_url.strip().rstrip("/") != configured_repo:
        caller_role = (getattr(user, "role", None) or "viewer").lower()
        if caller_role != "admin":
            raise HTTPException(
                status_code=403,
                detail="Only organization admins can override repo_url on GitOps drift queries.",
            )
    active_branch = (branch or cfg["target_branch"]).strip()
    active_repo = (repo_url or cfg["repo_url"]).strip()
    if repo_url:
        try:
            active_repo = validate_gitops_repo_url(active_repo, validator_fn=validator_fn)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    active_path = (manifest_path or cfg["manifest_path"]).strip()
    is_configured_repo = active_repo.rstrip("/") == configured_repo
    org_token = (decrypt_secret(str(cfg.get("auth_token_enc") or "")) or "") if is_configured_repo else ""
    git_workloads, git_manifest_source = fetch_git_manifest_workloads(
        active_repo,
        active_branch,
        active_path,
        http_get_fn=http_get_fn,
        auth_token=org_token,
        allow_env_token=is_configured_repo and (user.org_id == "org-default"),
    )

    drifts: list[dict[str, Any]] = []
    compared = drifted = 0
    if git_workloads:
        query = scoped_query(db, ClusterDB, user)
        if cluster_id:
            query = query.filter(ClusterDB.id == cluster_id)
        for c in query.all():
            try:
                telemetry = json.loads(c.raw_telemetry_json or "{}")
            except ValueError as exc:
                logger.warning("GitOps drift: the telemetry of cluster %s is unreadable: %s", c.id, exc)
                continue
            for (ns, name), declared in git_workloads.items():
                live = _live_workload(telemetry, ns, name, str(declared.get("kind") or "Deployment"))
                if live is None:
                    continue
                compared += 1
                found = _workload_drifts(c, ns, name, declared, live, active_branch)
                drifted += 1 if found else 0
                drifts.extend(found)

    if is_configured_repo:
        branches = list(cfg.get("available_branches") or [])
    else:
        branches = discover_remote_branches(active_repo, None, validator_fn=validator_fn)
    if active_repo and active_branch not in branches:
        branches.insert(0, active_branch)

    synced = compared - drifted
    return {
        "gitops_engine": "ArgoCD / Flux CD Compatible",
        "git_status": GIT_READ if git_workloads else (GIT_NOT_READ if active_repo else GIT_NOT_CONNECTED),
        "git_manifest_source": git_manifest_source,
        "git_repo_url": active_repo,
        "target_branch": active_branch,
        "available_branches": branches,
        "manifest_path": active_path,
        "declared_workloads_count": len(git_workloads),
        "total_workloads_audited": compared,
        "synced_workloads_count": synced,
        "drifted_workloads_count": drifted,
        "fleet_sync_status": f"{round(synced / compared * 100, 1)}% Synced" if compared else None,
        "drifts": drifts,
    }


def get_argocd_and_flux_controller_status_service(db: Session, user: UserDB) -> dict[str, Any]:
    """Whether each cluster has the namespace Argo CD or Flux is usually installed in. Their sync status comes from their
    own API, when connected (get_live_argocd_and_flux_status_service)."""
    clusters = scoped_query(db, ClusterDB, user).all()
    controllers = []
    for c in clusters:
        argocd_detected = False
        flux_detected = False
        if c.raw_telemetry_json:
            try:
                raw_t = json.loads(c.raw_telemetry_json)
                ns_names = {
                    str(n.get("namespace", "")).lower()
                    for n in (raw_t.get("namespaces") or [])
                    if isinstance(n, dict)
                }
                wl_ns = {
                    str(w.get("namespace", "")).lower()
                    for w in (raw_t.get("workloads") or [])
                    if isinstance(w, dict)
                }
                all_ns = ns_names | wl_ns
                argocd_detected = "argocd" in all_ns
                flux_detected = "flux-system" in all_ns
            except (ValueError, TypeError):
                pass
        controllers.append(
            {
                "cluster_id": c.id,
                "cluster_name": c.name,
                "argocd": {"namespace_detected": argocd_detected},
                "flux": {"namespace_detected": flux_detected},
            }
        )
    return {"controllers": controllers, "total_clusters": len(controllers)}


async def get_live_argocd_and_flux_status_service(db: Session, user: UserDB) -> dict[str, Any]:
    """Combines per-cluster controller detection with live Argo CD REST API & Flux v2 API reconciliation status."""
    base = get_argocd_and_flux_controller_status_service(db, user)
    org_id = user.org_id
    cfg = get_org_gitops_controllers_raw(db, org_id)

    argocd_live: dict[str, Any] = {
        "enabled": cfg["argocd_enabled"],
        "connected": False,
        "total": 0,
        "out_of_sync_count": 0,
        "applications": [],
        "error": None,
    }
    if cfg["argocd_enabled"] and cfg["argocd_url"]:
        res = await fetch_live_argocd_applications(cfg["argocd_url"], cfg["argocd_token"])
        argocd_live.update(res)

    flux_live: dict[str, Any] = {
        "enabled": cfg["flux_enabled"],
        "connected": False,
        "total": 0,
        "failed_count": 0,
        "resources": [],
        "error": None,
    }
    if cfg["flux_enabled"] and cfg["flux_url"]:
        res = await fetch_live_flux_resources(cfg["flux_url"], cfg["flux_token"], cfg["flux_namespace"])
        flux_live.update(res)

    return {
        **base,
        "org_id": org_id,
        "argocd_live": argocd_live,
        "flux_live": flux_live,
    }
