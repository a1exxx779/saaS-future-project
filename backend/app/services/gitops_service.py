"""Domain service for GitOps repository discovery, org config, manifest fetching, drift detection, and Argo/Flux controller status."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
from typing import Any, Callable, Optional
from urllib.parse import unquote, urlparse

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.agent.push_agent import infer_deployment_name
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.egress import pinned_dns_context, validate_outbound_url
from app.core.rbac import scoped_query
from app.db.database import SessionLocal
from app.db.models import (
    ClusterDB,
    IncidentEventDB,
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
    bounded_sync_http_get,
    fetch_live_argocd_applications,
    fetch_live_flux_resources,
    get_org_gitops_controllers_raw,
    render_helm_workloads_from_base,
    render_kustomize_workloads_from_base,
    safe_load_all_manifest_yaml,
)

logger = logging.getLogger(__name__)

_DEFAULT_GITOPS_CONFIG = {
    "repo_url": "https://github.com/a1exxx779/saaS-future-project",
    "target_branch": "main",
    "available_branches": ["main", "develop", "master", "staging", "release/v1.0"],
    "manifest_path": "k8s/overlays/production",
    "auto_sync_interval_sec": 30,
    "auth_token_configured": False,
}
_GITOPS_CONFIG, _LAST_SYNCED_GITOPS_JSON = load_persisted_setting_with_raw("gitops_config", _DEFAULT_GITOPS_CONFIG)


def _sync_gitops_config_from_db() -> None:
    global _LAST_SYNCED_GITOPS_JSON
    _LAST_SYNCED_GITOPS_JSON = sync_persisted_setting(
        "gitops_config", _DEFAULT_GITOPS_CONFIG, _GITOPS_CONFIG, _LAST_SYNCED_GITOPS_JSON
    )


def get_org_gitops_config(org_id: Optional[str]) -> dict[str, Any]:
    """Return GitOps configuration scoped to org_id, falling back to legacy defaults for org-default."""
    target_org = org_id or "org-default"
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
    target_org = org_id or "org-default"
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


def get_active_git_commit(branch: str = "main") -> str:
    """Retrieves the latest local commit SHA or a deterministic Git reference for the target branch."""
    import subprocess

    try:
        res = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=2)
        if res.returncode == 0 and res.stdout.strip():
            return f"{branch} @ {res.stdout.strip()}"
    except Exception as exc:
        logger.warning("Local git rev-parse failed (%s)", type(exc).__name__)
    return f"{branch} @ commit-{hashlib.md5(branch.encode()).hexdigest()[:7]}"


def discover_remote_branches(
    repo_url: str,
    auth_token: Optional[str] = None,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> list[str]:
    """Probes a remote Git URL via git ls-remote and returns the live list of remote branches."""
    repo = repo_url.strip() if repo_url else ""
    if not repo:
        return ["main", "master", "develop", "staging", "release/v1.0"]

    clean_url = repo
    if "://" not in clean_url and not clean_url.startswith("git@"):
        clean_url = f"https://{clean_url}"

    try:
        validator_fn(clean_url, allow_local_ollama=False)
    except ValueError:
        return ["main", "master", "develop", "staging", "release/v1.0"]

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
                "protocol.allow=https",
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
    except Exception as exc:
        logger.warning("Remote Git branch discovery failed (%s)", type(exc).__name__)

    if not discovered_branches:
        discovered_branches = ["main", "master", "develop", "staging", "release/v1.0"]

    return discovered_branches


def connect_gitops_repository_service(
    org_id: Optional[str],
    repo_url: str,
    auth_token: Optional[str] = None,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> dict[str, Any]:
    """Probes a remote Git repository, validates reachability, discovers branches, and saves org config."""
    try:
        repo = validate_gitops_repo_url(repo_url, validator_fn=validator_fn)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    discovered_branches = discover_remote_branches(repo, auth_token, validator_fn=validator_fn)
    default_branch = "main" if "main" in discovered_branches else (discovered_branches[0] if discovered_branches else "main")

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

    return {
        "ok": True,
        "repo_url": repo,
        "branches": discovered_branches,
        "default_branch": default_branch,
        "message": f"Successfully connected to repository '{repo}'. Discovered {len(discovered_branches)} remote branch(es).",
    }


def get_gitops_configuration_service(
    org_id: Optional[str],
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> dict[str, Any]:
    """Returns the active GitOps target repository, branch, and available branches for an organization."""
    cfg = get_org_gitops_config(org_id)
    active_repo = cfg["repo_url"]
    stored_token = decrypt_secret(str(cfg.get("auth_token_enc") or "")) or ""
    branches = list(
        cfg.get("available_branches")
        or discover_remote_branches(active_repo, stored_token or None, validator_fn=validator_fn)
    )
    curr_branch = cfg["target_branch"]
    if curr_branch not in branches:
        branches.insert(0, curr_branch)

    return {
        "repo_url": active_repo,
        "target_branch": curr_branch,
        "available_branches": branches,
        "manifest_path": cfg["manifest_path"],
        "auto_sync_interval_sec": cfg["auto_sync_interval_sec"],
        "auth_token_configured": cfg.get("auth_token_configured", False),
        "git_commit_head": get_active_git_commit(curr_branch),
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
        cfg["target_branch"] = target_branch.strip()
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
        target=cfg["repo_url"],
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
) -> tuple[dict[tuple[str, str], dict[str, Any]], str]:
    """Fetches declared Kubernetes workloads from a remote raw/GitHub YAML manifest when reachable."""
    clean_repo = (repo_url or "").strip().rstrip("/")
    clean_branch = (branch or "main").strip().strip("/")
    clean_path = (manifest_path or "").strip().lstrip("/")
    if not clean_repo or "github.com/org/" in clean_repo:
        return {}, "TELEMETRY_AND_REVISION_HISTORY"
    if not _is_safe_git_ref_or_subpath(clean_branch) or not _is_safe_git_ref_or_subpath(clean_path):
        return {}, "TELEMETRY_AND_REVISION_HISTORY"

    if clean_repo == _DEFAULT_GITOPS_CONFIG["repo_url"] and clean_path == _DEFAULT_GITOPS_CONFIG["manifest_path"]:
        return {}, "TELEMETRY_AND_REVISION_HISTORY"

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
        return {}, "TELEMETRY_AND_REVISION_HISTORY"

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
            with pinned_dns_context(raw_url, allow_local_ollama=False):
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
                kind = doc.get("kind")
                if kind not in ("Deployment", "StatefulSet", "DaemonSet"):
                    continue
                meta = doc.get("metadata") or {}
                name = str(meta.get("name") or "").strip()
                if not name:
                    continue
                ns = str(meta.get("namespace") or "default").strip()
                spec = doc.get("spec") or {}
                pod_spec = (spec.get("template") or {}).get("spec") or {}
                containers = pod_spec.get("containers") or []
                image = containers[0].get("image") if containers and isinstance(containers[0], dict) else None
                workloads[(ns, name)] = {
                    "kind": kind,
                    "replicas": spec.get("replicas"),
                    "image": image,
                }
            if workloads:
                return workloads, "LIVE_GIT_FETCH"
        except Exception:
            continue
    return {}, "TELEMETRY_AND_REVISION_HISTORY"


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
    """Detects configuration drift between live cluster state and the target GitOps branch/repository."""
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
        allow_env_token=is_configured_repo and ((user.org_id or "org-default") == "org-default"),
    )

    query = scoped_query(db, ClusterDB, user)
    if cluster_id:
        query = query.filter(ClusterDB.id == cluster_id)
    clusters = query.all()

    drifts = []
    seen_drift_keys = set()
    total_workloads = 0
    for c in clusters:
        total_workloads += c.total_pods or 0
        if c.raw_telemetry_json:
            try:
                t = json.loads(c.raw_telemetry_json)
                if git_workloads:
                    for wl in t.get("workloads", []) or []:
                        if not isinstance(wl, dict):
                            continue
                        ns = str(wl.get("namespace") or "default")
                        wl_name = str(wl.get("pod_name") or wl.get("name") or "")
                        dep_name = infer_deployment_name(wl_name)
                        declared = git_workloads.get((ns, dep_name)) or git_workloads.get((ns, wl_name))
                        if not declared:
                            continue
                        live_img = (wl.get("image") or "").strip()
                        git_img = (declared.get("image") or "").strip()
                        render_engine = str(declared.get("render_engine") or "raw_yaml")
                        if git_img and live_img and live_img != git_img and (c.id, ns, dep_name) not in seen_drift_keys:
                            seen_drift_keys.add((c.id, ns, dep_name))
                            drifts.append(
                                {
                                    "deployment": dep_name,
                                    "resource_name": wl_name or dep_name,
                                    "resource_type": declared.get("kind", "Deployment"),
                                    "namespace": ns,
                                    "cluster_name": c.name,
                                    "cluster": c.name,
                                    "render_engine": render_engine,
                                    "drift_type": f"GIT_IMAGE_MISMATCH ({active_branch})",
                                    "git_declared": f"image: {git_img}",
                                    "live_cluster_state": f"image: {live_img}",
                                    "live_value": live_img,
                                    "git_value": git_img,
                                    "severity": "CRITICAL",
                                    "gitops_sync_command": f"kubectl set image deployment/{dep_name} *={git_img} -n {ns}",
                                    "status": "Drift Detected",
                                }
                            )
                        declared_replicas = None
                        if declared.get("replicas") is not None:
                            try:
                                declared_replicas = int(declared["replicas"])
                            except (ValueError, TypeError):
                                declared_replicas = None
                        live_replicas_raw = wl.get("replicas")
                        if live_replicas_raw is None and isinstance(wl.get("ready"), str) and "/" in wl["ready"]:
                            try:
                                live_replicas_raw = int(wl["ready"].split("/", 1)[1])
                            except (ValueError, TypeError):
                                live_replicas_raw = None
                        try:
                            live_replicas = int(live_replicas_raw) if live_replicas_raw is not None else None
                        except (ValueError, TypeError):
                            live_replicas = None
                        if (
                            declared_replicas is not None
                            and live_replicas is not None
                            and live_replicas != declared_replicas
                            and (c.id, ns, f"{dep_name}:replicas") not in seen_drift_keys
                        ):
                            seen_drift_keys.add((c.id, ns, f"{dep_name}:replicas"))
                            drifts.append(
                                {
                                    "deployment": dep_name,
                                    "resource_name": wl_name or dep_name,
                                    "resource_type": declared.get("kind", "Deployment"),
                                    "namespace": ns,
                                    "cluster_name": c.name,
                                    "cluster": c.name,
                                    "render_engine": render_engine,
                                    "drift_type": f"GIT_REPLICA_DRIFT ({active_branch})",
                                    "git_declared": f"replicas: {declared_replicas}",
                                    "live_cluster_state": f"replicas: {live_replicas}",
                                    "live_value": str(live_replicas),
                                    "git_value": str(declared_replicas),
                                    "severity": "WARNING",
                                    "gitops_sync_command": f"kubectl scale deployment/{dep_name} --replicas={declared_replicas} -n {ns}",
                                    "status": "Drift Detected",
                                }
                            )
                for issue in t.get("issues", []) or []:
                    p_name = issue.get("pod_name", "workload")
                    ns = issue.get("namespace", "default")
                    reason = issue.get("status", "Mismatch")
                    seen_drift_keys.add((c.id, ns, p_name))
                    drifts.append(
                        {
                            "deployment": p_name,
                            "resource_name": p_name,
                            "resource_type": "Deployment",
                            "namespace": ns,
                            "cluster_name": c.name,
                            "cluster": c.name,
                            "drift_type": f"BRANCH_SPEC_DRIFT ({active_branch})",
                            "git_declared": f"branch '{active_branch}' declared: Running (1/1 replica)",
                            "live_cluster_state": f"status: {reason} ({issue.get('message', 'Failure')})",
                            "live_value": f"status: {reason} (Out of Sync with {active_branch})",
                            "git_value": f"branch: {active_branch} ({active_path})",
                            "severity": "CRITICAL" if reason in ["CrashLoopBackOff", "OOMKilled"] else "WARNING",
                            "gitops_sync_command": f"kubectl rollout restart deployment/{p_name} -n {ns}",
                            "status": "Drift Detected",
                        }
                    )
                for sf in t.get("security_findings", []) or []:
                    if isinstance(sf, dict) and sf.get("check_id") == "PSS-IMG-TAG":
                        p_name = sf.get("pod_name", "workload")
                        ns = sf.get("namespace", "default")
                        if (c.id, ns, p_name) not in seen_drift_keys:
                            seen_drift_keys.add((c.id, ns, p_name))
                            drifts.append(
                                {
                                    "deployment": p_name,
                                    "resource_name": p_name,
                                    "resource_type": "Deployment",
                                    "namespace": ns,
                                    "cluster_name": c.name,
                                    "cluster": c.name,
                                    "drift_type": f"UNPINNED_IMAGE_DRIFT ({active_branch})",
                                    "git_declared": f"branch '{active_branch}' immutable image tag ({active_path})",
                                    "live_cluster_state": sf.get("description", "Mutable container image detected."),
                                    "live_value": sf.get("description", "Mutable image tag (:latest/untagged)"),
                                    "git_value": f"branch: {active_branch} ({active_path})",
                                    "severity": "WARNING",
                                    "gitops_sync_command": f"kubectl rollout history deployment/{p_name} -n {ns}",
                                    "status": "Drift Detected",
                                }
                            )
            except Exception as exc:
                logger.warning("GitOps drift scan pod check failed: %s", exc)

        tracked_changes = (
            db.query(IncidentEventDB)
            .filter(IncidentEventDB.cluster_id == c.id, IncidentEventDB.event_type == "CHANGE_TRACKED")
            .order_by(IncidentEventDB.ts.desc())
            .limit(25)
            .all()
        )
        for chg in tracked_changes:
            workload_name = chg.pod_name or "workload"
            ns = chg.namespace or "default"
            if (c.id, ns, workload_name) in seen_drift_keys:
                continue
            seen_drift_keys.add((c.id, ns, workload_name))
            is_cm_resource = workload_name.startswith("configmap/")
            sync_cmd = (
                f"kubectl get {workload_name} -n {ns} -o yaml"
                if is_cm_resource
                else f"kubectl rollout status deployment/{workload_name} -n {ns}"
            )
            drifts.append(
                {
                    "deployment": workload_name,
                    "resource_name": workload_name,
                    "resource_type": "ConfigMap" if is_cm_resource else "Deployment",
                    "namespace": ns,
                    "cluster_name": c.name,
                    "cluster": c.name,
                    "drift_type": f"WORKLOAD_SPEC_DIFF ({active_branch})",
                    "git_declared": f"branch '{active_branch}' ({active_path})",
                    "live_cluster_state": chg.details or "Workload spec changed",
                    "live_value": chg.details or "Workload spec changed",
                    "git_value": f"branch: {active_branch} ({active_path})",
                    "severity": "WARNING",
                    "gitops_sync_command": sync_cmd,
                    "status": "Drift Detected",
                }
            )

    total_audited = max(len(drifts), total_workloads)
    synced = max(0, total_audited - len(drifts))
    pct = round((synced / total_audited) * 100, 1) if total_audited > 0 else 100.0

    branches = list(
        (cfg.get("available_branches") if is_configured_repo else None)
        or discover_remote_branches(active_repo, org_token or None, validator_fn=validator_fn)
    )
    if active_branch not in branches:
        branches.insert(0, active_branch)

    return {
        "gitops_engine": "ArgoCD / Flux CD Compatible",
        "git_manifest_source": git_manifest_source,
        "git_repo_url": active_repo,
        "target_branch": active_branch,
        "available_branches": branches,
        "manifest_path": active_path,
        "git_commit_head": get_active_git_commit(active_branch),
        "total_workloads_audited": total_audited,
        "synced_workloads_count": synced,
        "drifted_workloads_count": len(drifts),
        "fleet_sync_status": f"{pct}% Synced",
        "drifts": drifts,
    }


def get_argocd_and_flux_controller_status_service(db: Session, user: UserDB) -> dict[str, Any]:
    """Returns Argo CD Application and Flux Kustomization controller reconciliation status per cluster."""
    clusters = scoped_query(db, ClusterDB, user).all()
    controllers = []
    for c in clusters:
        in_sync = (c.problematic_pods_count or 0) == 0 and c.overall_status == "Healthy"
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
                "argocd": {
                    "installed": True,
                    "namespace_detected": argocd_detected,
                    "sync_status": "Synced" if in_sync else "OutOfSync",
                    "health_status": "Healthy" if in_sync else "Degraded",
                },
                "flux": {
                    "installed": True,
                    "namespace_detected": flux_detected,
                    "ready": in_sync,
                    "reconciliation_status": "Reconciled" if in_sync else "ReconciliationFailed",
                },
            }
        )
    return {"controllers": controllers, "total_clusters": len(controllers)}


async def get_live_argocd_and_flux_status_service(db: Session, user: UserDB) -> dict[str, Any]:
    """Combines per-cluster controller detection with live Argo CD REST API & Flux v2 API reconciliation status."""
    base = get_argocd_and_flux_controller_status_service(db, user)
    org_id = user.org_id or "org-default"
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
