from datetime import datetime
from typing import Optional

from pydantic import BaseModel, field_validator

from app.core.time_utils import format_utc_iso


class UserRegister(BaseModel):
    email: str
    password: str
    full_name: Optional[str] = None
    org_id: Optional[str] = None
    invite_token: Optional[str] = None

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: str) -> str:
        v = v.strip()
        if "@" not in v or "." not in v.split("@")[-1] or len(v) < 5:
            raise ValueError("Invalid email address format.")
        return v

    @field_validator("password")
    @classmethod
    def validate_password_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long.")
        return v


class OrgInviteCreate(BaseModel):
    email: Optional[str] = None
    role: str = "viewer"
    expires_hours: int = 72


class OrgMemberUpdate(BaseModel):
    role: Optional[str] = None
    is_active: Optional[bool] = None


class OrgOidcConfigUpdate(BaseModel):
    enabled: bool = False
    provider_name: str = "OIDC SSO"
    issuer_url: str = ""
    client_id: str = ""
    client_secret: Optional[str] = None
    scopes: str = "openid email profile"
    allowed_domains: list[str] = []
    default_role: str = "viewer"
    auto_provision: bool = True


class OrgOidcVerifyRequest(BaseModel):
    issuer_url: Optional[str] = None


class OidcStartRequest(BaseModel):
    org_id: str = "org-default"
    redirect_uri: str


class OidcCallbackRequest(BaseModel):
    code: str
    state: str


class UserLogin(BaseModel):
    email: str
    password: str


class UserResponse(BaseModel):
    id: str
    email: str
    full_name: Optional[str] = None
    org_id: str = "org-default"
    role: str = "admin"
    created_at: Optional[str] = None

    @field_validator("created_at", mode="before")
    @classmethod
    def _coerce_created_at(cls, v):
        return format_utc_iso(v) if isinstance(v, datetime) else v


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    user: UserResponse


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: Optional[str] = None


class NodeStatus(BaseModel):
    name: str
    status: str = "Ready"  # "Ready", "NotReady", "Unknown"
    role: str = "worker"  # "control-plane", "worker"
    kubelet_version: str = ""
    cpu_capacity: str = "0"
    memory_capacity: str = "0Mi"
    container_runtime: str = "containerd"
    created_at: Optional[str] = None


class PodIssue(BaseModel):
    pod_name: str
    namespace: str
    status: str  # "CrashLoopBackOff", "OOMKilled", "ImagePullBackOff", "Pending", "Error"
    restart_count: int = 0
    container_name: Optional[str] = "main"
    image: Optional[str] = None
    deployment_revision: Optional[str] = None
    configmap_refs: Optional[list[str]] = None
    pod_template_hash: Optional[str] = None
    message: Optional[str] = None
    last_reason: Optional[str] = None
    node_name: Optional[str] = None
    log_tail: Optional[str] = None
    recent_events: Optional[list[str]] = None
    ai_provider: Optional[str] = None
    root_cause: Optional[str] = None
    action_type: Optional[str] = None
    suggested_action: Optional[str] = None
    kubectl_fix_cmd: Optional[str] = None
    blast_radius: Optional[list[str]] = None
    confidence_score: Optional[float] = None
    auto_heal_throttled: Optional[bool] = False


class WorkloadSummary(BaseModel):
    namespace: str = "default"
    pod_name: str
    image: Optional[str] = None
    deployment_revision: Optional[str] = None
    configmap_refs: Optional[list[str]] = None
    pod_template_hash: Optional[str] = None
    ready: str = "1/1"
    status: str = "Running"
    memory_pct: int = 25
    restart_count: int = 0
    age: str = "1d"
    isWarning: Optional[bool] = False
    warningMsg: Optional[str] = None


class NamespaceUsage(BaseModel):
    namespace: str
    pod_count: int = 0
    cpu_request_cores: float = 0.0
    memory_request_mb: float = 0.0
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
    nodes: list[NodeStatus] = []
    issues: list[PodIssue] = []
    namespaces: list[NamespaceUsage] = []
    workloads: list[WorkloadSummary] = []
    deployments: list[dict] = []
    configmaps: list[dict] = []
    security_findings: list[dict] = []
    pvcs: list[dict] = []
    last_checked_at: str
    agent_version: Optional[str] = None
    agent_token: Optional[str] = None
    token_prefix: Optional[str] = None
    is_mock: Optional[bool] = False
    connection_mode: Optional[str] = None


class ClusterTokenResponse(BaseModel):
    cluster_id: str
    token_prefix: str
    agent_token: Optional[str] = None
    created_at: str
    last_used_at: Optional[str] = None
    is_revoked: bool = False

    @field_validator("created_at", "last_used_at", mode="before")
    @classmethod
    def _coerce_dt_fields(cls, v):
        return format_utc_iso(v) if isinstance(v, datetime) else v


class ClusterAddRequest(BaseModel):
    name: str
    provider: str = "Generic K8s"
    kubeconfig_content: Optional[str] = None
    is_mock: bool = False
    connection_mode: Optional[str] = None


class AlertWebhookPayload(BaseModel):
    cluster_id: str
    cluster_name: str
    alert_type: str
    severity: str
    summary: str
    details: list[str]
    timestamp: str

