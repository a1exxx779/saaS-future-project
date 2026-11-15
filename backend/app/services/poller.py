import asyncio
import json
import logging
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from starlette.concurrency import run_in_threadpool

from app.api.telemetry_routes import broadcaster, is_auto_heal_throttled
from app.core.crypto import decrypt_secret
from app.core.leader_lock import DistributedLeaderLock
from app.core.observability import metrics_registry
from app.db.database import SessionLocal
from app.db.models import AlertConfigDB, ClusterDB, IncidentDB, RemediationActionDB, utc_now_str
from app.k8s.collector import K8sClusterCollector
from app.models.schemas import ClusterOverview, NamespaceUsage, NodeStatus, PodIssue
from app.services.ai_gateway import _AI_CONFIG, infer_action_type_from_issue
from app.services.metrics_trend import purge_expired_metrics
from app.services.notifier import dispatch_webhook_notification

logger = logging.getLogger("cluster_poller")


class ClusterPollerService:
    def __init__(self, poll_interval_seconds: int = 15):
        self.poll_interval = poll_interval_seconds
        self.scheduler = AsyncIOScheduler()
        self.is_running = False
        self.leader_lock = DistributedLeaderLock("cluster_poller", ttl_seconds=max(30, poll_interval_seconds * 3))
        self.purge_lock = DistributedLeaderLock("metrics_purge", ttl_seconds=300)

    def start(self):
        if not self.is_running:
            self.scheduler.add_job(self.poll_all_clusters, "interval", seconds=self.poll_interval, id="k8s_cluster_poller", replace_existing=True)
            self.scheduler.add_job(self.purge_expired_metrics_job, "interval", hours=6, id="metrics_retention_purge", replace_existing=True)
            self.scheduler.start()
            self.is_running = True
            logger.info(f"Started ClusterPollerService with fast liveness interval: {self.poll_interval}s")

    def stop(self):
        if self.is_running:
            self.scheduler.shutdown()
            self.is_running = False
            logger.info("Stopped ClusterPollerService.")

    @staticmethod
    def _load_clusters_sync(db):
        return db.query(ClusterDB).all()

    @staticmethod
    def _run_purge_sync() -> int:
        db = SessionLocal()
        try:
            return purge_expired_metrics(db)
        finally:
            db.close()

    async def purge_expired_metrics_job(self):
        acquired = await run_in_threadpool(self.purge_lock.try_acquire)
        if not acquired:
            return 0
        try:
            return await run_in_threadpool(self._run_purge_sync)
        except Exception as exc:
            logger.error("Error in purge_expired_metrics_job: %s", exc)
            metrics_registry.inc_error("metrics_purge")
            return 0
        finally:
            await run_in_threadpool(self.purge_lock.release)

    async def poll_all_clusters(self):
        acquired = await run_in_threadpool(self.leader_lock.try_acquire)
        if not acquired:
            metrics_registry.inc_poller_run("skipped_not_leader")
            return

        db = SessionLocal()
        try:
            clusters = await run_in_threadpool(self._load_clusters_sync, db)

            for cluster in clusters:
                try:
                    await self._evaluate_cluster_health(db, cluster)
                except Exception as e:
                    logger.error(f"Error evaluating cluster {cluster.name}: {e}")
                    metrics_registry.inc_error("poller_cluster")

            await run_in_threadpool(db.commit)
            metrics_registry.inc_poller_run("success")
        except Exception as e:
            logger.error(f"Error in poll_all_clusters loop: {e}")
            metrics_registry.inc_poller_run("error")
            metrics_registry.inc_error("poller")
        finally:
            await run_in_threadpool(db.close)
            await run_in_threadpool(self.leader_lock.release)

    async def _evaluate_cluster_health(self, db, cluster: ClusterDB):
        now = datetime.now(timezone.utc)

        # Heartbeat Liveness Monitor for Agent Clusters (> 45s disconnected)
        if not cluster.is_mock and (cluster.connection_mode == "agent-push" or cluster.kubeconfig_content == "agent-push"):
            if cluster.last_telemetry_pushed_at:
                try:
                    pushed_str = cluster.last_telemetry_pushed_at.replace("Z", "+00:00")
                    if " " in pushed_str and "+" not in pushed_str:
                        last_push = datetime.strptime(pushed_str.split(" UTC")[0], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                    else:
                        last_push = datetime.fromisoformat(pushed_str)

                    age_sec = (now - last_push).total_seconds()
                    if age_sec > 45:
                        new_status = "Warning" if age_sec < 90 else "Offline"
                        status_changed = cluster.overall_status != new_status
                        cluster.overall_status = new_status

                        if status_changed:
                            logger.warning(f"Heartbeat Sentinel: Agent {cluster.name} missed heartbeats ({int(age_sec)}s). Status -> {new_status}")
                            try:
                                await broadcaster.broadcast(
                                    {
                                        "event": "CLUSTER_TELEMETRY_UPDATED",
                                        "org_id": cluster.org_id or "org-default",
                                        "cluster_id": cluster.id,
                                        "cluster_name": cluster.name,
                                        "overall_status": new_status,
                                        "problematic_pods_count": max(cluster.problematic_pods_count or 0, 1) if new_status != "Offline" else 0,
                                        "timestamp": now.isoformat(),
                                    }
                                )
                            except Exception as exc:
                                logger.warning("Failed to broadcast cluster telemetry update for %s: %s", cluster.id, exc)
                                metrics_registry.inc_error("poller_broadcast")

                        if age_sec > 180 and status_changed:
                            await self._dispatch_deadmans_alert(db, cluster)
                    # Outbound push clusters already process incidents & auto-heal in real time during /telemetry/push
                    return
                except Exception as ex:
                    logger.warning(f"Error parsing last_telemetry_pushed_at: {ex}")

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
                kc_str = "agent-push" if cluster.connection_mode == "agent-push" else decrypt_secret(cluster.kubeconfig_content)
                collector = K8sClusterCollector(kubeconfig_str=kc_str, is_mock=cluster.is_mock)
                overview = collector.get_cluster_overview(cluster_id=cluster.id, name=cluster.name)
        else:
            kc_str = "agent-push" if cluster.connection_mode == "agent-push" else decrypt_secret(cluster.kubeconfig_content)
            collector = K8sClusterCollector(kubeconfig_str=kc_str, is_mock=cluster.is_mock)
            overview = collector.get_cluster_overview(cluster_id=cluster.id, name=cluster.name)

        cluster.overall_status = overview.overall_status
        cluster.ready_nodes = overview.ready_nodes
        cluster.total_nodes = overview.total_nodes
        cluster.problematic_pods_count = overview.problematic_pods_count

        active_issue_pods = set()
        if overview.issues:
            for issue in overview.issues:
                active_issue_pods.add(issue.pod_name)
                active_inc = (
                    db.query(IncidentDB)
                    .filter(IncidentDB.cluster_id == cluster.id, IncidentDB.pod_name == issue.pod_name, IncidentDB.status == "ACTIVE")
                    .first()
                )

                if not active_inc:
                    inc = IncidentDB(
                        cluster_id=cluster.id,
                        cluster_name=cluster.name,
                        issue_type=issue.status,
                        namespace=issue.namespace,
                        pod_name=issue.pod_name,
                        severity="CRITICAL" if issue.status in ["CrashLoopBackOff", "OOMKilled"] else "WARNING",
                        message=issue.message or f"Pod {issue.pod_name} entered status {issue.status}",
                        status="ACTIVE",
                    )
                    db.add(inc)

                    await self._dispatch_incident_alerts(db, cluster, issue)

                # Autonomous AI Auto-Heal: Queue remediation for agent execution
                if _AI_CONFIG.get("enabled") and _AI_CONFIG.get("auto_heal", True):
                    p_ns = issue.namespace or "default"
                    if not is_auto_heal_throttled(db, cluster.id, issue.pod_name, p_ns):
                        act_type = issue.action_type or infer_action_type_from_issue(issue.status, issue.last_reason, issue.message, issue.kubectl_fix_cmd)
                        now_iso = datetime.now(timezone.utc).isoformat()
                        # Always record action honestly as PENDING until confirmed by agent/collector
                        existing_pending = (
                            db.query(RemediationActionDB)
                            .filter(
                                RemediationActionDB.cluster_id == cluster.id,
                                RemediationActionDB.pod_name == issue.pod_name,
                                RemediationActionDB.namespace == p_ns,
                                RemediationActionDB.status == "PENDING",
                            )
                            .first()
                        )
                        if not existing_pending:
                            db.add(
                                RemediationActionDB(
                                    cluster_id=cluster.id,
                                    action_type=act_type,
                                    pod_name=issue.pod_name,
                                    namespace=p_ns,
                                    status="PENDING",
                                    queued_at=now_iso,
                                )
                            )

        open_incidents = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster.id, IncidentDB.status == "ACTIVE").all()
        for inc in open_incidents:
            if inc.pod_name not in active_issue_pods:
                inc.status = "RESOLVED"
                inc.resolved_at = utc_now_str()

    async def _dispatch_deadmans_alert(self, db, cluster: ClusterDB):
        alerts = db.query(AlertConfigDB).filter(AlertConfigDB.cluster_id == cluster.id, AlertConfigDB.enabled).all()
        tasks = [
            dispatch_webhook_notification(
                webhook_url=alert.webhook_url,
                cluster_name=cluster.name,
                issue_type="AGENT_DISCONNECTED",
                severity="CRITICAL",
                summary=f"Deadman's Switch: Outbound Agent for {cluster.name} missed heartbeats for > 3 minutes.",
                details=["Egress HTTPS connection to ZELQORA API lost or cluster node powered down."],
            )
            for alert in alerts
            if alert.webhook_url
        ]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _dispatch_incident_alerts(self, db, cluster: ClusterDB, issue):
        alerts = db.query(AlertConfigDB).filter(AlertConfigDB.cluster_id == cluster.id, AlertConfigDB.enabled).all()
        tasks = [
            dispatch_webhook_notification(
                webhook_url=alert.webhook_url,
                cluster_name=cluster.name,
                issue_type=issue.status,
                severity="CRITICAL" if issue.status in ["CrashLoopBackOff", "OOMKilled"] else "WARNING",
                summary=f"Pod {issue.pod_name} in {issue.namespace} is in state {issue.status}",
                details=[f"Namespace: {issue.namespace}", f"Message: {issue.message}", f"Restarts: {issue.restart_count}"],
                persona=alert.persona or "devops_witty",
                pod_name=issue.pod_name,
                namespace=issue.namespace,
            )
            for alert in alerts
            if alert.webhook_url
        ]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
