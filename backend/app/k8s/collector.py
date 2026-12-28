import ipaddress
import logging
import os
import re
import tempfile
from datetime import datetime, timezone
from urllib.parse import urlparse

import yaml

from app.agent.push_agent import parse_k8s_cpu_cores, parse_k8s_memory_mb
from app.core.egress import is_strict_environment, validate_outbound_url
from app.models.schemas import ClusterOverview, NamespaceUsage, NodeStatus, PodIssue
from app.services.secret_masking import mask_text

logger = logging.getLogger("k8s_collector")

# Shown in place of a report time until a cluster's agent has reported once: a time would make it look checked.
AWAITING_REPORT = "Waiting for the first report"

MAX_KUBECONFIG_BYTES = 512 * 1024
# A container waiting for one of these reasons is an issue. The same list as the agent's (push_agent.py), so a
# cluster reports the same issues whether it is read with a kubeconfig or by the agent. ContainerCreating is not one:
# every pod passes through it during a normal rollout.
ISSUE_WAITING_REASONS = frozenset(
    {
        "CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "OOMKilled", "CreateContainerConfigError", "InvalidImageName",
        "CreateContainerError", "RunContainerError", "ErrImageNeverPull",
    }
)
# The Kubernetes client leaves urllib3 at its default of 3 retries, so every API call could block for 4x its
# timeout against an unreachable server (a 4 s onboarding probe took 16 s). Callers already retry at their own
# level (the user re-submits, the poller runs again next cycle), so a request fails after one attempt.
K8S_API_RETRIES = 0
_MAX_YAML_ANCHOR_ALIASES = 50
_YAML_ANCHOR_RE = re.compile(r"(?:^|\s)[&*][A-Za-z0-9_-]+")
_FORBIDDEN_USER_KEYS = {"exec", "auth-provider", "tokenFile", "client-certificate", "client-key"}
_ALLOWED_USER_KEYS = {
    "token",
    "client-certificate-data",
    "client-key-data",
    "username",
    "password",
    "impersonate",
    "impersonate-groups",
    "impersonate-uid",
}
_FORBIDDEN_CLUSTER_KEYS = {"certificate-authority", "proxy-url"}
_ALLOWED_CLUSTER_KEYS = {
    "server",
    "certificate-authority-data",
    "insecure-skip-tls-verify",
    "tls-server-name",
}
_ALWAYS_BLOCKED_K8S_HOSTS = {
    "localhost",
    "127.0.0.1",
    "::1",
    "0.0.0.0",
    "169.254.169.254",
    "metadata",
    "metadata.google.internal",
    "kubernetes",
    "kubernetes.default",
    "kubernetes.default.svc",
    "kubernetes.default.svc.cluster.local",
}
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")


class KubeconfigSecurityError(ValueError):
    def __init__(self, code: str, message: str, suggestion: str) -> None:
        super().__init__(message)
        self.code = code
        self.suggestion = suggestion


def _validate_k8s_server_url(server_url: str) -> str:
    clean = (server_url or "").strip()
    if not clean:
        raise KubeconfigSecurityError(
            "INVALID_SCHEMA",
            "Kubeconfig cluster entry is missing 'server' URL.",
            "Include a valid https:// Kubernetes API server URL.",
        )
    parsed = urlparse(clean)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("https", "http"):
        raise KubeconfigSecurityError(
            "FORBIDDEN_SERVER_URL",
            f"Unsupported Kubernetes server URL scheme '{scheme}'.",
            "Use an https:// Kubernetes API server endpoint.",
        )
    if is_strict_environment() and scheme != "https":
        raise KubeconfigSecurityError(
            "FORBIDDEN_SERVER_URL",
            "Only https:// Kubernetes API server URLs are permitted in production.",
            "Configure TLS on the API server or use Outbound Push Agent mode.",
        )
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise KubeconfigSecurityError(
            "INVALID_SCHEMA",
            "Kubeconfig server URL is missing a valid hostname.",
            "Ensure 'clusters[].cluster.server' contains a valid host.",
        )
    if (
        host in _ALWAYS_BLOCKED_K8S_HOSTS
        or host.endswith(".svc")
        or host.endswith(".cluster.local")
        or host.endswith(".internal")
        or host.endswith(".local")
    ):
        raise KubeconfigSecurityError(
            "SSRF_BLOCKED",
            f"Security Guard: Kubernetes server host '{host}' is blocked (internal/loopback/metadata endpoint).",
            "For private or in-cluster networks, deploy the Outbound Push Agent instead of Direct Kubeconfig.",
        )
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        if (
            ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_unspecified
            or (isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NET)
        ):
            raise KubeconfigSecurityError(
                "SSRF_BLOCKED",
                f"Security Guard: Kubernetes server IP '{host}' is blocked.",
                "Use a reachable cluster endpoint or deploy the Outbound Push Agent.",
            )

    allow_private = os.getenv("ALLOW_PRIVATE_K8S_API", "false").strip().lower() in ("1", "true", "yes")
    if is_strict_environment() and not allow_private:
        try:
            validate_outbound_url(clean, allow_local_ollama=False)
        except ValueError as exc:
            raise KubeconfigSecurityError(
                "SSRF_BLOCKED",
                str(exc),
                "For private VPC clusters, deploy the Outbound Push Agent or set ALLOW_PRIVATE_K8S_API=true in self-hosted environments.",
            ) from exc
    return clean


