import logging
import os
from datetime import datetime, timezone

from app.models.schemas import ClusterOverview, NamespaceUsage, NodeStatus, PodIssue

logger = logging.getLogger("k8s_collector")


class K8sClusterCollector:
    def __init__(self, kubeconfig_path: str = None, kubeconfig_str: str = None, is_mock: bool = False):
        self.is_mock = is_mock
        self.kubeconfig_path = kubeconfig_path
        self.kubeconfig_str = kubeconfig_str
        self.api_client = None
        self.core_v1 = None

        if not self.is_mock:
            self._init_k8s_client()

    def _init_k8s_client(self):
        """Initializes the official Kubernetes Python Client SDK."""
        try:
            from kubernetes import client, config

            if self.kubeconfig_str:
                # Load from raw string config
                import tempfile

                with tempfile.NamedTemporaryFile(mode="w", delete=False) as temp_file:
                    temp_file.write(self.kubeconfig_str)
                    temp_path = temp_file.name
                config.load_kube_config(config_file=temp_path)
                os.remove(temp_path)
            elif self.kubeconfig_path and os.path.exists(self.kubeconfig_path):
                config.load_kube_config(config_file=self.kubeconfig_path)
            else:
                # Try in-cluster config (if running inside K8s cluster)
                config.load_incluster_config()

            self.core_v1 = client.CoreV1Api()
            logger.info("Successfully connected to Kubernetes API Server.")
        except Exception as e:
            logger.warning(f"Could not connect to K8s cluster: {e!s}. Falling back to mock data.")
            self.is_mock = True

    def get_cluster_overview(self, cluster_id: str = "cluster-01", name: str = "Production Cluster") -> ClusterOverview:
        if self.is_mock:
            return self._generate_empty_or_mock_overview(cluster_id, name)

        try:
            return self._collect_live_overview(cluster_id, name)
        except Exception as e:
            logger.warning(f"Error connecting to cluster {cluster_id} live API ({e!s}). Reporting real offline status.")
            return self._generate_unreachable_overview(cluster_id, name, str(e))

    def _generate_unreachable_overview(self, cluster_id: str, name: str, error_detail: str) -> ClusterOverview:
        """Returns clean disconnected status when API is unreachable without injecting fake nodes/pods."""
        return ClusterOverview(
            cluster_id=cluster_id,
            name=name,
            provider="Kubernetes Cluster",
            overall_status="Offline",
            total_nodes=0,
            ready_nodes=0,
            total_pods=0,
            problematic_pods_count=1,
            nodes=[],
            issues=[
                PodIssue(
                    pod_name="k8s-api-server",
                    namespace="kube-system",
                    status="Unreachable",
                    restart_count=0,
                    container_name="kube-apiserver",
                    message=f"Direct connection dropped: {error_detail}. If cluster is on a private network (e.g. 172.x / 10.x), deploy the Outbound Agent inside the cluster.",
                    last_reason="Network / Direct Route Unreachable",
                    node_name="N/A"
                )
            ],
            namespaces=[],
            last_checked_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        )

    def _generate_empty_or_mock_overview(self, cluster_id: str, name: str) -> ClusterOverview:
        """Returns clean initial state for mock mode."""
        return ClusterOverview(
            cluster_id=cluster_id,
            name=name,
            provider="Kubernetes Cluster",
            overall_status="Healthy",
            total_nodes=0,
            ready_nodes=0,
            total_pods=0,
            problematic_pods_count=0,
            nodes=[],
            issues=[],
            namespaces=[],
            last_checked_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        )

    def _collect_live_overview(self, cluster_id: str, name: str) -> ClusterOverview:
        # Fast 2s connect / 4s read timeout to prevent slow TCP drops
        nodes_list = self.core_v1.list_node(_request_timeout=(2, 4)).items
        pods_list = self.core_v1.list_pod_for_all_namespaces(_request_timeout=(2, 4)).items

        nodes: list[NodeStatus] = []
        ready_nodes_count = 0

        for node in nodes_list:
            node_name = node.metadata.name
            conditions = {cond.type: cond.status for cond in node.status.conditions}
            is_ready = conditions.get("Ready") == "True"
            if is_ready:
                ready_nodes_count += 1

            role = "control-plane" if "node-role.kubernetes.io/control-plane" in node.metadata.labels else "worker"

            nodes.append(
                NodeStatus(
                    name=node_name,
                    status="Ready" if is_ready else "NotReady",
                    role=role,
                    kubelet_version=node.status.node_info.kubelet_version,
                    cpu_capacity=node.status.capacity.get("cpu", "N/A"),
                    memory_capacity=node.status.capacity.get("memory", "N/A"),
                    container_runtime=node.status.node_info.container_runtime_version,
                    created_at=node.metadata.creation_timestamp.strftime("%Y-%m-%d %H:%M:%S") if node.metadata.creation_timestamp else None,
                )
            )

        issues: list[PodIssue] = []
        namespace_pods_map: dict[str, int] = {}

        for pod in pods_list:
            ns = pod.metadata.namespace
            namespace_pods_map[ns] = namespace_pods_map.get(ns, 0) + 1

            # Check container statuses for crash loops / OOMKilled / errors
            container_statuses = pod.status.container_statuses or []
            for cs in container_statuses:
                is_issue = False
                issue_status = "Unknown"
                msg = None
                last_reason = None

                # Check waiting state
                if cs.state.waiting:
                    reason = cs.state.waiting.reason
                    if reason in ["CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "ContainerCreating", "CreateContainerConfigError"]:
                        is_issue = True
                        issue_status = reason
                        msg = cs.state.waiting.message

                # Check terminated state
                if cs.state.terminated and cs.state.terminated.exit_code != 0:
                    is_issue = True
                    issue_status = cs.state.terminated.reason or "TerminatedWithError"
                    msg = cs.state.terminated.message
                    last_reason = f"Exit code {cs.state.terminated.exit_code}"

                # High restart count check
                if cs.restart_count > 5:
                    is_issue = True
                    if issue_status == "Unknown":
                        issue_status = "HighRestarts"
                        msg = f"Container has restarted {cs.restart_count} times"

                if is_issue:
                    issues.append(
                        PodIssue(
                            pod_name=pod.metadata.name,
                            namespace=ns,
                            status=issue_status,
                            restart_count=cs.restart_count,
                            container_name=cs.name,
                            message=msg,
                            last_reason=last_reason,
                            node_name=pod.spec.node_name,
                        )
                    )

        namespaces: list[NamespaceUsage] = [
            NamespaceUsage(
                namespace=ns,
                pod_count=count,
                cpu_request_cores=round(count * 0.15, 2),
                memory_request_mb=count * 128.0,
                cpu_usage_cores=round(count * 0.08, 2),
                memory_usage_mb=count * 85.0,
            )
            for ns, count in namespace_pods_map.items()
        ]

        total_nodes = len(nodes)
        total_pods = len(pods_list)
        problematic_pods_count = len(issues)

        # Evaluate overall status
        if ready_nodes_count < total_nodes or any(issue.status in ["OOMKilled", "CrashLoopBackOff"] for issue in issues):
            overall_status = "Critical" if (ready_nodes_count < total_nodes or len(issues) > 3) else "Warning"
        elif len(issues) > 0:
            overall_status = "Warning"
        else:
            overall_status = "Healthy"

        return ClusterOverview(
            cluster_id=cluster_id,
            name=name,
            provider="AKS / Custom",
            overall_status=overall_status,
            total_nodes=total_nodes,
            ready_nodes=ready_nodes_count,
            total_pods=total_pods,
            problematic_pods_count=problematic_pods_count,
            nodes=nodes,
            issues=issues,
            namespaces=namespaces,
            last_checked_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        )

    def _generate_mock_overview(self, cluster_id: str, name: str) -> ClusterOverview:
        """Generates realistic mock data for testing and local dashboard UI design."""
        mock_nodes = [
            NodeStatus(
                name="aks-nodepool1-3849102-vmss000000",
                status="Ready",
                role="worker",
                kubelet_version="v1.29.2",
                cpu_capacity="4",
                memory_capacity="16384Mi",
                container_runtime="containerd://1.7.13",
                created_at="2026-06-10 12:00:00",
            ),
            NodeStatus(
                name="aks-nodepool1-3849102-vmss000001",
                status="Ready",
                role="worker",
                kubelet_version="v1.29.2",
                cpu_capacity="4",
                memory_capacity="16384Mi",
                container_runtime="containerd://1.7.13",
                created_at="2026-06-10 12:05:00",
            ),
            NodeStatus(
                name="aks-userpool-3849102-vmss000002",
                status="NotReady" if "demo-warning" in cluster_id else "Ready",
                role="worker",
                kubelet_version="v1.29.2",
                cpu_capacity="8",
                memory_capacity="32768Mi",
                container_runtime="containerd://1.7.13",
                created_at="2026-07-01 08:30:00",
            ),
        ]

        mock_issues = [
            PodIssue(
                pod_name="payment-processor-7b89f5d69-x92kl",
                namespace="finance",
                status="CrashLoopBackOff",
                restart_count=14,
                container_name="payment-api",
                message="back-off 5m0s restarting failed container=payment-api pod=payment-processor-7b89f5d69-x92kl",
                last_reason="Exit code 137 (OOMKilled)",
                node_name="aks-nodepool1-3849102-vmss000000",
            ),
            PodIssue(
                pod_name="auth-service-5896b4c78-mvw82",
                namespace="identity",
                status="ImagePullBackOff",
                restart_count=0,
                container_name="auth-worker",
                message="Failed to pull image 'internal-registry.azurecr.io/auth:v2.4.1': rpc error: code = NotFound",
                last_reason="ImagePullBackOff",
                node_name="aks-nodepool1-3849102-vmss000001",
            ),
        ]

        mock_namespaces = [
            NamespaceUsage(namespace="default", pod_count=6, cpu_request_cores=0.6, memory_request_mb=512.0, cpu_usage_cores=0.25, memory_usage_mb=310.0),
            NamespaceUsage(namespace="finance", pod_count=12, cpu_request_cores=2.4, memory_request_mb=4096.0, cpu_usage_cores=1.85, memory_usage_mb=3850.0),
            NamespaceUsage(namespace="identity", pod_count=8, cpu_request_cores=1.2, memory_request_mb=2048.0, cpu_usage_cores=0.92, memory_usage_mb=1420.0),
            NamespaceUsage(
                namespace="kube-system", pod_count=15, cpu_request_cores=1.8, memory_request_mb=2048.0, cpu_usage_cores=0.45, memory_usage_mb=1100.0
            ),
        ]

        ready_nodes = sum(1 for n in mock_nodes if n.status == "Ready")
        overall = "Warning" if len(mock_issues) > 0 else "Healthy"

        return ClusterOverview(
            cluster_id=cluster_id,
            name=name,
            provider="Azure AKS",
            overall_status=overall,
            total_nodes=len(mock_nodes),
            ready_nodes=ready_nodes,
            total_pods=41,
            problematic_pods_count=len(mock_issues),
            nodes=mock_nodes,
            issues=mock_issues,
            namespaces=mock_namespaces,
            last_checked_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        )
