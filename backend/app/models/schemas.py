from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, ValidationInfo, computed_field, field_validator

from app.core.password_policy import password_policy_violation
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
    def validate_password_policy(cls, v: str, info: ValidationInfo) -> str:
        reason = password_policy_violation(v, email=(info.data or {}).get("email"))
        if reason:
            raise ValueError(reason)
        return v


class SignupConfirmRequest(BaseModel):
    """The token in the emailed link and the password chosen at sign-up."""

    token: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class PasswordForgotRequest(BaseModel):
    email: str = Field(min_length=1, max_length=320)


class PasswordResetRequest(BaseModel):
    """The token in the emailed link and the new password, which is checked against the account's address too."""

    token: str = Field(min_length=1, max_length=4000)
    password: str = Field(min_length=1, max_length=200)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class OrgInviteCreate(BaseModel):
    email: Optional[str] = None
    role: str = "viewer"
    expires_hours: int = 72
    # The clusters the new member may see; only used with `all_clusters` off.
    all_clusters: bool = True
    cluster_ids: list[str] = Field(default_factory=list, max_length=500)


class NewOrgInviteCreate(BaseModel):
    email: str = Field(max_length=300)
    org_name: str = Field(max_length=300)
    expires_hours: int = Field(default=168, ge=1, le=720)


class OrgMemberUpdate(BaseModel):
    role: Optional[str] = None
    is_active: Optional[bool] = None
    # Which clusters the member may see: all, or (`all_clusters` off) those in `cluster_ids`. Left out: as it is.
    all_clusters: Optional[bool] = None
    cluster_ids: list[str] = Field(default_factory=list, max_length=500)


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


class OrgSamlConfigUpdate(BaseModel):
    """A field left out (None) keeps its saved value."""

    enabled: Optional[bool] = None
    provider_name: Optional[str] = Field(default=None, max_length=80)
    idp_entity_id: Optional[str] = Field(default=None, max_length=1024)
    idp_sso_url: Optional[str] = Field(default=None, max_length=2048)
    idp_certificates: Optional[str] = Field(default=None, max_length=32768)
    allowed_domains: Optional[list[str]] = None
    default_role: Optional[str] = None
    auto_provision: Optional[bool] = None


class SamlStartRequest(BaseModel):
    org_id: str = Field(max_length=64)
    return_origin: str = Field(max_length=256)
    # base64url(SHA-256(verifier)); the browser keeps the verifier and sends it to /auth/saml/exchange.
    challenge: str = Field(max_length=64)


class SamlExchangeRequest(BaseModel):
    code: str = Field(max_length=4096, pattern=r"^[A-Za-z0-9_.-]+$")
    verifier: str = Field(max_length=128, pattern=r"^[A-Za-z0-9_-]{43,}$")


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
    org_id: str
    role: str = "admin"
    created_at: Optional[str] = None
    mfa_enabled: bool = False
    limited_to_clusters: bool = False  # an admin chose which clusters they see; every list holds only those
    # The only clusters an operator may change, when they see others too. None: all they see, as far as their role goes.
    operator_clusters: Optional[list[str]] = None
    can_invite_organizations: bool = False  # runs this server (OPERATOR_EMAILS), so may invite new customers

    @field_validator("created_at", mode="before")
    @classmethod
    def _coerce_created_at(cls, v):
        return format_utc_iso(v) if isinstance(v, datetime) else v


class TokenResponse(BaseModel):
    """`refresh_token` is null for the browser app (`X-Zelqora-Session: cookie`): it is in the cookie of the answer."""

    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    user: UserResponse


class LoginResponse(BaseModel):
    """Either a full session (access_token + user) or an MFA step: `mfa_required` (enter a code) or
    `mfa_enrollment_required` (the org requires MFA; enroll first). `mfa_token` is a 5-minute token that
    only the /auth/mfa/* endpoints accept. After a sign-up, `email_confirmation_required` says that nothing is created
    until the link in the email is used."""

    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    user: Optional[UserResponse] = None
    mfa_required: bool = False
    mfa_enrollment_required: bool = False
    mfa_token: Optional[str] = None
    mfa_token_expires_in: Optional[int] = None
    email_confirmation_required: bool = False


