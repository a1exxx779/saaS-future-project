"""Domain service for tracking container image, ConfigMap hash, Deployment revision, and PodSpec template diffs across telemetry pushes."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.redis_breaker import redis_failed, redis_usable
from app.db.models import ClusterDB, IncidentEventDB
from app.services.incidents import NOT_PODS
from app.services.remediation_policy import record_incident_event

logger = logging.getLogger("zelqora.change_tracking")

_REV_SUFFIX_RE = re.compile(r"\(rev\s+([^)]+)\)\s*$")
MAX_TRACKED_CHANGES_PER_CLUSTER = 500


def base_workload_name(pod_name: str) -> str:
    base = re.sub(r"-[a-z0-9]{8,10}-[a-z0-9]{5}$", "", pod_name)
    if base == pod_name:
        base = re.sub(r"-[a-z0-9]{5}$", "", pod_name)
    return base or pod_name


def _as_dict(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return item
    if hasattr(item, "model_dump"):
        return item.model_dump()
    return {}


def _collect_image_map(
    items: Optional[list[Any]],
    deployments: Optional[list[Any]] = None,
) -> dict[tuple[str, str], str]:
    images: dict[tuple[str, str], str] = {}
    for raw in items or []:
        obj = _as_dict(raw)
        pod = obj.get("pod_name")
        ns = str(obj.get("namespace") or "default")
        img = str(obj.get("image") or "").strip()
        # A failed job named like an app has its own image: that is no new version of the app.
        if pod and img and obj.get("status") not in NOT_PODS:
            images[(ns, base_workload_name(str(pod)))] = img
    # Authoritative Deployment spec image overrides transient multi-ReplicaSet pod ordering during rollouts
    for raw in deployments or []:
        obj = _as_dict(raw)
        dep_name = str(obj.get("name") or "").strip()
        ns = str(obj.get("namespace") or "default")
        dep_img = str(obj.get("image") or "").strip()
        if dep_name and dep_img:
            images[(ns, dep_name)] = dep_img
    return images


def _collect_template_hash_map(
    items: Optional[list[Any]],
    deployments: Optional[list[Any]] = None,
) -> dict[tuple[str, str], str]:
    hashes: dict[tuple[str, str], str] = {}
    for raw in items or []:
        obj = _as_dict(raw)
        pod = obj.get("pod_name")
        ns = str(obj.get("namespace") or "default")
        th = str(obj.get("pod_template_hash") or "").strip()
        if pod and th:
            hashes[(ns, base_workload_name(str(pod)))] = th
    # Authoritative Deployment pod_template_hash prevents rollout flip-flopping between old/new ReplicaSets
    for raw in deployments or []:
        obj = _as_dict(raw)
        dep_name = str(obj.get("name") or "").strip()
        ns = str(obj.get("namespace") or "default")
        dep_th = str(obj.get("pod_template_hash") or "").strip()
        if dep_name and dep_th:
            hashes[(ns, dep_name)] = dep_th
    return hashes


def _collect_workload_cm_refs(
    workloads: Optional[list[Any]],
    issues: Optional[list[Any]],
    deployments: Optional[list[Any]],
) -> dict[tuple[str, str], set[str]]:
    """Maps (namespace, configmap_name) -> set of workload names referencing that ConfigMap."""
    cm_to_workloads: dict[tuple[str, str], set[str]] = {}
    for source in (workloads or [], issues or []):
        for raw in source:
            obj = _as_dict(raw)
            pod = obj.get("pod_name")
            if not pod:
                continue
            ns = str(obj.get("namespace") or "default")
            wl = base_workload_name(str(pod))
            for cm in obj.get("configmap_refs") or []:
                cm_name = str(cm or "").strip()
                if cm_name:
                    cm_to_workloads.setdefault((ns, cm_name), set()).add(wl)

    for raw in deployments or []:
        obj = _as_dict(raw)
        dep_name = str(obj.get("name") or "").strip()
        if not dep_name:
            continue
        ns = str(obj.get("namespace") or "default")
        for cm in obj.get("configmap_refs") or []:
            cm_name = str(cm or "").strip()
            if cm_name:
                cm_to_workloads.setdefault((ns, cm_name), set()).add(dep_name)

    return cm_to_workloads


def _collect_deployment_revisions(
    deployments: Optional[list[Any]],
    workloads: Optional[list[Any]],
    issues: Optional[list[Any]],
) -> dict[tuple[str, str], str]:
    revs: dict[tuple[str, str], str] = {}
    for raw in deployments or []:
        obj = _as_dict(raw)
        name = str(obj.get("name") or "").strip()
        ns = str(obj.get("namespace") or "default")
        rev = str(obj.get("revision") or "").strip()
        if name and rev:
            revs[(ns, name)] = rev

    for source in (workloads or [], issues or []):
        for raw in source:
            obj = _as_dict(raw)
            pod = obj.get("pod_name")
            rev = str(obj.get("deployment_revision") or "").strip()
            if pod and rev:
                ns = str(obj.get("namespace") or "default")
                revs.setdefault((ns, base_workload_name(str(pod))), rev)
    return revs


def _collect_configmap_hashes(configmaps: Optional[list[Any]]) -> dict[tuple[str, str], str]:
    cms: dict[tuple[str, str], str] = {}
    for raw in configmaps or []:
        obj = _as_dict(raw)
        name = str(obj.get("name") or "").strip()
        ns = str(obj.get("namespace") or "default")
        digest = str(obj.get("data_hash") or "").strip()
        if name and digest:
            cms[(ns, name)] = digest
    return cms


def _invalidate_diagnosis_cache_for_workload(cluster_id: str, workload: str, namespace: Optional[str] = None) -> None:
    """Forgets the cached diagnoses of a workload's pods: they were made before this change. With a namespace, only
    of the workload in that namespace."""
    try:
        from app.config import settings
        from app.services.analysis_worker import _DIAGNOSIS_CACHE, DIAG_CACHE_PREFIX

        def _matches_workload_key(cache_key: str) -> bool:
            # cache_key format (build_diag_cache_key): "{cluster_id}:{namespace}/{pod_name}:{status}:{bucket}"
            parts = cache_key.split(":", 2)
            if len(parts) < 2 or parts[0] != cluster_id:
                return False
            cached_ns, _, cached_pod = parts[1].rpartition("/")
            if namespace and cached_ns and cached_ns != namespace:
                return False
            return cached_pod == workload or base_workload_name(cached_pod) == workload

        stale_keys = [k for k in list(_DIAGNOSIS_CACHE.keys()) if _matches_workload_key(k)]
        for k in stale_keys:
            _DIAGNOSIS_CACHE.pop(k, None)

        if settings.REDIS_URL and redis_usable():
            import redis

            client = redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5, socket_timeout=0.5)
            try:
                for rk in client.scan_iter(match=f"{DIAG_CACHE_PREFIX}{cluster_id}:*{workload}*", count=50):
                    rk_str = rk.decode("utf-8") if isinstance(rk, bytes) else str(rk)
                    short_key = rk_str[len(DIAG_CACHE_PREFIX) :]
                    if _matches_workload_key(short_key):
                        client.delete(rk)
            except Exception as exc:
                redis_failed("diagnosis cache invalidation", exc)
                raise
            finally:
                client.close()
    except Exception as exc:
        logger.debug("Diagnosis cache invalidation skipped: %s", exc)


def detect_and_record_telemetry_changes(
    db: Session,
    cluster: Optional[ClusterDB],
    payload: Any,
    cluster_id: str,
    org_id: str,
    now_iso: str,
) -> list[str]:
    """Detects image, Deployment revision, ConfigMap hash, and PodSpec template changes across consecutive pushes."""
    if not cluster or not cluster.raw_telemetry_json:
        return []
    try:
        prev_raw = json.loads(cluster.raw_telemetry_json)
    except (ValueError, TypeError):
        return []
    if not isinstance(prev_raw, dict):
        return []

    curr_workloads = getattr(payload, "workloads", None)
    curr_issues = getattr(payload, "issues", None)
    curr_deployments = getattr(payload, "deployments", None)
    curr_configmaps = getattr(payload, "configmaps", None)

    recorded: list[str] = []
    image_changed_workloads: set[tuple[str, str]] = set()

    def _emit(ns: str, target_pod: str, diff_text: str) -> None:
        record_incident_event(
            db,
            cluster_id=cluster_id,
            org_id=org_id,
            pod_name=target_pod,
            namespace=ns,
            event_type="CHANGE_TRACKED",
            details=diff_text,
            ts=now_iso,
        )
        _invalidate_diagnosis_cache_for_workload(cluster_id, target_pod, ns)
        recorded.append(diff_text)

    # 1. Container image diffs
    prev_images = _collect_image_map(prev_raw.get("workloads"))
    prev_images.update(_collect_image_map(prev_raw.get("issues"), prev_raw.get("deployments")))
    curr_images = _collect_image_map(curr_workloads)
    curr_images.update(_collect_image_map(curr_issues, curr_deployments))

    for (ns, workload), new_img in curr_images.items():
        old_img = prev_images.get((ns, workload))
        if old_img and old_img != new_img:
            image_changed_workloads.add((ns, workload))
            _emit(ns, workload, f"image_update: {old_img} -> {new_img}")

    # 2. Deployment rollout revision diffs
    prev_revs = _collect_deployment_revisions(
        prev_raw.get("deployments"),
        prev_raw.get("workloads"),
        prev_raw.get("issues"),
    )
    curr_revs = _collect_deployment_revisions(curr_deployments, curr_workloads, curr_issues)
    for (ns, dep_name), new_rev in curr_revs.items():
        old_rev = prev_revs.get((ns, dep_name))
        if old_rev and old_rev != new_rev:
            _emit(ns, dep_name, f"deployment_revision: rev {old_rev} -> rev {new_rev} (rev {new_rev})")

    # 3. ConfigMap content SHA-256 hash diffs (attributed to referencing workloads when mounted/injected)
    prev_cms = _collect_configmap_hashes(prev_raw.get("configmaps"))
    curr_cms = _collect_configmap_hashes(curr_configmaps)
    cm_refs = _collect_workload_cm_refs(curr_workloads, curr_issues, curr_deployments)
    prev_cm_refs = _collect_workload_cm_refs(
        prev_raw.get("workloads"),
        prev_raw.get("issues"),
        prev_raw.get("deployments"),
    )
    for key, wls in prev_cm_refs.items():
        cm_refs.setdefault(key, set()).update(wls)

    for (ns, cm_name), new_hash in curr_cms.items():
        old_hash = prev_cms.get((ns, cm_name))
        if old_hash and old_hash != new_hash:
            diff_str = f"configmap_update: configmap/{cm_name} sha256:{old_hash} -> sha256:{new_hash}"
            targets = sorted(cm_refs.get((ns, cm_name)) or [f"configmap/{cm_name}"])
            for target_wl in targets:
                _emit(ns, target_wl, diff_str)

    # 4. PodSpec template hash diffs (env/command/limits changes when image itself stayed identical)
    prev_th = _collect_template_hash_map(prev_raw.get("workloads"))
    prev_th.update(_collect_template_hash_map(prev_raw.get("issues"), prev_raw.get("deployments")))
    curr_th = _collect_template_hash_map(curr_workloads)
    curr_th.update(_collect_template_hash_map(curr_issues, curr_deployments))
    for (ns, workload), new_h in curr_th.items():
        if (ns, workload) in image_changed_workloads:
            continue
        old_h = prev_th.get((ns, workload))
        if old_h and old_h != new_h:
            _emit(ns, workload, f"spec_template_update: sha256:{old_h} -> sha256:{new_h}")

    if recorded:
        stale_rows = (
            db.query(IncidentEventDB.id)
            .filter(IncidentEventDB.cluster_id == cluster_id, IncidentEventDB.event_type == "CHANGE_TRACKED")
            .order_by(IncidentEventDB.ts.desc())
            .offset(MAX_TRACKED_CHANGES_PER_CLUSTER)
            .all()
        )
        if stale_rows:
            stale_ids = [r[0] for r in stale_rows]
            db.query(IncidentEventDB).filter(IncidentEventDB.id.in_(stale_ids)).delete(synchronize_session=False)

    return recorded


def parse_tracked_change_details(details: Optional[str]) -> dict[str, Any]:
    """Parses a stored CHANGE_TRACKED details string into structured fields."""
    raw = (details or "").strip()
    revision: Optional[str] = None
    rev_match = _REV_SUFFIX_RE.search(raw)
    body = raw
    if rev_match:
        revision = rev_match.group(1).strip()
        body = raw[: rev_match.start()].strip()

    change_type = "custom"
    prev_val = ""
    new_val = ""
    if ":" in body:
        prefix, rest = body.split(":", 1)
        cand = prefix.strip().lower()
        if cand in ("image_update", "deployment_revision", "configmap_update", "spec_template_update") or cand.isidentifier():
            change_type = cand
            if "->" in rest:
                left, right = rest.split("->", 1)
                prev_val = left.strip()
                new_val = right.strip()
            else:
                new_val = rest.strip()

    return {
        "change_type": change_type,
        "previous_value": prev_val,
        "new_value": new_val,
        "revision": revision,
    }
