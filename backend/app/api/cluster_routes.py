import hashlib
import json
import logging
import os
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.telemetry_routes import broadcaster
from app.core.cache import clusters_list_key, response_cache
from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.egress import is_strict_environment
from app.core.rbac import get_scoped_cluster, require_role, scoped_query
from app.core.time_utils import format_utc_display, parse_utc_datetime
from app.db.database import get_db
from app.db.models import (
    ClusterDB,
    ClusterTokenDB,
    IncidentDB,
    IncidentEventDB,
    IncidentMemoryDB,
    RemediationActionDB,
    RemediationPolicyDB,
    TelemetrySnapshotDB,
    UserDB,
)
from app.k8s.collector import (
    K8sClusterCollector,
    sanitize_and_validate_kubeconfig,
    validate_kubeconfig_connection,
)
from app.models.schemas import (
    ClusterOverview,
    ClusterTokenResponse,
    NamespaceUsage,
    NodeStatus,
    PodIssue,
    WorkloadSummary,
)
from app.services.ai_copilot import diagnose_pod_issue
from app.services.ai_learning import enrich_deterministic_diagnosis_with_memory
from app.services.alerting import remove_cluster_from_destinations
from app.services.analysis_worker import get_cached_diagnosis
from app.services.audit import get_client_ip, record_audit_event
from app.services.direct_collection import (
    KUBECONFIG_CLUSTERS_OFF,
    awaiting_collection_overview,
    is_direct_cluster,
    kubeconfig_clusters_enabled,
    store_overview,
)
from app.services.fix_planner import attach_fix_plans
from app.services.metrics_trend import generate_24h_metrics_trend
from app.services.plans import require_room_for_clusters

router = APIRouter()
public_router = APIRouter()


class ClusterAddRequest(BaseModel):
    name: str
    provider: str = "Azure AKS"
    kubeconfig_content: Optional[str] = None
    is_mock: bool = True
    connection_mode: Optional[str] = None


@router.post("/clusters/validate")
def validate_cluster_credentials(req: ClusterAddRequest, user: UserDB = Depends(require_role("operator"))):
    """Pre-flight connection probe to test Kubeconfig validity and network reachability without saving to database."""
    if not req.is_mock and not kubeconfig_clusters_enabled():
        # The probe connects to whatever server the kubeconfig names: off with kubeconfig clusters.
        raise HTTPException(status_code=403, detail=KUBECONFIG_CLUSTERS_OFF)
    if req.is_mock:
        return {
            "ok": True,
            "code": "MOCK_VALID",
            "message": "Simulated Demo mode enabled. No remote API connection required.",
            "server_version": "v1.29.0 (Simulated)",
        }

    if not req.kubeconfig_content or not req.kubeconfig_content.strip():
        return {
            "ok": False,
            "code": "EMPTY_KUBECONFIG",
            "error": "Kubeconfig content is empty.",
            "suggestion": "Please paste your Kubeconfig YAML or use the Outbound Push Agent.",
        }

    return validate_kubeconfig_connection(req.kubeconfig_content)


@public_router.get("/health")
def health_check():
    from app.config import settings

    return {"status": "healthy", "service": settings.PROJECT_NAME, "timestamp": datetime.now(timezone.utc).isoformat()}


def _build_overview_from_telemetry(c: ClusterDB, telemetry: dict, token_pfx: Optional[str]) -> ClusterOverview:
    """Builds a ClusterOverview response DTO from stored JSON telemetry without dropping agent metadata."""
    return ClusterOverview(
        cluster_id=c.id,
        name=c.name,
        provider=c.provider,
        overall_status=c.overall_status,
        total_nodes=c.total_nodes,
        ready_nodes=c.ready_nodes,
        total_pods=c.total_pods,
        problematic_pods_count=c.problematic_pods_count,
        nodes=[NodeStatus(**n) for n in (telemetry.get("nodes") or []) if isinstance(n, dict)],
        issues=[PodIssue(**i) for i in (telemetry.get("issues") or []) if isinstance(i, dict)],
        namespaces=[NamespaceUsage(**ns) for ns in (telemetry.get("namespaces") or []) if isinstance(ns, dict)],
        workloads=[WorkloadSummary(**w) for w in (telemetry.get("workloads") or []) if isinstance(w, dict)],
        deployments=[d for d in (telemetry.get("deployments") or []) if isinstance(d, dict)],
        configmaps=[cm for cm in (telemetry.get("configmaps") or []) if isinstance(cm, dict)],
        security_findings=[sf for sf in (telemetry.get("security_findings") or []) if isinstance(sf, dict)],
        pvcs=[p for p in (telemetry.get("pvcs") or []) if isinstance(p, dict)],
        last_checked_at=format_utc_display(c.last_telemetry_pushed_at) or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        agent_version=telemetry.get("agent_version"),
        token_prefix=token_pfx,
        is_mock=c.is_mock,
        connection_mode=c.connection_mode,
    )


