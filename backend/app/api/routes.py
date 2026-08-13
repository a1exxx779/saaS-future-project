import httpx
import logging
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from typing import List, Dict

from app.models.schemas import (
    ClusterOverview, ClusterAddRequest, AlertWebhookPayload
)
from app.k8s.collector import K8sClusterCollector
from app.config import settings

router = APIRouter()
logger = logging.getLogger("api_routes")

# In-memory store for MVP registered clusters
REGISTERED_CLUSTERS: Dict[str, Dict] = {
    "cluster-01": {
        "id": "cluster-01",
        "name": "Production Client AKS",
        "provider": "Azure AKS",
        "is_mock": True
    },
    "cluster-02": {
        "id": "cluster-02",
        "name": "Staging EKS Cluster",
        "provider": "AWS EKS",
        "is_mock": True
    }
}

@router.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

@router.get("/clusters", response_model=List[ClusterOverview])
def list_clusters():
    summaries = []
    for c_id, c_data in REGISTERED_CLUSTERS.items():
        collector = K8sClusterCollector(is_mock=c_data.get("is_mock", True))
        overview = collector.get_cluster_overview(cluster_id=c_id, name=c_data.get("name"))
        overview.provider = c_data.get("provider", "Generic K8s")
        summaries.append(overview)
    return summaries

@router.get("/clusters/{cluster_id}", response_model=ClusterOverview)
def get_cluster_detail(cluster_id: str):
    if cluster_id not in REGISTERED_CLUSTERS:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    c_data = REGISTERED_CLUSTERS[cluster_id]
    collector = K8sClusterCollector(is_mock=c_data.get("is_mock", True))
    return collector.get_cluster_overview(cluster_id=cluster_id, name=c_data.get("name"))

@router.post("/clusters", response_model=ClusterOverview)
def register_cluster(req: ClusterAddRequest):
    new_id = f"cluster-{len(REGISTERED_CLUSTERS) + 1:02d}"
    REGISTERED_CLUSTERS[new_id] = {
        "id": new_id,
        "name": req.name,
        "provider": req.provider,
        "is_mock": req.is_mock or (not req.kubeconfig_content)
    }
    
    collector = K8sClusterCollector(kubeconfig_str=req.kubeconfig_content, is_mock=req.is_mock)
    return collector.get_cluster_overview(cluster_id=new_id, name=req.name)

@router.post("/alerts/test")
async def send_test_alert(webhook_url: str):
    """Dispatches a test Slack/Webhook alert payload."""
    payload = AlertWebhookPayload(
        cluster_id="cluster-01",
        cluster_name="Production Client AKS",
        alert_type="POD_CRASH_LOOP",
        severity="CRITICAL",
        summary="Pod payment-processor-7b89f5d69-x92kl is in CrashLoopBackOff (14 restarts)",
        details=[
            "Namespace: finance",
            "Node: aks-nodepool1-3849102-vmss000000",
            "Exit code: 137 (OOMKilled)",
            "Duration in failed state: > 15 minutes"
        ],
        timestamp=datetime.now(timezone.utc).isoformat()
    )

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(webhook_url, json=payload.model_dump(), timeout=5.0)
            return {"status": "success", "http_status": resp.status_code, "payload": payload}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to deliver webhook alert: {str(e)}")
