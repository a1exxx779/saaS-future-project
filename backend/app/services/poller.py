import asyncio
import contextlib
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from starlette.concurrency import run_in_threadpool

from app.api.telemetry_routes import broadcaster
from app.core.crypto import decrypt_secret, previous_keys
from app.core.leader_lock import DistributedLeaderLock
from app.core.observability import metrics_registry, note_on_span, traced_job
from app.core.time_utils import format_utc_display, parse_utc_datetime
from app.db.database import SessionLocal, engine
from app.db.models import ClusterDB, IncidentDB, utc_now_str
from app.db.snapshot_partitions import ensure_partitions
from app.k8s.collector import K8sClusterCollector
from app.models.schemas import ClusterOverview, NamespaceUsage, NodeStatus, PodIssue
from app.services.alerting import alert_for_agent_offline, alert_for_incident, schedule_alerts
from app.services.audit_anchor import (
    build_all_audit_anchors,
    deliver_audit_anchors,
    verify_all_audit_chains_full,
)
from app.services.audit_export import export_pending_audit_events
from app.services.direct_collection import (
    collect_direct_clusters,
    collect_interval_seconds,
    is_direct_cluster,
    kubeconfig_clusters_enabled,
)
from app.services.encryption_key import renew_stored_secrets
from app.services.incidents import pod_key, same_pod
from app.services.metrics_trend import purge_expired_metrics
from app.services.signup import purge_expired_signups
from app.services.stale_fixes import expire_stale_fixes, expired_event, stored_revisions

logger = logging.getLogger("cluster_poller")

# Jobs whose interval is hours (retention, the full audit check) first run this long after the worker starts.
STARTUP_JOB_DELAY_MINUTES = 5
AUDIT_EXPORT_INTERVAL_SECONDS = 15