def _stored_overview(c: ClusterDB, token_pfx: Optional[str]) -> ClusterOverview:
    """A cluster's overview from what is stored: the agent's last push, or the worker's last collection of a
    kubeconfig cluster. Never calls the cluster, so a slow or unreachable one can't hold up the request."""
    if c.raw_telemetry_json:
        try:
            return _build_overview_from_telemetry(c, json.loads(c.raw_telemetry_json), token_pfx)
        except Exception as exc:
            logging.getLogger(__name__).warning("Stored telemetry of cluster %s is unreadable: %s", c.id, exc)
    if is_direct_cluster(c):
        return awaiting_collection_overview(c, token_pfx)
    # Demo and agent clusters: built locally, without a network call.
    kc_str = "agent-push" if c.connection_mode == "agent-push" else decrypt_secret(c.kubeconfig_content)
    overview = K8sClusterCollector(kubeconfig_str=kc_str, is_mock=c.is_mock).get_cluster_overview(cluster_id=c.id, name=c.name)
    overview.provider = c.provider or overview.provider
    overview.token_prefix = token_pfx
    return overview


CLUSTERS_PAGE_DEFAULT = 100
CLUSTERS_PAGE_MAX = 500


def _set_page_headers(request: Request, response: Response, total: int, limit: int, offset: int) -> None:
    response.headers["X-Total-Count"] = str(total)
    if offset + limit < total:
        next_query = urlencode({"limit": limit, "offset": offset + limit})
        response.headers["Link"] = f'<{request.url.path}?{next_query}>; rel="next"'


@router.get("/clusters", response_model=list[ClusterOverview])
def list_clusters(
    request: Request,
    response: Response,
    limit: int = Query(CLUSTERS_PAGE_DEFAULT, ge=1, le=CLUSTERS_PAGE_MAX, description="Clusters per page."),
    offset: int = Query(0, ge=0, description="Clusters to skip."),
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("viewer")),
):
    """One page of the org's clusters, oldest first. `X-Total-Count` gives the number of clusters and, when
    there are more, `Link: <...>; rel="next"` the next page."""
    cache_key = clusters_list_key(user.org_id, f"{offset}:{limit}")
    cached = response_cache.get(cache_key)
    if cached is not None:
        _set_page_headers(request, response, cached["total"], limit, offset)
        return cached["items"]

    query = scoped_query(db, ClusterDB, user)
    total = query.count()
    clusters_db = query.order_by(ClusterDB.created_at, ClusterDB.id).offset(offset).limit(limit).all()

    overviews = []
    for c in clusters_db:
        token_pfx = c.token.token_prefix if c.token and not c.token.is_revoked else None
        overview = _stored_overview(c, token_pfx)

        # Heartbeat Liveness Sentinel for Outbound Agent Clusters (> 45s since last push). Shown in the response only:
        # the poller stores the status (and alerts once it changes). Storing it here could replace a push that arrived
        # while the page loaded, and would make the poller see no change, so the Offline alert was never sent.
        if not c.is_mock and (c.connection_mode == "agent-push" or c.kubeconfig_content == "agent-push") and c.last_telemetry_pushed_at:
            try:
                pushed_dt = parse_utc_datetime(c.last_telemetry_pushed_at)
                if pushed_dt is None:
                    raise ValueError("Empty last_telemetry_pushed_at")

                age_sec = (datetime.now(timezone.utc) - pushed_dt).total_seconds()
                if age_sec > 45:
                    overview.overall_status = "Warning" if age_sec < 90 else "Offline"
                    disconnect_issue = PodIssue(
                        namespace="zelqora-agent",
                        pod_name="outbound-daemon",
                        status="HeartbeatLost" if age_sec < 90 else "Offline",
                        reason="Agent Disconnected" if age_sec < 90 else "Cluster Dormant",
                        message=f"No telemetry received for {int(age_sec)}s. Environment is dormant or agent.py is stopped.",
                        restart_count=0
                    )
                    overview.issues.insert(0, disconnect_issue)
                    if overview.overall_status != "Offline":
                        overview.problematic_pods_count = max(overview.problematic_pods_count, 1)
            except Exception as exc:
                logging.getLogger(__name__).warning("Cluster overview enrichment failed: %s", exc)

        overviews.append(attach_fix_plans(overview))

    response_cache.set(cache_key, {"total": total, "items": overviews}, ttl_seconds=5)
    _set_page_headers(request, response, total, limit, offset)
    return overviews


