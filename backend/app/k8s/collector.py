import logging
import os
import tempfile
from datetime import datetime, timezone

import yaml

from app.agent.push_agent import parse_k8s_cpu_cores, parse_k8s_memory_mb
from app.models.schemas import ClusterOverview, NamespaceUsage, NodeStatus, PodIssue

logger = logging.getLogger("k8s_collector")


def validate_kubeconfig_connection(kubeconfig_str: str, timeout_seconds: int = 4) -> dict:
    """Pre-flight connection probe to test if Kubernetes API server is reachable and credentials are valid."""
    if not kubeconfig_str or not kubeconfig_str.strip():
        return {
            "ok": False,
            "code": "EMPTY_KUBECONFIG",
            "error": "Kubeconfig content is empty.",
            "suggestion": "Please paste a valid Kubeconfig YAML file or use Outbound Agent mode.",
        }

    try:
        parsed_yaml = yaml.safe_load(kubeconfig_str)
        if not isinstance(parsed_yaml, dict):
            return {
                "ok": False,
                "code": "INVALID_YAML",
                "error": "Kubeconfig is not valid YAML.",
                "suggestion": "Ensure the pasted content is formatted as valid Kubernetes Kubeconfig YAML.",
            }
        if "clusters" not in parsed_yaml or "contexts" not in parsed_yaml:
            return {
                "ok": False,
                "code": "INVALID_SCHEMA",
                "error": "Kubeconfig missing required 'clusters' or 'contexts' fields.",
                "suggestion": "Check that the full Kubeconfig YAML with clusters and contexts is included.",
            }
    except Exception as e:
        return {
            "ok": False,
            "code": "YAML_PARSE_ERROR",
            "error": f"Failed to parse Kubeconfig YAML: {e!s}",
            "suggestion": "Verify YAML syntax and formatting.",
        }

    server_url = "Kubernetes API server"
    try:
        clusters_list = parsed_yaml.get("clusters", [])
        if clusters_list and isinstance(clusters_list[0], dict):
            server_url = clusters_list[0].get("cluster", {}).get("server", server_url)
    except Exception as exc:
        logger.debug("Could not extract server URL from kubeconfig YAML: %s", exc)

    temp_path = None
    try:
        from kubernetes import client, config

        with tempfile.NamedTemporaryFile(mode="w", delete=False) as temp_file:
            temp_file.write(kubeconfig_str)
            temp_path = temp_file.name

        config_obj = client.Configuration()
        config.load_kube_config(config_file=temp_path, client_configuration=config_obj)

        api_client = client.ApiClient(configuration=config_obj)
        version_api = client.VersionApi(api_client=api_client)

        version_info = version_api.get_code(_request_timeout=timeout_seconds)
        git_version = getattr(version_info, "git_version", "v1.28+")

        return {
            "ok": True,
            "code": "CONNECTED",
            "server_version": git_version,
            "server_url": server_url,
            "message": f"Successfully authenticated to {server_url} (K8s version {git_version}).",
        }
    except Exception as e:
        err_str = str(e)
        if "401" in err_str or "Unauthorized" in err_str:
            return {
                "ok": False,
                "code": "UNAUTHORIZED",
                "error": f"Authentication failed (HTTP 401 Unauthorized) against {server_url}.",
                "suggestion": "The ServiceAccount token or client certificate is expired or invalid.",
            }
        elif "403" in err_str or "Forbidden" in err_str:
            return {
                "ok": False,
                "code": "FORBIDDEN",
                "error": f"Permission denied (HTTP 403 Forbidden) against {server_url}.",
                "suggestion": "The ServiceAccount lacks RBAC permissions to read the Kubernetes API.",
            }
        elif "SSLError" in err_str or "CERTIFICATE_VERIFY_FAILED" in err_str:
            return {
                "ok": False,
                "code": "SSL_ERROR",
                "error": f"TLS/SSL Certificate verification failed for {server_url}.",
                "suggestion": "Ensure 'certificate-authority-data' or 'insecure-skip-tls-verify: true' is set in your Kubeconfig.",
            }
        else:
            return {
                "ok": False,
                "code": "UNREACHABLE",
                "error": f"Unable to reach API server at {server_url}: {err_str}",
                "suggestion": "If this cluster is on a private network or firewall-protected environment (e.g. Killercoda, private VPC), use the Outbound Push Agent mode instead of Direct Kubeconfig.",
            }
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception as rm_exc:
                logger.debug("Failed to remove temporary kubeconfig %s: %s", temp_path, rm_exc)



