import logging
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import ClusterDB, IncidentDB, utc_now_str

router = APIRouter()
logger = logging.getLogger("telemetry_ingest")

@router.post("/telemetry/push")
def ingest_agent_telemetry(
    payload: dict,
    x_cluster_token: str | None = Header(default=None),
    db: Session = Depends(get_db)
):
    if not x_cluster_token:
        raise HTTPException(status_code=401, detail="Missing X-Cluster-Token header.")

    cluster_name = payload.get("cluster_name", "Private Agent Cluster")
    cluster_id = f"agent-{x_cluster_token[:12]}"

    existing_cluster = db.query(ClusterDB).filter(ClusterDB.id == cluster_id).first()
    if not existing_cluster:
        existing_cluster = ClusterDB(
            id=cluster_id,
            name=cluster_name,
            provider="Private Agent",
            is_mock=False
        )
        db.add(existing_cluster)

    existing_cluster.overall_status = payload.get("overall_status", "Healthy")
    existing_cluster.total_nodes = payload.get("total_nodes", 0)
    existing_cluster.ready_nodes = payload.get("ready_nodes", 0)
    existing_cluster.total_pods = payload.get("total_pods", 0)
    existing_cluster.problematic_pods_count = payload.get("problematic_pods_count", 0)
    existing_cluster.updated_at = utc_now_str()

    # Record pod crashes as incidents
    for issue in payload.get("issues", []):
        pod_name = issue.get("pod_name")
        status_reason = issue.get("status")
        namespace = issue.get("namespace")

        existing_inc = db.query(IncidentDB).filter(
            IncidentDB.cluster_id == cluster_id,
            IncidentDB.pod_name == pod_name,
            IncidentDB.status == "ACTIVE"
        ).first()

        if not existing_inc:
            db.add(IncidentDB(
                id=f"inc-{uuid.uuid4().hex[:8]}",
                cluster_id=cluster_id,
                cluster_name=cluster_name,
                issue_type=status_reason,
                namespace=namespace,
                pod_name=pod_name,
                severity="CRITICAL" if status_reason in ["CrashLoopBackOff", "OOMKilled"] else "WARNING",
                message=issue.get("message", f"Agent reported state {status_reason}"),
                status="ACTIVE",
                created_at=utc_now_str()
            ))

    db.commit()
    logger.info(f"Ingested telemetry push from agent: {cluster_name} ({cluster_id})")
    return {"status": "success", "cluster_id": cluster_id, "received_at": utc_now_str()}
