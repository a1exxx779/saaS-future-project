"""Where running workloads differ from the manifests in a connected Git repository, and the status of Argo CD and Flux."""

from __future__ import annotations

import json
import logging
import re
import shlex
from typing import Any, Callable, Optional

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.cluster_access import allowed_clusters
from app.core.egress import validate_outbound_url
from app.core.rbac import scoped_query
from app.db.models import ClusterDB, UserDB
from app.services.connected_repositories import ConnectedRepository, repositories_for, same_address, validate_gitops_repo_url
from app.services.git_manifests import read_manifests
from app.services.git_repository import discover_remote_branches, open_repository
from app.services.gitops_controllers_service import (
    fetch_live_argocd_applications,
    fetch_live_flux_resources,
    get_org_gitops_controllers_raw,
)
from app.services.kustomize_render import split_image

logger = logging.getLogger(__name__)

# What `git_status` says about the comparison.
GIT_NOT_CONNECTED = "NOT_CONNECTED"  # no repository is connected: nothing was compared
GIT_NOT_READ = "NOT_READ"  # connected, but no manifest could be read from it: nothing was compared
GIT_READ = "READ"
MAX_UNREAD_SHOWN = 10
NOT_BY_CLUSTER = "Not shown: this list covers every cluster, and you see only the ones an admin chose for you."


def _whole_number(value: Any) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (ValueError, TypeError):
        return None


# What Kubernetes adds to a workload's name to name its pods.
_POD_SUFFIX = {"Deployment": r"-[a-z0-9]{1,10}-[a-z0-9]{5}", "StatefulSet": r"-[0-9]+", "DaemonSet": r"-[a-z0-9]{5}"}