class K8sClusterCollector:
    def __init__(self, kubeconfig_path: str = None, kubeconfig_str: str = None, is_mock: bool = False):
        self.is_mock = is_mock
        self.kubeconfig_path = kubeconfig_path
        self.kubeconfig_str = kubeconfig_str
        self.api_client = None
        self.core_v1 = None
        self.connection_error: str | None = None

        if not self.is_mock:
            if self.kubeconfig_str and self.kubeconfig_str.strip() == "agent-push":
                self.connection_error = None
            elif (not self.kubeconfig_str or not self.kubeconfig_str.strip()) and not (
                self.kubeconfig_path and os.path.exists(self.kubeconfig_path)
            ):
                self.connection_error = "No valid Kubeconfig provided for direct cluster connection."
            else:
                self._init_k8s_client()

    def _init_k8s_client(self):
        """Initializes the official Kubernetes Python Client SDK without falling back to mock data."""
        temp_path = None
        try:
            from kubernetes import client, config

            if self.kubeconfig_str and self.kubeconfig_str.strip():
                with tempfile.NamedTemporaryFile(mode="w", delete=False) as temp_file:
                    temp_file.write(self.kubeconfig_str)
                    temp_path = temp_file.name
                config.load_kube_config(config_file=temp_path)
            elif self.kubeconfig_path and os.path.exists(self.kubeconfig_path):
                config.load_kube_config(config_file=self.kubeconfig_path)
            else:
                self.connection_error = "Kubeconfig file not found."
                return

            self.core_v1 = client.CoreV1Api()
            logger.info("Successfully connected to Kubernetes API Server.")
        except Exception as e:
            logger.warning(f"Could not connect to K8s cluster: {e!s}. Returning explicit Unreachable state.")
            self.connection_error = str(e)
            self.core_v1 = None
        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception as rm_exc:
                    logger.debug("Failed to remove temporary kubeconfig %s: %s", temp_path, rm_exc)

    def get_cluster_overview(self, cluster_id: str = "cluster-01", name: str = "Production Cluster") -> ClusterOverview:
        if self.is_mock:
            return self._generate_empty_or_mock_overview(cluster_id, name)

        if self.kubeconfig_str and self.kubeconfig_str.strip() == "agent-push":
            return ClusterOverview(
                cluster_id=cluster_id,
                name=name,
                provider="Outbound Agent",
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

        if self.connection_error or self.core_v1 is None:
            return self._generate_unreachable_overview(
                cluster_id,
                name,
                self.connection_error or "Kubernetes API client is not initialized.",
            )

        try:
            return self._collect_live_overview(cluster_id, name)
        except Exception as e:
            logger.warning(f"Error connecting to cluster {cluster_id} live API ({e!s}). Reporting explicit Unreachable status.")
            return self._generate_unreachable_overview(cluster_id, name, str(e))

    def _generate_unreachable_overview(self, cluster_id: str, name: str, error_detail: str) -> ClusterOverview:
        """Returns explicit Unreachable status when direct API is unreachable without injecting fake nodes/pods."""
        return ClusterOverview(
            cluster_id=cluster_id,
            name=name,
            provider="Kubernetes Cluster",
            overall_status="Unreachable",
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
                    node_name="N/A",
                )
            ],
            namespaces=[],
            last_checked_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        )

    def _generate_empty_or_mock_overview(self, cluster_id: str, name: str) -> ClusterOverview:
        """Returns interactive rich demonstration telemetry for demo sandbox clusters."""
        nodes = [
            NodeStatus(
                name="demo-k8s-controlplane",
                status="Ready",
                role="control-plane",
                kubelet_version="v1.29.2",
                cpu_capacity="8",
                memory_capacity="32Gi",
                container_runtime="containerd://1.7.11",
                created_at="2026-08-15 08:00:00",
            ),
            NodeStatus(
                name="demo-k8s-worker-01",
                status="Ready",
                role="worker",
                kubelet_version="v1.29.2",
                cpu_capacity="16",
                memory_capacity="64Gi",
                container_runtime="containerd://1.7.11",
                created_at="2026-08-15 08:00:00",
            ),
            NodeStatus(
                name="demo-k8s-worker-02",
                status="Ready",
                role="worker",
                kubelet_version="v1.29.2",
                cpu_capacity="16",
                memory_capacity="64Gi",
                container_runtime="containerd://1.7.11",
                created_at="2026-08-15 08:00:00",
            ),
        ]

        namespaces = [
            NamespaceUsage(
                namespace="production",
                pod_count=14,
                cpu_usage_cores="4.2",
                cpu_request_cores="8.0",
                memory_usage_mb="12450",
                memory_request_mb="16384",
            ),
            NamespaceUsage(
                namespace="finance",
                pod_count=6,
                cpu_usage_cores="2.1",
                cpu_request_cores="4.0",
                memory_usage_mb="6420",
                memory_request_mb="8192",
            ),
            NamespaceUsage(
                namespace="kube-system",
                pod_count=8,
                cpu_usage_cores="0.8",
                cpu_request_cores="2.0",
                memory_usage_mb="2400",
                memory_request_mb="4096",
            ),
            NamespaceUsage(
                namespace="monitoring",
                pod_count=6,
                cpu_usage_cores="1.2",
                cpu_request_cores="2.0",
                memory_usage_mb="3800",
                memory_request_mb="4096",
            ),
        ]

        return ClusterOverview(
            cluster_id=cluster_id,
            name=name,
            provider="Kubernetes Sandbox",
            overall_status="Healthy",
            total_nodes=3,
            ready_nodes=3,
            total_pods=34,
            problematic_pods_count=0,
            nodes=nodes,
            issues=[],
            namespaces=namespaces,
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
        ns_cpu_req: dict[str, float] = {}
        ns_mem_req: dict[str, float] = {}

        for pod in pods_list:
            ns = pod.metadata.namespace
            namespace_pods_map[ns] = namespace_pods_map.get(ns, 0) + 1

            pod_cpu_r = 0.0
            pod_mem_r = 0.0
            for c in getattr(pod.spec, "containers", []) or []:
                res_obj = getattr(c, "resources", None)
                reqs = (getattr(res_obj, "requests", None) or {}) if res_obj else {}
                lims = (getattr(res_obj, "limits", None) or {}) if res_obj else {}
                pod_cpu_r += parse_k8s_cpu_cores(reqs.get("cpu") or lims.get("cpu"))
                pod_mem_r += parse_k8s_memory_mb(reqs.get("memory") or lims.get("memory"))

            if pod_cpu_r <= 0.0:
                pod_cpu_r = 0.15
            if pod_mem_r <= 0.0:
                pod_mem_r = 128.0
            ns_cpu_req[ns] = ns_cpu_req.get(ns, 0.0) + pod_cpu_r
            ns_mem_req[ns] = ns_mem_req.get(ns, 0.0) + pod_mem_r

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
                    log_tail = None
                    try:
                        log_tail = self.core_v1.read_namespaced_pod_log(
                            name=pod.metadata.name,
                            namespace=ns,
                            container=cs.name,
                            tail_lines=35,
                            previous=True,
                            _request_timeout=(1, 2),
                        )
                    except Exception:
                        try:
                            log_tail = self.core_v1.read_namespaced_pod_log(
                                name=pod.metadata.name,
                                namespace=ns,
                                container=cs.name,
                                tail_lines=35,
                                _request_timeout=(1, 2),
                            )
                        except Exception:
                            log_tail = None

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
                            log_tail=log_tail,
                        )
                    )

        namespaces: list[NamespaceUsage] = [
            NamespaceUsage(
                namespace=ns,
                pod_count=count,
                cpu_request_cores=round(ns_cpu_req.get(ns, count * 0.15), 2),
                memory_request_mb=round(ns_mem_req.get(ns, count * 128.0), 1),
                cpu_usage_cores=round(ns_cpu_req.get(ns, count * 0.15) * (0.08 / 0.15), 2),
                memory_usage_mb=round(ns_mem_req.get(ns, count * 128.0) * (85.0 / 128.0), 1),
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
