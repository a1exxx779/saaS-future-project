"""Cluster CRUD, discovery, events, and trends routes."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.auth import get_current_user
from app.api.telemetry_routes import broadcaster
from app.core.cache import response_cache
from app.db.database import get_db
from app.db.models import ClusterDB, UserDB
from app.k8s.collector import K8sClusterCollector, validate_kubeconfig_connection
from app.models.schemas import ClusterOverview, NamespaceUsage, NodeStatus, PodIssue
from app.services.ai_copilot import diagnose_pod_issue
from app.services.metrics_trend import generate_24h_metrics_trend

router = APIRouter()


class ClusterAddRequest(BaseModel):
    name: str
    provider: str = "Azure AKS"
    kubeconfig_content: Optional[str] = None
    is_mock: bool = True


@router.post("/clusters/validate")
def validate_cluster_credentials(req: ClusterAddRequest):
    """Pre-flight connection probe to test Kubeconfig validity and network reachability without saving to database."""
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


@router.get("/health")
def health_check():
    from app.config import settings

    return {"status": "healthy", "service": settings.PROJECT_NAME, "timestamp": datetime.now(timezone.utc).isoformat()}


@router.get("/clusters", response_model=list[ClusterOverview])
def list_clusters(db: Session = Depends(get_db), user: Optional[UserDB] = Depends(get_current_user)):
    cache_key = f"clusters_list_{user.id if user else 'public'}"
    cached = response_cache.get(cache_key)
    if cached:
        return cached

    if user:
        clusters_db = db.query(ClusterDB).filter((ClusterDB.owner_id == user.id) | (ClusterDB.owner_id.is_(None))).all()
    else:
        clusters_db = db.query(ClusterDB).all()

    overviews = []
    for c in clusters_db:
        if c.raw_telemetry_json:
            try:
                t = json.loads(c.raw_telemetry_json)
                overview = ClusterOverview(
                    cluster_id=c.id,
                    name=c.name,
                    provider=c.provider,
                    overall_status=c.overall_status,
                    total_nodes=c.total_nodes,
                    ready_nodes=c.ready_nodes,
                    total_pods=c.total_pods,
                    problematic_pods_count=c.problematic_pods_count,
                    nodes=[NodeStatus(**n) for n in t.get("nodes", [])],
                    issues=[PodIssue(**i) for i in t.get("issues", [])],
                    namespaces=[NamespaceUsage(**ns) for ns in t.get("namespaces", [])],
                    last_checked_at=c.last_telemetry_pushed_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                )
            except Exception:
                collector = K8sClusterCollector(kubeconfig_str=c.kubeconfig_content, is_mock=c.is_mock)
                overview = collector.get_cluster_overview(cluster_id=c.id, name=c.name)
        else:
            collector = K8sClusterCollector(kubeconfig_str=c.kubeconfig_content, is_mock=c.is_mock)
            overview = collector.get_cluster_overview(cluster_id=c.id, name=c.name)
            overview.provider = c.provider

            c.overall_status = overview.overall_status
            c.ready_nodes = overview.ready_nodes
            c.total_nodes = overview.total_nodes
            c.problematic_pods_count = overview.problematic_pods_count

        overviews.append(overview)

    db.commit()
    response_cache.set(cache_key, overviews, ttl_seconds=10)
    return overviews


# 1-Click Multi-Context Kubeconfig Auto-Discovery
@router.get("/clusters/discover")
def discover_local_kubeconfig_clusters():
    """Scans ~/.kube/config for available contexts and returns discoverable clusters."""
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
        except Exception:
            pass

    return {"count": len(discovered), "kubeconfig_found": kubeconfig_path.exists(), "discovered_clusters": discovered}


@router.get("/clusters/{cluster_id}", response_model=ClusterOverview)
def get_cluster_detail(cluster_id: str, db: Session = Depends(get_db)):
    cache_key = f"cluster_detail_{cluster_id}"
    cached = response_cache.get(cache_key)
    if cached:
        return cached

    cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found in database")

    if cluster.raw_telemetry_json:
        try:
            t = json.loads(cluster.raw_telemetry_json)
            overview = ClusterOverview(
                cluster_id=cluster.id,
                name=cluster.name,
                provider=cluster.provider,
                overall_status=cluster.overall_status,
                total_nodes=cluster.total_nodes,
                ready_nodes=cluster.ready_nodes,
                total_pods=cluster.total_pods,
                problematic_pods_count=cluster.problematic_pods_count,
                nodes=[NodeStatus(**n) for n in t.get("nodes", [])],
                issues=[PodIssue(**i) for i in t.get("issues", [])],
                namespaces=[NamespaceUsage(**ns) for ns in t.get("namespaces", [])],
                last_checked_at=cluster.last_telemetry_pushed_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            )
        except Exception:
            collector = K8sClusterCollector(kubeconfig_str=cluster.kubeconfig_content, is_mock=cluster.is_mock)
            overview = collector.get_cluster_overview(cluster_id=cluster.id, name=cluster.name)
    else:
        collector = K8sClusterCollector(kubeconfig_str=cluster.kubeconfig_content, is_mock=cluster.is_mock)
        overview = collector.get_cluster_overview(cluster_id=cluster.id, name=cluster.name)

    for issue in overview.issues:
        diag = diagnose_pod_issue(pod_name=issue.pod_name, namespace=issue.namespace, status=issue.status, last_reason=issue.last_reason, message=issue.message)
        issue.message = f"{issue.message or ''} [AI Diagnosis: {diag['root_cause']}] (Fix: {diag['kubectl_fix_cmd']})"

    response_cache.set(cache_key, overview, ttl_seconds=10)
    return overview


@router.post("/clusters", response_model=ClusterOverview)
def register_cluster(req: ClusterAddRequest, db: Session = Depends(get_db), user: Optional[UserDB] = Depends(get_current_user)):
    # Pre-flight validation when live mode is requested
    if not req.is_mock:
        if not req.kubeconfig_content or not req.kubeconfig_content.strip():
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

    count = db.query(ClusterDB).count()
    new_id = f"cluster-{count + 1:02d}"

    new_cluster = ClusterDB(
        id=new_id,
        owner_id=user.id if user else None,
        name=req.name,
        provider=req.provider,
        kubeconfig_content=req.kubeconfig_content,
        is_mock=req.is_mock,
        overall_status="Healthy",
    )
    db.add(new_cluster)
    db.commit()
    response_cache.clear()

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(
                broadcaster.broadcast({
                    "event": "CLUSTER_CREATED",
                    "cluster_id": new_id,
                    "cluster_name": req.name,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
            )
    except Exception:
        pass

    collector = K8sClusterCollector(kubeconfig_str=req.kubeconfig_content, is_mock=new_cluster.is_mock)
    return collector.get_cluster_overview(cluster_id=new_id, name=req.name)


@router.delete("/clusters/{cluster_id}")
def delete_cluster(
    cluster_id: str,
    db: Session = Depends(get_db),
    user: Optional[UserDB] = Depends(get_current_user),
):
    """Disconnect and remove a cluster and its associated incident records from the fleet database."""
    cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found in database")

    if user and cluster.owner_id and cluster.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to remove this cluster")

    cluster_name = cluster.name
    db.delete(cluster)
    db.commit()
    response_cache.clear()

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(
                broadcaster.broadcast({
                    "event": "CLUSTER_DELETED",
                    "cluster_id": cluster_id,
                    "cluster_name": cluster_name,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
            )
    except Exception:
        pass

    return {
        "status": "DELETED",
        "cluster_id": cluster_id,
        "cluster_name": cluster_name,
        "message": f"Cluster '{cluster_name}' successfully removed from ZELQORA fleet.",
    }


@router.get("/clusters/{cluster_id}/events")
def get_cluster_events(cluster_id: str, db: Session = Depends(get_db)):
    cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
    events = []
    if cluster and cluster.raw_telemetry_json:
        try:
            t = json.loads(cluster.raw_telemetry_json)
            for issue in t.get("issues", []):
                events.append({
                    "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                    "type": "Warning",
                    "reason": issue.get("status", "Warning"),
                    "object": f"pod/{issue.get('pod_name', 'pod')}",
                    "message": issue.get("message", f"Pod {issue.get('pod_name')} in {issue.get('status')}"),
                })
        except Exception:
            pass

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
def get_cluster_trends(cluster_id: str):
    return generate_24h_metrics_trend(cluster_id)