def _live_workload(telemetry: dict[str, Any], ns: str, name: str, kind: str) -> Optional[dict[str, Any]]:
    """The image a workload runs and the number of copies asked for. None when it isn't running.

    They come from the agent's own lists. An agent before 1.22.0 names StatefulSets and DaemonSets without them: those are
    known by their pods, which tell the image but not the number of copies (a pod's "1/1" counts its containers)."""
    listed = telemetry.get("deployments") if kind == "Deployment" else telemetry.get("workload_revisions")
    reported = next(
        (
            w for w in listed or []
            if isinstance(w, dict) and w.get("name") == name and (w.get("namespace") or "default") == ns
            and (w.get("kind") or "Deployment") == kind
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
    if reported is None and pod is None:
        return None
    return {
        "image": str((reported or {}).get("image") or (pod or {}).get("image") or "").strip(),
        "replicas": _whole_number((reported or {}).get("replicas")),
    }


def _running(telemetry: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """The workloads the agent lists: (kind, namespace, name, image)."""
    listed = [*(telemetry.get("deployments") or []), *(telemetry.get("workload_revisions") or [])]
    return list(dict.fromkeys(
        (str(w.get("kind") or "Deployment"), str(w.get("namespace") or "default"), str(w.get("name") or ""), str(w.get("image") or ""))
        for w in listed if isinstance(w, dict) and w.get("name")
    ))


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
    live_image = live["image"]
    # The agent reports one container's image. The same one in Git needn't come first there: a patch or a sidecar moves it.
    containers = declared.get("containers") or [("", "")]
    container, git_image = next(
        (c for c in containers if split_image(c[1])[0] == split_image(live_image)[0]), containers[0]
    )
    if git_image and live_image and live_image != git_image:
        container = container or "*"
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


def _repository_to_compare(
    connected: list[ConnectedRepository], user: UserDB, repository_id: Optional[str], repo_url: Optional[str]
) -> Optional[ConnectedRepository]:
    """The connected repository that is asked for. None: none is connected, or an admin compares with another address."""
    if repository_id:
        if found := next((r for r in connected if r.id == repository_id), None):
            return found
        raise HTTPException(status_code=404, detail="This repository isn't connected any more.")
    if repo_url and repo_url.strip():
        if found := next((r for r in connected if same_address(r.url) == same_address(repo_url)), None):
            return found
        if (getattr(user, "role", None) or "viewer").lower() != "admin":
            raise HTTPException(status_code=403, detail="Only organization admins can override repo_url on GitOps drift queries.")
        return None
    if len(connected) > 1:
        raise HTTPException(status_code=400, detail="Several repositories are connected: say which one to compare with, as repository_id.")
    return connected[0] if connected else None


def detect_gitops_drift_service(
    db: Session,
    *,
    user: UserDB,
    repository_id: Optional[str] = None,
    cluster_id: Optional[str] = None,
    branch: Optional[str] = None,
    repo_url: Optional[str] = None,
    manifest_path: Optional[str] = None,
    http_get_fn: Callable[..., Any] = httpx.get,
    validator_fn: Callable[..., str] = validate_outbound_url,
) -> dict[str, Any]:
    """Compares running workloads with the manifests in one Git repository of the organization, in the clusters it belongs to.

    `repository_id` can be left out while only one is connected. Only what was read from Git is reported. Without a
    repository, or when it can't be read, `git_status` says so, there are no drifts and no sync score. Failing pods aren't
    drift: they are on the Incidents page."""
    org_id = user.org_id
    connected = _repository_to_compare(repositories_for(db, user), user, repository_id, repo_url)
    active_repo = connected.url if connected else (repo_url or "").strip()
    if active_repo and not connected:
        try:
            active_repo = validate_gitops_repo_url(active_repo, validator_fn=validator_fn)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    active_branch = (branch or (connected.branch if connected else "main")).strip()
    active_path = (manifest_path or (connected.folder if connected else "")).strip()
    # A slow Git server can take many seconds: meanwhile the database connection is free for other requests.
    db.rollback()
    manifests = read_manifests(
        active_repo,
        active_branch,
        active_path,
        http_get_fn=http_get_fn,
        auth_token=connected.token if connected else "",
        allow_env_token=connected is not None and org_id == "org-default",
        validator_fn=validator_fn,
        open_repository_fn=open_repository,
    )
    git_workloads = manifests.workloads

    drifts: list[dict[str, Any]] = []
    compared = drifted = 0
    if git_workloads:
        query = scoped_query(db, ClusterDB, user)
        if cluster_id:
            query = query.filter(ClusterDB.id == cluster_id)
        for c in query.all():
            if connected and not connected.covers(c.id):
                continue
            try:
                telemetry = json.loads(c.raw_telemetry_json or "{}")
            except ValueError as exc:
                logger.warning("GitOps drift: the telemetry of cluster %s is unreadable: %s", c.id, exc)
                continue
            for (ns, name), declared in manifests.running_in(_running(telemetry)).items():
                live = _live_workload(telemetry, ns, name, str(declared.get("kind") or "Deployment"))
                if live is None:
                    continue
                compared += 1
                found = _workload_drifts(c, ns, name, declared, live, active_branch)
                drifted += 1 if found else 0
                drifts.extend(found)

    if connected:
        branches = list(connected.branches)
    else:
        branches = discover_remote_branches(active_repo, None, validator_fn=validator_fn) if active_repo else []
    if active_repo and active_branch not in branches:
        branches.insert(0, active_branch)

    synced = compared - drifted
    return {
        "gitops_engine": "ArgoCD / Flux CD Compatible",
        "git_status": GIT_READ if git_workloads else (GIT_NOT_READ if active_repo else GIT_NOT_CONNECTED),
        "git_manifest_source": manifests.source,
        # Why nothing could be read, and what was left out of a comparison: both in words for the page.
        "git_problem": manifests.problem if active_repo else None,
        "git_unread": manifests.unread[:MAX_UNREAD_SHOWN],
        "git_unread_count": len(manifests.unread),
        "repository_id": connected.id if connected else None,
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
    # One Argo CD or Flux can deploy to many clusters, and its answer doesn't say which of ZELQORA's they are.
    not_shown = NOT_BY_CLUSTER if allowed_clusters(user) is not None else None

    argocd_live: dict[str, Any] = {
        "enabled": cfg["argocd_enabled"],
        "connected": False,
        "total": 0,
        "out_of_sync_count": 0,
        "applications": [],
        "error": not_shown if cfg["argocd_enabled"] else None,
    }
    if not not_shown and cfg["argocd_enabled"] and cfg["argocd_url"]:
        res = await fetch_live_argocd_applications(cfg["argocd_url"], cfg["argocd_token"])
        argocd_live.update(res)

    flux_live: dict[str, Any] = {
        "enabled": cfg["flux_enabled"],
        "connected": False,
        "total": 0,
        "failed_count": 0,
        "resources": [],
        "error": not_shown if cfg["flux_enabled"] else None,
    }
    if not not_shown and cfg["flux_enabled"] and cfg["flux_url"]:
        res = await fetch_live_flux_resources(cfg["flux_url"], cfg["flux_token"], cfg["flux_namespace"])
        flux_live.update(res)

    return {
        **base,
        "org_id": org_id,
        "argocd_live": argocd_live,
        "flux_live": flux_live,
    }
