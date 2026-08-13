from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime

class NodeStatus(BaseModel):
    name: str
    status: str  # "Ready", "NotReady", "Unknown"
    role: str    # "control-plane", "worker"
    kubelet_version: str
    cpu_capacity: str
    memory_capacity: str
    container_runtime: str
    created_at: Optional[str] = None

class PodIssue(BaseModel):
    pod_name: str
    namespace: str
    status: str  # "CrashLoopBackOff", "OOMKilled", "ImagePullBackOff", "Pending", "Error"
    restart_count: int
    container_name: str
    message: Optional[str] = None
    last_reason: Optional[str] = None
    node_name: Optional[str] = None

class NamespaceUsage(BaseModel):
    namespace: str
    pod_count: int
    cpu_request_cores: float
    memory_request_mb: float
    cpu_usage_cores: Optional[float] = 0.0
    memory_usage_mb: Optional[float] = 0.0

class ClusterOverview(BaseModel):
    cluster_id: str
    name: str
    provider: str  # "AKS", "EKS", "GKE", "Kind", "Generic K8s"
    overall_status: str  # "Healthy", "Warning", "Critical"
    total_nodes: int
    ready_nodes: int
    total_pods: int
    problematic_pods_count: int
    nodes: List[NodeStatus] = []
    issues: List[PodIssue] = []
    namespaces: List[NamespaceUsage] = []
    last_checked_at: str

class ClusterAddRequest(BaseModel):
    name: str
    provider: str = "Generic K8s"
    kubeconfig_content: Optional[str] = None
    is_mock: bool = False

class AlertWebhookPayload(BaseModel):
    cluster_id: str
    cluster_name: str
    alert_type: str  # "NODE_DOWN", "POD_CRASH_LOOP", "RESOURCE_HIGH"
    severity: str    # "WARNING", "CRITICAL"
    summary: str
    details: List[str]
    timestamp: str