def sanitize_and_validate_kubeconfig(kubeconfig_str: str) -> tuple[dict, str]:
    """Parses, validates, and strips kubeconfig YAML down to an inline-only allowlisted structure (no exec, tokenFile, or local file paths)."""
    if len(kubeconfig_str.encode("utf-8", errors="ignore")) > MAX_KUBECONFIG_BYTES:
        raise KubeconfigSecurityError(
            "KUBECONFIG_TOO_LARGE",
            "Kubeconfig exceeds maximum size limit (512 KiB).",
            "Provide a single-cluster Kubeconfig with inline credentials.",
        )
    if len(_YAML_ANCHOR_RE.findall(kubeconfig_str)) > _MAX_YAML_ANCHOR_ALIASES:
        raise KubeconfigSecurityError(
            "INVALID_YAML",
            "Kubeconfig contains excessive YAML anchors/aliases.",
            "Remove YAML anchors/aliases from the Kubeconfig.",
        )

    parsed_yaml = yaml.safe_load(kubeconfig_str)
    if not isinstance(parsed_yaml, dict):
        raise KubeconfigSecurityError(
            "INVALID_YAML",
            "Kubeconfig is not valid YAML.",
            "Ensure the pasted content is formatted as valid Kubernetes Kubeconfig YAML.",
        )

    raw_clusters = parsed_yaml.get("clusters")
    raw_contexts = parsed_yaml.get("contexts")
    if not isinstance(raw_clusters, list) or not raw_clusters or not isinstance(raw_contexts, list) or not raw_contexts:
        raise KubeconfigSecurityError(
            "INVALID_SCHEMA",
            "Kubeconfig missing required 'clusters' or 'contexts' fields.",
            "Check that the full Kubeconfig YAML with clusters and contexts is included.",
        )

    all_contexts = []
    for idx, ctx_entry in enumerate(raw_contexts):
        if not isinstance(ctx_entry, dict) or not isinstance(ctx_entry.get("context"), dict):
            continue
        ctx_inner = ctx_entry["context"]
        clean_ctx = {"cluster": str(ctx_inner.get("cluster") or "").strip()}
        if not clean_ctx["cluster"]:
            continue
        if ctx_inner.get("user") is not None:
            clean_ctx["user"] = str(ctx_inner["user"]).strip()
        if ctx_inner.get("namespace") is not None:
            clean_ctx["namespace"] = str(ctx_inner["namespace"]).strip()
        all_contexts.append({"name": str(ctx_entry.get("name") or f"ctx-{idx}").strip(), "context": clean_ctx})

    if not all_contexts:
        raise KubeconfigSecurityError(
            "INVALID_SCHEMA",
            "Kubeconfig contains no valid context definitions.",
            "Ensure 'contexts' maps a valid 'cluster' and 'user'.",
        )

    requested_ctx_name = str(parsed_yaml.get("current-context") or "").strip()
    active_ctx = None
    if requested_ctx_name:
        for c_item in all_contexts:
            if c_item["name"] == requested_ctx_name:
                active_ctx = c_item
                break
        if active_ctx is None:
            raise KubeconfigSecurityError(
                "INVALID_SCHEMA",
                f"Kubeconfig current-context '{requested_ctx_name}' was not found in contexts.",
                "Verify 'current-context' matches one of the defined context names.",
            )
    else:
        active_ctx = all_contexts[0]

    target_cluster_name = active_ctx["context"]["cluster"]
    target_user_name = active_ctx["context"].get("user")

    matched_cluster_entry = None
    for entry in raw_clusters:
        if isinstance(entry, dict) and str(entry.get("name") or "").strip() == target_cluster_name:
            matched_cluster_entry = entry
            break
    if matched_cluster_entry is None and len(raw_clusters) == 1 and isinstance(raw_clusters[0], dict):
        matched_cluster_entry = raw_clusters[0]
    if matched_cluster_entry is None or not isinstance(matched_cluster_entry.get("cluster"), dict):
        raise KubeconfigSecurityError(
            "INVALID_SCHEMA",
            f"Kubeconfig cluster '{target_cluster_name}' referenced by active context was not found.",
            "Ensure the active context references a cluster present in 'clusters'.",
        )

    c_dict = matched_cluster_entry["cluster"]
    forbidden_c = _FORBIDDEN_CLUSTER_KEYS.intersection(c_dict.keys())
    if forbidden_c:
        bad = ", ".join(sorted(forbidden_c))
        raise KubeconfigSecurityError(
            "FORBIDDEN_KUBECONFIG_DIRECTIVE",
            f"Security Guard: Kubeconfig cluster directive(s) [{bad}] are prohibited.",
            "Embed inline base64 'certificate-authority-data' instead of local file paths or proxy URLs.",
        )
    primary_server = _validate_k8s_server_url(str(c_dict.get("server") or ""))
    filtered_c = {k: v for k, v in c_dict.items() if k in _ALLOWED_CLUSTER_KEYS}
    filtered_c["server"] = primary_server
    clean_clusters = [{"name": target_cluster_name, "cluster": filtered_c}]

    clean_users = []
    raw_users = parsed_yaml.get("users") or []
    if isinstance(raw_users, list) and raw_users:
        matched_user_entry = None
        if target_user_name:
            for u_entry in raw_users:
                if isinstance(u_entry, dict) and str(u_entry.get("name") or "").strip() == target_user_name:
                    matched_user_entry = u_entry
                    break
        if matched_user_entry is None and len(raw_users) == 1 and isinstance(raw_users[0], dict):
            matched_user_entry = raw_users[0]
        if matched_user_entry is not None:
            u_dict = matched_user_entry.get("user") or {}
            if not isinstance(u_dict, dict):
                raise KubeconfigSecurityError(
                    "INVALID_SCHEMA",
                    "Malformed user entry in Kubeconfig.",
                    "Ensure each user item contains a valid 'user' mapping.",
                )
            forbidden_u = _FORBIDDEN_USER_KEYS.intersection(u_dict.keys())
            if forbidden_u:
                bad = ", ".join(sorted(forbidden_u))
                raise KubeconfigSecurityError(
                    "FORBIDDEN_KUBECONFIG_DIRECTIVE",
                    f"Security Guard: Kubeconfig user directive(s) [{bad}] are prohibited on the server.",
                    "Use inline ServiceAccount 'token' or base64 'client-certificate-data'/'client-key-data' (or deploy the Outbound Agent).",
                )
            filtered_u = {k: v for k, v in u_dict.items() if k in _ALLOWED_USER_KEYS}
            clean_users.append(
                {
                    "name": target_user_name or str(matched_user_entry.get("name") or "user-0"),
                    "user": filtered_u,
                }
            )

    sanitized = {
        "apiVersion": str(parsed_yaml.get("apiVersion") or "v1"),
        "kind": "Config",
        "clusters": clean_clusters,
        "contexts": [active_ctx],
        "current-context": active_ctx["name"],
        "users": clean_users,
        "preferences": {},
    }
    return sanitized, primary_server