class MfaVerifyRequest(BaseModel):
    mfa_token: str
    code: str


class MfaCodeRequest(BaseModel):
    code: str


class MfaDisableRequest(BaseModel):
    password: str
    code: str


class OrgSecurityUpdate(BaseModel):
    require_mfa: bool


class RefreshTokenRequest(BaseModel):
    """`refresh_token` is left out by the browser app, whose cookie holds it."""

    refresh_token: Optional[str] = None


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
    # None when the agent names none, as for a pod that no node can run.
    container_name: Optional[str] = None
    image: Optional[str] = None
    deployment_revision: Optional[str] = None
    configmap_refs: Optional[list[str]] = None
    pod_template_hash: Optional[str] = None
    message: Optional[str] = None
    last_reason: Optional[str] = None
    node_name: Optional[str] = None
    log_tail: Optional[str] = None
    recent_events: Optional[list[str]] = None
    # The container crashed and runs again, but not for long enough yet to call the error over (agent 1.17.0+).
    running_again: Optional[bool] = None
    # Controller that owns the pod (Deployment, StatefulSet, DaemonSet, Job; "" for none). None from older agents.
    owner_kind: Optional[str] = None
    owner_name: Optional[str] = None
    # Not every issue is a pod (agent 1.19.0+): for the statuses in app.services.incidents.NOT_PODS, `pod_name` is the job, the
    # CronJob, the storage claim, the Service (1.26.0+), or the Ingress or route (1.27.0+), and one of these says more about it.
    job: Optional[dict] = None
    volume: Optional[dict] = None
    service: Optional[dict] = None
    route: Optional[dict] = None
    certificate: Optional[dict] = None
    # The Services that lead to no ready pod because of this pod (agent 1.26.0+).
    services: Optional[list[str]] = None
    # The web addresses that lead to those Services, or to this one (agent 1.27.0+).
    addresses: Optional[list[str]] = None
    # What is wrong with an Ingress or route that has the same name: an incident is known by its namespace and name.
    also: Optional[str] = None
    # For a waiting pod that asks for more CPU or memory than any node has (agent 1.21.0+): how much, how much the largest
    # node gives, and what its container used and needs.
    requests: Optional[dict] = None
    # The memory limit of the container that a memory fix would raise (0: it has none), and the most memory a node can give a
    # pod, both in MiB (agent 1.24.0+).
    memory_limit_mb: Optional[float] = None
    largest_node_memory_mb: Optional[float] = None
    ai_provider: Optional[str] = None
    # What the AI looked up before this diagnosis (app.services.ai_investigation); None when it didn't.
    ai_checks: Optional[list[str]] = None
    root_cause: Optional[str] = None
    action_type: Optional[str] = None
    suggested_action: Optional[str] = None
    kubectl_fix_cmd: Optional[str] = None
    blast_radius: Optional[list[str]] = None
    confidence_score: Optional[float] = None
    auto_heal_throttled: Optional[bool] = False
    # When a restart of this workload last failed to help, if that was within the hour: it isn't suggested again.
    restart_failed_at: Optional[str] = None
    # Expected effect of restarting this workload on its users, from the agent's deployment report.
    restart_impact: Optional[dict] = None
    # What self-heal does for this issue (see app.services.fix_planner): the problem, the fix, and whether it's automatic.
    fix_plan: Optional[dict] = None
    # The organization's runbook proposed for this error in place of the built-in fix (app.services.runbooks).
    runbook_proposal: Optional[dict] = None