class ClusterPollerService:
    def __init__(self, poll_interval_seconds: int = 15):
        self.poll_interval = poll_interval_seconds
        # Alerts found during a poll, sent once its transaction commits (app.services.alerting).
        self.pending_alerts: list = []
        # Live events (expired fixes) found during a poll, published once its transaction commits.
        self.pending_events: list = []
        self.scheduler = AsyncIOScheduler()
        self.is_running = False
        self.leader_lock = DistributedLeaderLock("cluster_poller", ttl_seconds=max(30, poll_interval_seconds * 3))
        self.purge_lock = DistributedLeaderLock("metrics_purge", ttl_seconds=300)
        self.anchor_lock = DistributedLeaderLock("audit_anchor", ttl_seconds=300)
        # A full check re-hashes every org's whole log: it may take a while, and one worker runs it.
        self.full_verify_lock = DistributedLeaderLock("audit_full_verify", ttl_seconds=3600)
        # A pass starts no request after audit_export.PASS_SECONDS, so it ends well before the lock does.
        self.export_lock = DistributedLeaderLock("audit_export", ttl_seconds=180)
        self.key_lock = DistributedLeaderLock("encryption_key", ttl_seconds=300)
        self.direct_interval = collect_interval_seconds()
        self.direct_lock = DistributedLeaderLock("direct_collection", ttl_seconds=max(60, self.direct_interval * 3))
        # A pass can outlast the lock's TTL (many clusters, slow ones); the lock is renewed this often while it runs.
        self.direct_renew_seconds = max(5, self.direct_lock.ttl_seconds // 3)
        self.anchor_interval_minutes = max(1, int(os.getenv("AUDIT_ANCHOR_INTERVAL_MINUTES", "15")))

    def start(self):
        if not self.is_running:
            self.scheduler.add_job(self.poll_all_clusters, "interval", seconds=self.poll_interval, id="k8s_cluster_poller", replace_existing=True)
            # First run soon after startup: an interval job's first run is one interval after the start, so a worker
            # restarted more often than every 6 hours (deploys, crashes) would never purge (v4 item 17).
            self.scheduler.add_job(
                self.purge_expired_metrics_job,
                "interval",
                hours=6,
                id="metrics_retention_purge",
                replace_existing=True,
                next_run_time=datetime.now(timezone.utc) + timedelta(minutes=STARTUP_JOB_DELAY_MINUTES),
            )
            # PostgreSQL: the coming days' snapshot partitions, made at startup and checked every hour (v4 item 17).
            self.scheduler.add_job(
                self.snapshot_partitions_job,
                "interval",
                hours=1,
                id="snapshot_partitions",
                replace_existing=True,
                next_run_time=datetime.now(timezone.utc),
            )
            self.scheduler.add_job(
                self.collect_direct_clusters_job,
                "interval",
                seconds=self.direct_interval,
                id="direct_cluster_collection",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
            self.scheduler.add_job(
                self.audit_anchor_job,
                "interval",
                minutes=self.anchor_interval_minutes,
                id="audit_chain_anchor",
                replace_existing=True,
            )
            # The anchors above check each chain from its signed checkpoint; this re-hashes every record of each org
            # whose last full check (stored, so restarts don't postpone it) is older than AUDIT_FULL_VERIFY_HOURS.
            self.scheduler.add_job(
                self.audit_full_verify_job,
                "interval",
                hours=1,
                id="audit_full_verify",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                next_run_time=datetime.now(timezone.utc) + timedelta(minutes=STARTUP_JOB_DELAY_MINUTES),
            )
            self.scheduler.add_job(
                self.audit_export_job,
                "interval",
                seconds=AUDIT_EXPORT_INTERVAL_SECONDS,
                id="audit_export",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
            if previous_keys():
                # Not at once: during a deploy the version before this one still runs, and has only the previous key.
                # Then again and again, for what it, or another process, saved in the meantime.
                self.scheduler.add_job(
                    self.renew_secrets_job,
                    "interval",
                    minutes=STARTUP_JOB_DELAY_MINUTES,
                    id="encryption_key",
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                )
            elif os.getenv("ZELQORA_ENC_KEY_PREVIOUS", "").strip():
                logger.warning("ZELQORA_ENC_KEY_PREVIOUS is the same key as ZELQORA_ENC_KEY: there is nothing to replace")
            self.scheduler.start()
            self.is_running = True
            logger.info(f"Started ClusterPollerService with fast liveness interval: {self.poll_interval}s")

    def stop(self):
        if self.is_running:
            self.scheduler.shutdown()
            self.is_running = False
            logger.info("Stopped ClusterPollerService.")

    @staticmethod
    async def _take(lock: DistributedLeaderLock) -> bool:
        """Whether this worker does the job now; otherwise another one has it, which its trace shows."""
        acquired = await run_in_threadpool(lock.try_acquire)
        if not acquired:
            note_on_span(skipped="lock not acquired")
        return acquired

    @staticmethod
    def _load_clusters_sync(db):
        return db.query(ClusterDB).all()

    @staticmethod
    def _run_purge_sync() -> int:
        db = SessionLocal()
        try:
            purge_expired_signups(db)
            return purge_expired_metrics(db)
        finally:
            db.close()

    @staticmethod
    def _ensure_partitions_sync() -> list:
        with engine.begin() as conn:
            return ensure_partitions(conn)

    @traced_job("snapshot_partitions")
    async def snapshot_partitions_job(self):
        try:
            return await run_in_threadpool(self._ensure_partitions_sync)
        except Exception as exc:
            # Pushes still work: rows without a daily partition go to the default partition.
            logger.error("Error in snapshot_partitions_job: %s", exc)
            metrics_registry.inc_error("snapshot_partitions")
            return []

    @traced_job("metrics_retention_purge")
    async def purge_expired_metrics_job(self):
        acquired = await self._take(self.purge_lock)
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

    @staticmethod
    def _build_anchors_sync() -> list:
        db = SessionLocal()
        try:
            return build_all_audit_anchors(db)
        finally:
            db.close()

    @staticmethod
    def _full_verify_sync() -> list:
        db = SessionLocal()
        try:
            return verify_all_audit_chains_full(db)
        finally:
            db.close()

    @traced_job("audit_full_verify")
    async def audit_full_verify_job(self) -> list:
        """Re-hashes every org's audit chain; a broken one is logged (AUDIT_CHAIN_BROKEN) and counted."""
        acquired = await self._take(self.full_verify_lock)
        if not acquired:
            return []
        try:
            broken = await run_in_threadpool(self._full_verify_sync)
            for _org in broken:
                metrics_registry.inc_error("audit_chain_broken")
            return broken
        except Exception as exc:
            logger.error("Error in audit_full_verify_job: %s", exc)
            metrics_registry.inc_error("audit_full_verify")
            return []
        finally:
            await run_in_threadpool(self.full_verify_lock.release)

    @traced_job("audit_chain_anchor")
    async def audit_anchor_job(self) -> int:
        """Exports signed audit chain-head anchors (log stream, plus webhook if configured) from the leader only."""
        acquired = await self._take(self.anchor_lock)
        if not acquired:
            return 0
        try:
            anchors = await run_in_threadpool(self._build_anchors_sync)
            await deliver_audit_anchors(anchors)
            return len(anchors)
        except Exception as exc:
            logger.error("Error in audit_anchor_job: %s", exc)
            metrics_registry.inc_error("audit_anchor")
            return 0
        finally:
            await run_in_threadpool(self.anchor_lock.release)

    @staticmethod
    def _renew_secrets_sync() -> dict:
        db = SessionLocal()
        try:
            return renew_stored_secrets(db)
        finally:
            db.close()

    @traced_job("encryption_key")
    async def renew_secrets_job(self) -> dict:
        """Encrypts the stored secrets again while ZELQORA_ENC_KEY is being replaced (one worker at a time)."""
        acquired = await self._take(self.key_lock)
        if not acquired:
            return {}
        try:
            return await run_in_threadpool(self._renew_secrets_sync)
        except Exception as exc:
            logger.error("Error in renew_secrets_job: %s", exc)
            metrics_registry.inc_error("encryption_key")
            return {}
        finally:
            await run_in_threadpool(self.key_lock.release)

    @traced_job("audit_export")
    async def audit_export_job(self) -> dict:
        """Sends new audit entries to each organization's security tools (one worker at a time)."""
        acquired = await self._take(self.export_lock)
        if not acquired:
            return {}
        try:
            counts = await export_pending_audit_events()
            for _ in range(counts["failed"]):
                metrics_registry.inc_error("audit_export")
            return counts
        except Exception as exc:
            logger.error("Error in audit_export_job: %s", exc)
            metrics_registry.inc_error("audit_export")
            return {}
        finally:
            await run_in_threadpool(self.export_lock.release)

    @traced_job("direct_cluster_collection")
    async def collect_direct_clusters_job(self) -> dict:
        """Collects clusters connected with a kubeconfig (one worker at a time) and publishes each result."""
        acquired = await self._take(self.direct_lock)
        if not acquired:
            return {}
        lock_lost = asyncio.Event()

        async def keep_lock() -> None:
            # Without renewal the lock expires mid-pass and a second worker starts collecting the same clusters.
            while True:
                await asyncio.sleep(self.direct_renew_seconds)
                if not await run_in_threadpool(self.direct_lock.renew):
                    lock_lost.set()
                    logger.warning("Lost the direct collection lock during a pass; not starting more clusters")
                    metrics_registry.inc_error("direct_collection_lock_lost")
                    return

        renewer = asyncio.create_task(keep_lock())
        try:
            counts = await collect_direct_clusters(broadcaster.broadcast, should_continue=lambda: not lock_lost.is_set())
            if counts.get("timed_out") or counts.get("failed"):
                metrics_registry.inc_error("direct_collection")
            return counts
        except Exception as exc:
            logger.error("Error in collect_direct_clusters_job: %s", exc)
            metrics_registry.inc_error("direct_collection")
            return {}
        finally:
            renewer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await renewer
            await run_in_threadpool(self.direct_lock.release)

    @traced_job("k8s_cluster_poller")
    async def poll_all_clusters(self):
        acquired = await self._take(self.leader_lock)
        if not acquired:
            metrics_registry.inc_poller_run("skipped_not_leader")
            return

        db = SessionLocal()
        self.pending_alerts = []
        self.pending_events = []
        try:
            clusters = await run_in_threadpool(self._load_clusters_sync, db)
            note_on_span(clusters=len(clusters))

            for cluster in clusters:
                try:
                    await self._evaluate_cluster_health(db, cluster)
                except Exception as e:
                    logger.error(f"Error evaluating cluster {cluster.name}: {e}")
                    metrics_registry.inc_error("poller_cluster")

            await run_in_threadpool(db.commit)
            schedule_alerts(self.pending_alerts)
            for event in self.pending_events:
                try:
                    await broadcaster.broadcast(event)
                except Exception as exc:
                    logger.warning("Failed to broadcast %s: %s", event.get("event"), exc)
                    metrics_registry.inc_error("poller_broadcast")
            metrics_registry.inc_poller_run("success")
        except Exception as e:
            logger.error(f"Error in poll_all_clusters loop: {e}")
            metrics_registry.inc_poller_run("error")
            metrics_registry.inc_error("poller")
        finally:
            await run_in_threadpool(db.close)
            await run_in_threadpool(self.leader_lock.release)

    @staticmethod
    def _local_overview(cluster: ClusterDB) -> ClusterOverview:
        """A demo or agent cluster's overview, built without calling any cluster."""
        kc_str = "agent-push" if cluster.connection_mode == "agent-push" else decrypt_secret(cluster.kubeconfig_content)
        return K8sClusterCollector(kubeconfig_str=kc_str, is_mock=cluster.is_mock).get_cluster_overview(
            cluster_id=cluster.id, name=cluster.name
        )

    async def _evaluate_cluster_health(self, db, cluster: ClusterDB):
        now = datetime.now(timezone.utc)

        # Heartbeat Liveness Monitor for Agent Clusters (> 45s disconnected)
        if not cluster.is_mock and (cluster.connection_mode == "agent-push" or cluster.kubeconfig_content == "agent-push"):
            if cluster.last_telemetry_pushed_at:
                try:
                    last_push = parse_utc_datetime(cluster.last_telemetry_pushed_at)
                    if last_push is None:
                        raise ValueError("Empty last_telemetry_pushed_at")

                    age_sec = (now - last_push).total_seconds()
                    if age_sec > 45:
                        new_status = "Warning" if age_sec < 90 else "Offline"
                        status_changed = cluster.overall_status != new_status
                        if status_changed:
                            # Stored only if no push arrived since this poll read the cluster: that push is newer
                            # than this verdict, and its status must not be replaced with Offline.
                            still_silent = (
                                db.query(ClusterDB)
                                .filter(
                                    ClusterDB.id == cluster.id,
                                    ClusterDB.last_telemetry_pushed_at == cluster.last_telemetry_pushed_at,
                                )
                                .update({ClusterDB.overall_status: new_status}, synchronize_session=False)
                            )
                            if not still_silent:
                                return
                        cluster.overall_status = new_status

                        if status_changed:
                            logger.warning(f"Heartbeat Sentinel: Agent {cluster.name} missed heartbeats ({int(age_sec)}s). Status -> {new_status}")
                            try:
                                await broadcaster.broadcast(
                                    {
                                        "event": "CLUSTER_TELEMETRY_UPDATED",
                                        "org_id": cluster.org_id,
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

                        # Once, when the cluster turns Offline. (It used to need > 180 s *and* a status change, but the
                        # status is already Offline from 90 s on, so the alert never fired.)
                        if new_status == "Offline" and status_changed:
                            self.pending_alerts.append(alert_for_agent_offline(cluster, int(age_sec)))
                    # Outbound push clusters already process incidents & auto-heal in real time during /telemetry/push
                    return
                except Exception as ex:
                    logger.warning(f"Error parsing last_telemetry_pushed_at: {ex}")

        # Waiting fixes that can't run: on a kubeconfig cluster nothing runs them (they'd hold the workload's one open
        # fix forever), and elsewhere they may have waited too long. Agent clusters are checked on each push instead.
        for act in expire_stale_fixes(db, cluster.id, stored_revisions(cluster), now.isoformat(), cluster=cluster):
            self.pending_events.append(expired_event(act, cluster.name))

        if is_direct_cluster(cluster) and not kubeconfig_clusters_enabled():
            # Kubeconfig connections are off, so the cluster isn't read any more (it shows how to switch to the agent).
            # Nothing is known about its pods: open incidents stay as they are, none is opened or resolved.
            return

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
                    nodes=[NodeStatus(**n) for n in (t.get("nodes") or [])],
                    issues=[PodIssue(**i) for i in (t.get("issues") or [])],
                    namespaces=[NamespaceUsage(**ns) for ns in (t.get("namespaces") or [])],
                    last_checked_at=format_utc_display(cluster.last_telemetry_pushed_at) or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                )
            except Exception:
                if is_direct_cluster(cluster):
                    return  # unreadable until the next collection replaces it
                overview = self._local_overview(cluster)
        elif is_direct_cluster(cluster):
            # Kubeconfig clusters are read by collect_direct_clusters_job, never here: a slow cluster would hold up
            # the whole poll (and the event loop). Nothing to evaluate until its first collection.
            return
        else:
            overview = self._local_overview(cluster)

        cluster.overall_status = overview.overall_status
        cluster.ready_nodes = overview.ready_nodes
        cluster.total_nodes = overview.total_nodes
        cluster.problematic_pods_count = overview.problematic_pods_count

        active_issue_pods = set()
        if overview.issues:
            for issue in overview.issues:
                active_issue_pods.add(pod_key(issue.namespace, issue.pod_name))
                active_inc = (
                    db.query(IncidentDB)
                    .filter(IncidentDB.cluster_id == cluster.id, same_pod(issue.namespace, issue.pod_name), IncidentDB.status == "ACTIVE")
                    .first()
                )

                cluster_org = cluster.org_id
                if not active_inc:
                    inc = IncidentDB(
                        cluster_id=cluster.id,
                        org_id=cluster_org,
                        cluster_name=cluster.name,
                        issue_type=issue.status,
                        namespace=issue.namespace or "default",
                        pod_name=issue.pod_name,
                        severity="CRITICAL" if issue.status in ["CrashLoopBackOff", "OOMKilled"] else "WARNING",
                        message=issue.message or f"Pod {issue.pod_name} entered status {issue.status}",
                        status="ACTIVE",
                    )
                    db.add(inc)
                    db.flush()  # its number, which the alert links to
                    self.pending_alerts.append(alert_for_incident(inc, issue.restart_count))
                # No fix is proposed here: this loop runs for kubeconfig and demo clusters, and nothing runs a fix on
                # either. Agent clusters get fixes from their pushes (app.api.telemetry_routes).

        open_incidents = db.query(IncidentDB).filter(IncidentDB.cluster_id == cluster.id, IncidentDB.status == "ACTIVE").all()
        for inc in open_incidents:
            if pod_key(inc.namespace, inc.pod_name) not in active_issue_pods:
                inc.status = "RESOLVED"
                inc.resolved_at = utc_now_str()


# The one poller of a process that runs background jobs (ZELQORA_ROLE all or worker; see app.runtime).
poller_service = ClusterPollerService(poll_interval_seconds=60)
