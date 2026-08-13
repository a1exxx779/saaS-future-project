
from pydantic import BaseModel


class NodeStatus(BaseModel):
    name: str
    status: str  # "Ready", "NotReady", "Unknown"
    role: str    # "control-plane", "worker"
    kubelet_version: str
    cpu_capacity: str
    memory_capacity: str
    container_runtime: str
    created_at: str | None = None

class PodIssue(BaseModel):
    pod_name: str
    namespace: str
    status: str  # "CrashLoopBackOff", "OOMKilled", "ImagePullBackOff", "Pending", "Error"
    restart_count: int
    container_name: str
    message: str | None = None
    last_reason: str | None = None
    node_name: str | None = None

class NamespaceUsage(BaseModel):
    namespace: str
    pod_count: int
    cpu_request_cores: float
    memory_request_mb: float
    cpu_usage_cores: float | None = 0.0
    memory_usage_mb: float | None = 0.0

class ClusterOverview(BaseModel):
    cluster_id: str
    name: str
    provider: str  # "AKS", "EKS", "GKE", "Kind", "Generic K8s"
    overall_status: str  # "Healthy", "Warning", "Critical"
    total_nodes: int
    ready_nodes: int
    total_pods: int
    problematic_pods_count: int
    nodes: list[NodeStatus] = []
    issues: list[PodIssue] = []
    namespaces: list[NamespaceUsage] = []
    last_checked_at: str

class ClusterAddRequest(BaseModel):
    name: str
    provider: str = "Generic K8s"
    kubeconfig_content: str | None = None
    is_mock: bool = False

class AlertWebhookPayload(BaseModel):
    cluster_id: str
    cluster_name: str
    alert_type: str  # "NODE_DOWN", "POD_CRASH_LOOP", "RESOURCE_HIGH"
    severity: str    # "WARNING", "CRITICAL"
    summary: str
    details: list[str]
    timestamp: str