class WorkloadSummary(BaseModel):
    namespace: str = "default"
    pod_name: str
    # As in PodIssue; reported for these pods from agent 1.14.0.
    owner_kind: Optional[str] = None
    owner_name: Optional[str] = None
    image: Optional[str] = None
    deployment_revision: Optional[str] = None
    configmap_refs: Optional[list[str]] = None
    pod_template_hash: Optional[str] = None
    ready: str = "1/1"
    status: str = "Running"
    # Memory used as a share of the pod's memory request (or limit); None when usage isn't measured (no metrics-server)
    # or the pod requests no memory.
    memory_pct: Optional[int] = None
    restart_count: int = 0
    age: str = "1d"
    isWarning: Optional[bool] = False
    warningMsg: Optional[str] = None


class NamespaceUsage(BaseModel):
    namespace: str
    pod_count: int = 0
    # What the pods request: a pod without a request adds nothing (it is counted in pods_without_requests).
    cpu_request_cores: float = 0.0
    memory_request_mb: float = 0.0
    # Measured by metrics-server; None when nothing measured them (no metrics-server): never estimated.
    cpu_usage_cores: Optional[float] = None
    memory_usage_mb: Optional[float] = None
    pods_without_requests: int = 0


class TopIssue(BaseModel):
    """The one failing pod a cluster's card shows, without its log and events (services/cluster_overview.py)."""

    pod_name: str
    namespace: str
    status: str
    restart_count: int = 0
    last_reason: Optional[str] = None
    fix_plan: Optional[dict] = None
    restart_impact: Optional[dict] = None
    runbook_proposal: Optional[dict] = None


class WorstIssue(BaseModel):
    """A critical failure of a cluster whose `top_issue` is a milder one with an automatic fix."""

    pod_name: str
    namespace: str
    status: str


class ClusterSummary(BaseModel):
    """A cluster in GET /clusters and in the live events: no pods, nodes or namespaces, which load with the cluster."""

    cluster_id: str
    name: str
    provider: str  # "AKS", "EKS", "GKE", "Kind", "Generic K8s"
    overall_status: str  # "Healthy", "Warning", "Critical"
    total_nodes: int
    ready_nodes: int
    total_pods: int
    problematic_pods_count: int
    # How many of them keep crashing or ran out of memory (services/cluster_overview.py).
    critical_pods_count: int = 0
    top_issue: Optional[TopIssue] = None
    worst_issue: Optional[WorstIssue] = None
    last_checked_at: str
    # The usual time between its agent's reports, measured; None until enough arrived (services/report_rhythm.py).
    report_every_seconds: Optional[int] = None
    agent_version: Optional[str] = None
    token_prefix: Optional[str] = None
    is_mock: Optional[bool] = False
    connection_mode: Optional[str] = None

    @computed_field
    @property
    def agent_update(self) -> Optional[dict]:
        """Whether the cluster's agent is recent enough (services/agent_versions.py); None without an agent.

        Without the sentences on what updating adds (`missing`): they would repeat for every cluster of the list."""
        info = self._agent_update()
        return info and {**info, "missing": []}

    def _agent_update(self) -> Optional[dict]:
        from app.services.agent_versions import agent_update_info

        return agent_update_info(self.agent_version, self.connection_mode, self.is_mock)


class ClusterOverview(ClusterSummary):
    """One cluster with everything its last report holds: GET /clusters/{id}."""

    nodes: list[NodeStatus] = []
    issues: list[PodIssue] = []
    namespaces: list[NamespaceUsage] = []
    workloads: list[WorkloadSummary] = []
    deployments: list[dict] = []
    configmaps: list[dict] = []
    security_findings: list[dict] = []
    pvcs: list[dict] = []
    # What the agent looks for but can't see in this cluster, each with the reason (agent 1.19.0+).
    not_checked: list[str] = []
    # Only in the answer to the request that registered the cluster.
    agent_token: Optional[str] = None

    @computed_field
    @property
    def agent_update(self) -> Optional[dict]:
        """As in the list, with what updating the agent would add (`missing`)."""
        return self._agent_update()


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