def _probe_failure_kind(exc: BaseException) -> str:
    """What a failed connection probe ran into, from the exception itself, never from its text.

    The text of a connection error includes a Python object's memory address
    (`<HTTPSConnection object at 0x7f...403...>`), so matching "401"/"403" in it reported an unreachable server as
    a permission or authentication failure whenever the address happened to contain those digits.
    """
    import ssl

    from kubernetes.client.exceptions import ApiException
    from urllib3.exceptions import MaxRetryError
    from urllib3.exceptions import SSLError as Urllib3SSLError

    if isinstance(exc, ApiException):
        if exc.status == 401:
            return "UNAUTHORIZED"
        if exc.status == 403:
            return "FORBIDDEN"
        return "UNREACHABLE"
    cause = exc.reason if isinstance(exc, MaxRetryError) else exc
    if isinstance(cause, (Urllib3SSLError, ssl.SSLError)):
        return "SSL_ERROR"
    return "UNREACHABLE"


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
        sanitized_dict, server_url = sanitize_and_validate_kubeconfig(kubeconfig_str)
    except KubeconfigSecurityError as sec_err:
        return {
            "ok": False,
            "code": sec_err.code,
            "error": str(sec_err),
            "suggestion": sec_err.suggestion,
        }
    except Exception as e:
        return {
            "ok": False,
            "code": "YAML_PARSE_ERROR",
            "error": f"Failed to parse Kubeconfig YAML: {e!s}",
            "suggestion": "Verify YAML syntax and formatting.",
        }

    temp_path = None
    try:
        from kubernetes import client, config

        with tempfile.NamedTemporaryFile(mode="w", delete=False, encoding="utf-8") as temp_file:
            yaml.safe_dump(sanitized_dict, temp_file)
            temp_path = temp_file.name

        config_obj = client.Configuration()
        config.load_kube_config(config_file=temp_path, client_configuration=config_obj)
        config_obj.retries = K8S_API_RETRIES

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
        kind = _probe_failure_kind(e)
        if kind == "UNAUTHORIZED":
            return {
                "ok": False,
                "code": "UNAUTHORIZED",
                "error": f"Authentication failed (HTTP 401 Unauthorized) against {server_url}.",
                "suggestion": "The ServiceAccount token or client certificate is expired or invalid.",
            }
        elif kind == "FORBIDDEN":
            return {
                "ok": False,
                "code": "FORBIDDEN",
                "error": f"Permission denied (HTTP 403 Forbidden) against {server_url}.",
                "suggestion": "The ServiceAccount lacks RBAC permissions to read the Kubernetes API.",
            }
        elif kind == "SSL_ERROR":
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
        self.apps_v1 = None
        self.custom_api = None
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
        """Initializes the official Kubernetes Python Client SDK using sanitized inline credentials only."""
        temp_path = None
        try:
            from kubernetes import client, config

            if self.kubeconfig_str and self.kubeconfig_str.strip():
                raw_yaml = self.kubeconfig_str
            elif self.kubeconfig_path and os.path.exists(self.kubeconfig_path):
                with open(self.kubeconfig_path, "r", encoding="utf-8") as kc_file:
                    raw_yaml = kc_file.read()
            else:
                self.connection_error = "Kubeconfig file not found."
                return

            sanitized_dict, _ = sanitize_and_validate_kubeconfig(raw_yaml)
            with tempfile.NamedTemporaryFile(mode="w", delete=False, encoding="utf-8") as temp_file:
                yaml.safe_dump(sanitized_dict, temp_file)
                temp_path = temp_file.name

            config_obj = client.Configuration()
            config.load_kube_config(config_file=temp_path, client_configuration=config_obj)
            config_obj.retries = K8S_API_RETRIES
            self.api_client = client.ApiClient(configuration=config_obj)
            self.core_v1 = client.CoreV1Api(api_client=self.api_client)
            self.apps_v1 = client.AppsV1Api(api_client=self.api_client)
            self.custom_api = client.CustomObjectsApi(api_client=self.api_client)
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
                last_checked_at=AWAITING_REPORT,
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



    def _collect_deployment_replicas(self) -> list[dict]:
        """Deployment copy counts and rollout strategy (empty when the API or RBAC does not allow listing them)."""
        if self.apps_v1 is None:
            return []
        try:
            items = self.apps_v1.list_deployment_for_all_namespaces(_request_timeout=(2, 4)).items
        except Exception as exc:
            logger.debug("Deployment listing skipped: %s", exc)
            return []
        return [
            {
                "name": d.metadata.name,
                "namespace": d.metadata.namespace,
                "replicas": int((d.spec and d.spec.replicas) or 0),
                "ready_replicas": int((d.status and d.status.ready_replicas) or 0),
                "strategy": str((d.spec and d.spec.strategy and d.spec.strategy.type) or "RollingUpdate"),
            }
            for d in items
            if d.metadata and d.metadata.name
        ]

    def _measured_pod_usage(self) -> "dict[tuple[str, str], tuple[float, float]] | None":
        """Each pod's CPU (cores) and memory (MiB) use from metrics-server, by (namespace, pod). None when it can't be
        read (no metrics-server, or RBAC doesn't allow it): usage is then reported as unknown, never estimated."""
        if self.custom_api is None:
            return None
        try:
            items = self.custom_api.list_cluster_custom_object("metrics.k8s.io", "v1beta1", "pods", _request_timeout=(2, 4))
        except Exception as exc:
            logger.debug("Pod metrics unavailable: %s", exc)
            return None
        usage: dict[tuple[str, str], tuple[float, float]] = {}
        for item in (items or {}).get("items") or []:
            meta = item.get("metadata") or {}
            containers = item.get("containers") or []
            cpu = sum(parse_k8s_cpu_cores((c.get("usage") or {}).get("cpu")) for c in containers)
            mem = sum(parse_k8s_memory_mb((c.get("usage") or {}).get("memory")) for c in containers)
            usage[(meta.get("namespace") or "default", meta.get("name") or "")] = (cpu, mem)
        return usage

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
        ns_without_requests: dict[str, int] = {}
        pod_usage = self._measured_pod_usage()
        ns_cpu_use: dict[str, float] = {}
        ns_mem_use: dict[str, float] = {}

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

            # A pod without a request is counted as such, not given an invented one.
            if pod_cpu_r <= 0.0 or pod_mem_r <= 0.0:
                ns_without_requests[ns] = ns_without_requests.get(ns, 0) + 1
            ns_cpu_req[ns] = ns_cpu_req.get(ns, 0.0) + pod_cpu_r
            ns_mem_req[ns] = ns_mem_req.get(ns, 0.0) + pod_mem_r
            used = (pod_usage or {}).get((ns, pod.metadata.name))
            if used is not None:
                ns_cpu_use[ns] = ns_cpu_use.get(ns, 0.0) + used[0]
                ns_mem_use[ns] = ns_mem_use.get(ns, 0.0) + used[1]

            # Check container statuses for crash loops / OOMKilled / errors
            # A pod being deleted is stopped on purpose: how its containers end is no failure (as in the agent).
            deleted = getattr(pod.metadata, "deletion_timestamp", None)
            container_statuses = [] if deleted else pod.status.container_statuses or []
            for cs in container_statuses:
                is_issue = False
                issue_status = "Unknown"
                msg = None
                last_reason = None

                # Check waiting state
                if cs.state.waiting:
                    reason = cs.state.waiting.reason
                    if reason in ISSUE_WAITING_REASONS:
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
                            message=mask_text(msg),
                            last_reason=last_reason,
                            node_name=pod.spec.node_name,
                            log_tail=mask_text(log_tail),
                        )
                    )

        namespaces: list[NamespaceUsage] = [
            NamespaceUsage(
                namespace=ns,
                pod_count=count,
                cpu_request_cores=round(ns_cpu_req.get(ns, 0.0), 2),
                memory_request_mb=round(ns_mem_req.get(ns, 0.0), 1),
                cpu_usage_cores=round(ns_cpu_use.get(ns, 0.0), 2) if pod_usage is not None else None,
                memory_usage_mb=round(ns_mem_use.get(ns, 0.0), 1) if pod_usage is not None else None,
                pods_without_requests=ns_without_requests.get(ns, 0),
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
            deployments=self._collect_deployment_replicas(),
            last_checked_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        )
