import logging
import uuid
import asyncio
from datetime import datetime, timezone
from apscheduler.schedulers.background import BackgroundScheduler

from app.db.database import SessionLocal
from app.db.models import ClusterDB, IncidentDB, AlertConfigDB, utc_now_str
from app.k8s.collector import K8sClusterCollector
from app.services.notifier import send_slack_alert

logger = logging.getLogger("background_poller")

class ClusterPollerService:
    def __init__(self):
        self.scheduler = BackgroundScheduler()

    def start(self):
        # Run poller task every 60 seconds
        self.scheduler.add_job(self.poll_all_clusters, 'interval', seconds=60, id='cluster_poll_job')
        self.scheduler.start()
        logger.info("Background cluster telemetry poller initialized (interval: 60s).")

    def stop(self):
        self.scheduler.shutdown(wait=False)
        logger.info("Background poller stopped.")

    def poll_all_clusters(self):
        logger.info("Starting background cluster health evaluation...")
        db = SessionLocal()
        try:
            clusters = db.query(ClusterDB).all()
            for cluster in clusters:
                self._evaluate_cluster(db, cluster)
            db.commit()
        except Exception as e:
            logger.error(f"Error during cluster health evaluation: {e}")
            db.rollback()
        finally:
            db.close()

    def _evaluate_cluster(self, db, cluster: ClusterDB):
        collector = K8sClusterCollector(
            kubeconfig_str=cluster.kubeconfig_content, 
            is_mock=cluster.is_mock
        )
        overview = collector.get_cluster_overview(cluster_id=cluster.id, name=cluster.name)

        # Update DB record
        cluster.overall_status = overview.overall_status
        cluster.total_nodes = overview.total_nodes
        cluster.ready_nodes = overview.ready_nodes
        cluster.total_pods = overview.total_pods
        cluster.problematic_pods_count = overview.problematic_pods_count
        cluster.updated_at = utc_now_str()

        # Alert configuration check
        alert_cfg = db.query(AlertConfigDB).filter(AlertConfigDB.cluster_id == cluster.id).first()

        # Evaluate Pod Issues for Incident Creation
        for issue in overview.issues:
            # Check if active incident already exists
            existing = db.query(IncidentDB).filter(
                IncidentDB.cluster_id == cluster.id,
                IncidentDB.pod_name == issue.pod_name,
                IncidentDB.status == "ACTIVE"
            ).first()

            if not existing:
                incident_id = f"inc-{uuid.uuid4().hex[:8]}"
                new_incident = IncidentDB(
                    id=incident_id,
                    cluster_id=cluster.id,
                    cluster_name=cluster.name,
                    issue_type=issue.status,
                    namespace=issue.namespace,
                    pod_name=issue.pod_name,
                    severity="CRITICAL" if issue.status in ["CrashLoopBackOff", "OOMKilled"] else "WARNING",
                    message=issue.message or issue.last_reason or f"Pod failed with state {issue.status}",
                    status="ACTIVE",
                    created_at=utc_now_str()
                )
                db.add(new_incident)

                # Dispatch Alert if Slack webhook is configured
                if alert_cfg and alert_cfg.webhook_url and alert_cfg.is_enabled:
                    asyncio.run(send_slack_alert(
                        webhook_url=alert_cfg.webhook_url,
                        cluster_name=cluster.name,
                        issue_type=issue.status,
                        severity=new_incident.severity,
                        summary=f"Pod {issue.pod_name} in {issue.namespace} is failing",
                        details=[
                            f"Namespace: {issue.namespace}",
                            f"Failure Reason: {issue.status}",
                            f"Restarts: {issue.restart_count}",
                            f"Message: {issue.message or 'N/A'}"
                        ]
                    ))

        # Check for resolved incidents
        current_failing_pods = {issue.pod_name for issue in overview.issues}
        active_incidents = db.query(IncidentDB).filter(
            IncidentDB.cluster_id == cluster.id,
            IncidentDB.status == "ACTIVE"
        ).all()

        for active_inc in active_incidents:
            if active_inc.pod_name not in current_failing_pods:
                active_inc.status = "RESOLVED"
                active_inc.resolved_at = utc_now_str()