@router.get("/clusters/connection-options")
def cluster_connection_options(user: UserDB = Depends(require_role("viewer"))):
    """How a cluster may be connected here. Onboarding offers the kubeconfig option only when it is allowed (off on
    the hosted service, where the agent is the only way to connect a real cluster; v4 item 27). Registered before
    /clusters/{cluster_id} so the path isn't read as a cluster ID."""
    return {"kubeconfig_clusters": kubeconfig_clusters_enabled()}


# 1-Click Multi-Context Kubeconfig Auto-Discovery
@router.get("/clusters/discover")
def discover_local_kubeconfig_clusters(user: UserDB = Depends(require_role("operator"))):
    """Scans ~/.kube/config for available contexts and returns discoverable clusters (local/dev only unless explicitly enabled)."""
    local_disc_enabled = os.getenv("LOCAL_DISCOVERY_ENABLED", "false").strip().lower() in ("1", "true", "yes")
    if is_strict_environment() and not local_disc_enabled:
        raise HTTPException(
            status_code=403,
            detail="Local server kubeconfig discovery is disabled in non-development environments.",
        )
    if not kubeconfig_clusters_enabled():
        raise HTTPException(status_code=403, detail=KUBECONFIG_CLUSTERS_OFF)
    home_dir = Path.home()
    kubeconfig_path = home_dir / ".kube" / "config"

    discovered = []
    if kubeconfig_path.exists():
        try:
            import yaml

            with open(kubeconfig_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
                contexts = data.get("contexts", [])
                current_ctx = data.get("current-context", "")

                for ctx in contexts:
                    ctx_name = ctx.get("name", "unknown")
                    cluster_ref = ctx.get("context", {}).get("cluster", ctx_name)
                    user_ref = ctx.get("context", {}).get("user", "default-user")

                    provider = "Local Cluster"
                    if "aks" in ctx_name.lower():
                        provider = "Azure AKS"
                    elif "eks" in ctx_name.lower():
                        provider = "AWS EKS"
                    elif "gke" in ctx_name.lower():
                        provider = "Google GKE"
                    elif "aro" in ctx_name.lower() or "openshift" in ctx_name.lower():
                        provider = "Red Hat OpenShift (ARO)"
                    elif "kind" in ctx_name.lower() or "minikube" in ctx_name.lower():
                        provider = "Kind / Minikube"

                    discovered.append(
                        {
                            "context_name": ctx_name,
                            "cluster_ref": cluster_ref,
                            "user": user_ref,
                            "provider": provider,
                            "is_current": (ctx_name == current_ctx),
                            "status": "Ready to Connect",
                        }
                    )
        except Exception as exc:
            logging.getLogger(__name__).warning("Cluster telemetry parsing failed: %s", exc)

    return {"count": len(discovered), "kubeconfig_found": kubeconfig_path.exists(), "discovered_clusters": discovered}


@router.get("/clusters/{cluster_id}", response_model=ClusterOverview)
def get_cluster_detail(cluster_id: str, db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    cache_key = f"cluster_detail_{user.org_id}_{cluster_id}"
    cached = response_cache.get(cache_key)
    if cached:
        return cached

    cluster = get_scoped_cluster(db, cluster_id, user)

    token_pfx = cluster.token.token_prefix if cluster.token and not cluster.token.is_revoked else None
    overview = _stored_overview(cluster, token_pfx)

    for issue in overview.issues:
        # Step 13: GET /clusters/{id} reads stored/cached diagnoses (zero LLM calls on GET path)
        if issue.root_cause and issue.suggested_action:
            continue

        diag = get_cached_diagnosis(cluster_id, issue.pod_name, issue.status, issue.restart_count, issue.namespace)
        if not diag:
            diag = diagnose_pod_issue(
                pod_name=issue.pod_name,
                namespace=issue.namespace,
                status=issue.status,
                last_reason=issue.last_reason,
                message=issue.message,
                container_name=issue.container_name,
                log_tail=issue.log_tail,
                recent_events=issue.recent_events,
            )
            enrich_deterministic_diagnosis_with_memory(
                db,
                diag,
                issue.status,
                issue.last_reason,
                issue.message,
                org_id=cluster.org_id,
            )

        issue.root_cause = diag.get("root_cause")
        issue.suggested_action = diag.get("suggested_action")
        issue.kubectl_fix_cmd = diag.get("kubectl_fix_cmd")
        br = diag.get("blast_radius")
        issue.blast_radius = br if isinstance(br, list) else ([br] if br else [])
        issue.confidence_score = diag.get("confidence_score")
        issue.ai_provider = diag.get("ai_provider")
        issue.ai_checks = diag.get("checks")

    attach_fix_plans(overview)
    response_cache.set(cache_key, overview, ttl_seconds=10)
    return overview


@router.post("/clusters", response_model=ClusterOverview)
def register_cluster(
    req: ClusterAddRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    # Resolve explicit connection_mode instead of overloading kubeconfig_content
    raw_kc = (req.kubeconfig_content or "").strip()
    conn_mode = req.connection_mode or ("mock" if req.is_mock else ("agent-push" if raw_kc == "agent-push" else "direct"))

    # A real cluster connects through the agent unless kubeconfig clusters are enabled (v4 item 27).
    if not req.is_mock and conn_mode != "agent-push" and not kubeconfig_clusters_enabled():
        raise HTTPException(status_code=403, detail=KUBECONFIG_CLUSTERS_OFF)

    # Pre-flight validation when live direct-kubeconfig mode is requested (skip for outbound agent-push clusters)
    if not req.is_mock and conn_mode != "agent-push":
        if not raw_kc:
            raise HTTPException(
                status_code=400,
                detail="Kubeconfig content is required for live cluster registration. To test without credentials, enable Simulated Demo mode.",
            )

        val_result = validate_kubeconfig_connection(req.kubeconfig_content)
        if not val_result["ok"]:
            raise HTTPException(
                status_code=422,
                detail=f"Pre-flight probe failed [{val_result.get('code', 'ERROR')}]: {val_result.get('error')} — {val_result.get('suggestion', '')}",
            )

    sanitized_kc_yaml: Optional[str] = None
    if not req.is_mock and conn_mode == "direct":
        import yaml

        sanitized_dict, _ = sanitize_and_validate_kubeconfig(req.kubeconfig_content or "")
        sanitized_kc_yaml = yaml.safe_dump(sanitized_dict)

    if not req.is_mock:
        require_room_for_clusters(db, user.org_id)

    new_id = f"cluster-{uuid.uuid4().hex[:8]}"
    # Only a kubeconfig cluster keeps its kubeconfig: a demo or agent cluster never uses one, so none is stored.
    stored_kubeconfig = (
        None
        if req.is_mock or conn_mode == "agent-push" or not raw_kc
        else encrypt_secret(sanitized_kc_yaml or req.kubeconfig_content)
    )

    new_cluster = ClusterDB(
        id=new_id,
        owner_id=user.id,
        org_id=user.org_id,
        name=req.name,
        provider=req.provider,
        connection_mode=conn_mode,
        kubeconfig_content=stored_kubeconfig,
        is_mock=req.is_mock,
        overall_status="Healthy",
    )
    db.add(new_cluster)

    # Issue unique cryptographically secure dynamic token for agent connection
    raw_token = f"zq_live_{secrets.token_urlsafe(24)}"
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    token_prefix = raw_token[:12] + "..."

    token_rec = ClusterTokenDB(
        cluster_id=new_id,
        token_hash=token_hash,
        token_prefix=token_prefix,
        created_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        is_revoked=False,
    )
    db.add(token_rec)
    collector = K8sClusterCollector(
        kubeconfig_str="agent-push" if conn_mode == "agent-push" else (sanitized_kc_yaml or req.kubeconfig_content),
        is_mock=new_cluster.is_mock,
    )
    overview = collector.get_cluster_overview(cluster_id=new_id, name=req.name)
    overview.agent_token = raw_token
    overview.token_prefix = token_prefix
    overview.connection_mode = conn_mode

    # Demo clusters keep this overview; a kubeconfig cluster shows it until the worker's next collection. (Agent
    # clusters wait for their agent's first push.) The agent token is never stored with it.
    if new_cluster.is_mock or is_direct_cluster(new_cluster):
        store_overview(new_cluster, overview, None if new_cluster.is_mock else datetime.now(timezone.utc).isoformat())

    db.commit()
    response_cache.invalidate_cluster(new_id, user.org_id)

    record_audit_event(
        db,
        action="CLUSTER_REGISTER",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=new_id,
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"name={req.name}, mode={conn_mode}",
    )

    broadcaster.publish_nowait({
        "event": "CLUSTER_CREATED",
        "org_id": user.org_id,
        "cluster_id": new_id,
        "cluster_name": req.name,
        "cluster_data": overview.model_dump(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })

    return overview



@router.get("/clusters/{cluster_id}/token", response_model=ClusterTokenResponse)
def get_cluster_token_info(
    cluster_id: str,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Retrieve security metadata and prefix for a cluster's agent token."""
    get_scoped_cluster(db, cluster_id, user)

    token_rec = db.query(ClusterTokenDB).filter(
        ClusterTokenDB.cluster_id == cluster_id,
        ClusterTokenDB.is_revoked.is_(False),
    ).first()

    if not token_rec:
        raw_token = f"zq_live_{secrets.token_urlsafe(24)}"
        token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
        token_prefix = raw_token[:12] + "..."
        token_rec = ClusterTokenDB(
            cluster_id=cluster_id,
            token_hash=token_hash,
            token_prefix=token_prefix,
            created_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            is_revoked=False,
        )
        db.add(token_rec)
        db.commit()
        return ClusterTokenResponse(
            cluster_id=cluster_id,
            token_prefix=token_prefix,
            agent_token=raw_token,
            created_at=token_rec.created_at,
            last_used_at=None,
            is_revoked=False,
        )

    return ClusterTokenResponse(
        cluster_id=cluster_id,
        token_prefix=token_rec.token_prefix,
        agent_token=None,
        created_at=token_rec.created_at,
        last_used_at=token_rec.last_used_at,
        is_revoked=token_rec.is_revoked,
    )


@router.post("/clusters/{cluster_id}/token/rotate", response_model=ClusterTokenResponse)
def rotate_cluster_token(
    cluster_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Revoke existing cluster agent token and generate a fresh cryptographic token."""
    get_scoped_cluster(db, cluster_id, user)

    raw_token = f"zq_live_{secrets.token_urlsafe(24)}"
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    token_prefix = raw_token[:12] + "..."

    token_rec = db.query(ClusterTokenDB).filter(ClusterTokenDB.cluster_id == cluster_id).first()
    if not token_rec:
        token_rec = ClusterTokenDB(
            cluster_id=cluster_id,
            token_hash=token_hash,
            token_prefix=token_prefix,
            created_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            is_revoked=False,
        )
        db.add(token_rec)
    else:
        token_rec.token_hash = token_hash
        token_rec.token_prefix = token_prefix
        token_rec.created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        token_rec.last_used_at = None
        token_rec.is_revoked = False

    db.commit()
    response_cache.invalidate_cluster(cluster_id, user.org_id)

    record_audit_event(
        db,
        action="TOKEN_ROTATE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=cluster_id,
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"prefix={token_prefix}",
    )

    return ClusterTokenResponse(
        cluster_id=cluster_id,
        token_prefix=token_prefix,
        agent_token=raw_token,
        created_at=token_rec.created_at,
        last_used_at=None,
        is_revoked=False,
    )



@router.delete("/clusters")
def delete_all_clusters(
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Bulk disconnect and remove all clusters and their telemetry records from the fleet."""
    clusters = scoped_query(db, ClusterDB, user).all()
    cluster_ids = [c.id for c in clusters]
    if cluster_ids:
        db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id.in_(cluster_ids)).delete(synchronize_session=False)
        db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id.in_(cluster_ids)).delete(synchronize_session=False)
        db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id.in_(cluster_ids)).delete(synchronize_session=False)
        db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id.in_(cluster_ids)).delete(synchronize_session=False)
        remove_cluster_from_destinations(db, user.org_id, cluster_ids)
        db.query(IncidentMemoryDB).filter(IncidentMemoryDB.cluster_id.in_(cluster_ids)).delete(synchronize_session=False)
        db.query(IncidentDB).filter(IncidentDB.cluster_id.in_(cluster_ids)).delete(synchronize_session=False)

    count = len(clusters)
    for c in clusters:
        db.delete(c)

    db.commit()
    for cid in cluster_ids:
        response_cache.invalidate_cluster(cid, user.org_id)

    record_audit_event(
        db,
        action="CLUSTER_DELETE_ALL",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target="all",
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"deleted_count={count}",
    )

    broadcaster.publish_nowait({
        "event": "CLUSTER_DELETED",
        "org_id": user.org_id,
        "cluster_id": "all",
        "cluster_name": "all",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })

    return {
        "status": "ALL_DELETED",
        "deleted_count": count,
        "message": f"Successfully removed all {count} cluster(s) from ZELQORA fleet.",
    }


@router.delete("/clusters/{cluster_id}")
def delete_cluster(
    cluster_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Disconnect and remove a cluster and its associated incident records from the fleet database."""
    cluster = get_scoped_cluster(db, cluster_id, user)

    cluster_name = cluster.name
    db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster_id).delete(synchronize_session=False)
    db.query(TelemetrySnapshotDB).filter(TelemetrySnapshotDB.cluster_id == cluster_id).delete(synchronize_session=False)
    db.query(RemediationPolicyDB).filter(RemediationPolicyDB.cluster_id == cluster_id).delete(synchronize_session=False)
    db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cluster_id).delete(synchronize_session=False)
    remove_cluster_from_destinations(db, cluster.org_id, [cluster_id])
    db.query(IncidentMemoryDB).filter(IncidentMemoryDB.cluster_id == cluster_id).delete(synchronize_session=False)
    db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster_id).delete(synchronize_session=False)
    db.delete(cluster)
    db.commit()
    response_cache.invalidate_cluster(cluster_id, user.org_id)

    record_audit_event(
        db,
        action="CLUSTER_DELETE",
        org_id=user.org_id,
        actor_id=user.id,
        actor_email=user.email,
        target=cluster_id,
        result="SUCCESS",
        ip_address=get_client_ip(request),
        details=f"name={cluster_name}",
    )


    broadcaster.publish_nowait({
        "event": "CLUSTER_DELETED",
        "org_id": user.org_id,
        "cluster_id": cluster_id,
        "cluster_name": cluster_name,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })

    return {
        "status": "DELETED",
        "cluster_id": cluster_id,
        "cluster_name": cluster_name,
        "message": f"Cluster '{cluster_name}' successfully removed from ZELQORA fleet.",
    }



@router.get("/clusters/{cluster_id}/events")
def get_cluster_events(cluster_id: str, db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    cluster = get_scoped_cluster(db, cluster_id, user)
    events = []

    persisted_events = (
        scoped_query(db, IncidentEventDB, user)
        .filter(IncidentEventDB.cluster_id == cluster_id)
        .order_by(IncidentEventDB.ts.desc())
        .limit(50)
        .all()
    )
    for ev in persisted_events:
        events.append({
            "id": ev.id,
            "timestamp": ev.ts,
            "type": "Warning" if ev.event_type in ("DETECTED", "FAILED", "ROLLED_BACK") else "Normal",
            "reason": ev.event_type,
            "object": f"pod/{ev.pod_name}" if ev.pod_name else f"cluster/{cluster_id}",
            "namespace": ev.namespace,
            "message": ev.details or ev.event_type,
        })

    if cluster and cluster.raw_telemetry_json:
        try:
            t = json.loads(cluster.raw_telemetry_json)
            for issue in (t.get("issues") or []):
                events.append({
                    "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                    "type": "Warning",
                    "reason": issue.get("status", "Warning"),
                    "object": f"pod/{issue.get('pod_name', 'pod')}",
                    "message": issue.get("message", f"Pod {issue.get('pod_name')} in {issue.get('status')}"),
                })
        except Exception as exc:
            logging.getLogger(__name__).warning("Cluster telemetry parsing failed: %s", exc)

    if not events:
        events = [
            {
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                "type": "Normal",
                "reason": "Nominal",
                "object": f"cluster/{cluster_id}",
                "message": "Cluster operational health nominal. 0 active warning events.",
            }
        ]
    return events


@router.get("/clusters/{cluster_id}/trends")
def get_cluster_trends(cluster_id: str, db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    get_scoped_cluster(db, cluster_id, user)
    return generate_24h_metrics_trend(cluster_id, db=db)


@router.get("/clusters/{cluster_id}/mttr")
def get_cluster_mttr_breakdown(cluster_id: str, db: Session = Depends(get_db), user: UserDB = Depends(require_role("viewer"))):
    from app.services.scorecard_service import compute_mttr_breakdown

    get_scoped_cluster(db, cluster_id, user)
    incidents = scoped_query(db, IncidentDB, user).filter(IncidentDB.cluster_id == cluster_id).all()
    return {"cluster_id": cluster_id, **compute_mttr_breakdown(incidents)}
