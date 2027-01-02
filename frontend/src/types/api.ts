/**
 * TypeScript API contracts mirroring backend/app/models/schemas.py and operational endpoints.
 */

import type { ApprovalPreview, DryRun, RollbackPlan } from '../components/ApprovalReview';

export type ClusterStatus = 'Healthy' | 'Warning' | 'Critical' | 'Offline' | 'Unreachable';
export type ConnectionMode = 'mock' | 'agent-push' | 'direct';
export type UserRole = 'viewer' | 'operator' | 'admin';
export type PolicyMode = 'auto' | 'approve' | 'off';
export type TabId =
  | 'overview'
  | 'showcase'
  | 'clusters'
  | 'gitops'
  | 'costs'
  | 'reports'
  | 'incidents'
  | 'approvals'
  | 'rules'
  | 'runbooks'
  | 'pods'
  | 'nodes'
  | 'namespaces'
  | 'resources'
  | 'alerts'
  | 'faq'
  | 'audit'
  | 'organization'
  | 'sign-in'
  | 'ai'
  | 'plan'
  | 'data'
  | 'server'
  | 'settings';

export interface UserResponse {
  id: string;
  email: string;
  full_name?: string | null;
  org_id: string;
  role: UserRole;
  created_at?: string | null;
  /** An admin chose which clusters they see. */
  limited_to_clusters?: boolean;
  /** The only clusters an operator may change, when they see others too. */
  operator_clusters?: string[] | null;
  /** Runs this server, so may invite new customers. */
  can_invite_organizations?: boolean;
}

export interface TokenResponse {
  access_token: string;
  /** Null for this app: the server keeps it in a cookie (api/client.ts). */
  refresh_token?: string | null;
  token_type: string;
  user: UserResponse;
}

/**
 * The answer to signing in or up: a session, or what is needed before there is one. `mfa_token` is for that step only.
 */
export type SignInAnswer = Partial<TokenResponse> & {
  email_confirmation_required?: boolean;
  mfa_required?: boolean;
  mfa_enrollment_required?: boolean;
  mfa_token?: string;
};

/** `GET /api/v1/auth/oidc/providers` and `/saml/providers`: whether an organization has single sign-on. */
export interface SsoProviderInfo {
  org_id: string;
  enabled: boolean;
  provider_name: string | null;
}

/** One entry of GET /api/v1/audit-logs/exports. The URL, token and signing secret are never returned. */
export interface AuditExport {
  id: string;
  name: string;
  kind: 'splunk' | 'webhook';
  url_hint: string;
  splunk_index: string | null;
  enabled: boolean;
  created_by: string | null;
  created_at: string | null;
  pending: number;
  last_success_at: string | null;
  last_error: string | null;
  next_attempt_at: string | null;
}

/** GET /api/v1/auth/mfa/status */
export interface MfaStatus {
  enabled: boolean;
  pending_setup: boolean;
  recovery_codes_remaining: number;
  org_requires_mfa: boolean;
  sso_account: boolean;
}

/** POST /api/v1/auth/mfa/setup */
export interface MfaSetupResponse {
  secret: string;
  otpauth_uri: string;
  issuer: string;
}

/** POST /api/v1/auth/mfa/enable (`session` only when enrolling during sign-in) */
export interface MfaEnableResponse {
  enabled: true;
  recovery_codes: string[];
  session?: TokenResponse;
}

/** FastAPI error `detail`: a message, or a list of Pydantic validation errors. */
export type ApiErrorDetail = string | Array<{ msg?: string }> | null | undefined;

export interface NodeStatus {
  name: string;
  status: 'Ready' | 'NotReady' | 'Unknown';
  role: 'control-plane' | 'worker';
  kubelet_version: string;
  cpu_capacity: string;
  memory_capacity: string;
  container_runtime: string;
  created_at?: string | null;
}

export interface PodIssue {
  pod_name: string;
  namespace: string;
  status: string;
  restart_count: number;
  container_name?: string | null;
  image?: string | null;
  deployment_revision?: string | null;
  configmap_refs?: string[] | null;
  pod_template_hash?: string | null;
  message?: string | null;
  last_reason?: string | null;
  /** The controller that owns the pod (Deployment, StatefulSet, …; '' for none). Older agents don't report it. */
  owner_kind?: string | null;
  owner_name?: string | null;
  /** About the status JobFailed or CronJobFailed (agent 1.19.0+): `pod_name` is then the job's name. */
  job?: { name?: string; still_trying?: boolean; helm_hook?: boolean } | null;
  /** About the status VolumeAlmostFull: `pod_name` is then the storage claim's name. */
  volume?: { percent?: number; size?: string | null; storage_class?: string | null; expandable?: boolean | null; shared?: boolean } | null;
  /** About the status ServiceWithoutPods (agent 1.26.0+): `pod_name` is then the Service's name. */
  service?: { reason?: string; app?: string; ports?: number[] } | null;
  /** About the statuses that end in WithoutService (agent 1.27.0+): `pod_name` is then the Ingress's or route's name. */
  route?: { reason?: string } | null;
  /** About a certificate that expires (agent 1.28.0+): `pod_name` is then the name of the Certificate, Ingress or Gateway. */
  certificate?: { reason?: string } | null;
  node_name?: string | null;
  log_tail?: string | null;
  recent_events?: string[] | null;
  /** The container crashed and runs again, but not for 5 minutes yet (agent 1.17.0+). */
  running_again?: boolean | null;
  ai_provider?: string | null;
  /** What the AI looked up before this diagnosis; null when it didn't (v4 item 21). */
  ai_checks?: string[] | null;
  root_cause?: string | null;
  action_type?: string | null;
  suggested_action?: string | null;
  kubectl_fix_cmd?: string | null;
  blast_radius?: string[] | null;
  confidence_score?: number | null;
  auto_heal_throttled?: boolean;
  restart_impact?: RestartImpact | null;
  fix_plan?: FixPlan | null;
  /** The organization's runbook proposed for this error in place of the built-in fix (v4 item 20). */
  runbook_proposal?: RunbookProposal | null;
}

/** A runbook linked to an issue's error type and what the cluster's policy did with it. */
export interface RunbookProposal {
  id: string;
  name: string;
  version: number;
  status: string | null;
  action_id: string | null;
  reason: string | null;
  /** 'earlier_fixes': somebody rejected it, or it didn't help. */
  blocked_by?: string | null;
}

/** What self-heal does for an issue (backend/app/services/fix_planner.py). */
export interface FixPlan {
  kind: string;
  /** What is wrong, in plain words. */
  problem: string;
  /** Action the agent runs, or null when no automatic fix would help. */
  action: string | null;
  automatic: boolean;
  /** What the fix does, or what a person should do when `automatic` is false. */
  fix: string;
  command: string;
  needs_approval: boolean;
  may_not_help: boolean;
  /** The revision a rollback goes back to, chosen by the server (agent 1.16.0+). */
  rollback_to?: string | null;
  /** The size a volume is made bigger to ("15Gi"), or what a container asks for from now on ("web:cpu=100m"). */
  target_size?: string | null;
  /** No fix yet, but there may be one in a few minutes: the agent is still measuring what the app uses. */
  measuring?: boolean;
  /** This fix ran and the problem is still there: it helps only after somebody removed the cause. */
  already_tried?: boolean;
}

/** Expected effect of restarting a workload on its users (backend/app/services/restart_impact.py). */
export interface RestartImpact {
  level: 'no_interruption_expected' | 'interruption_possible' | 'interruption_expected' | 'already_down' | 'unknown';
  deployment: string | null;
  namespace: string;
  replicas: number | null;
  ready_replicas: number | null;
  strategy: string | null;
  summary: string;
}

export interface NamespaceUsage {
  namespace: string;
  pod_count: number;
  cpu_request_cores: number;
  memory_request_mb: number;
  // Measured by metrics-server; null when not measured (never estimated).
  cpu_usage_cores?: number | null;
  memory_usage_mb?: number | null;
  pods_without_requests?: number;
}

export interface WorkloadSummary {
  namespace: string;
  pod_name: string;
  image?: string | null;
  deployment_revision?: string | null;
  configmap_refs?: string[] | null;
  pod_template_hash?: string | null;
  ready: string;
  status: string;
  memory_pct: number | null;
  restart_count: number;
  age: string;
  isWarning?: boolean;
  warningMsg?: string | null;
}

/** The one failing pod a cluster's card shows: the first with an automatic fix, or the first. */
export type TopIssue = Pick<PodIssue,
  'pod_name' | 'namespace' | 'status' | 'restart_count' | 'last_reason' | 'fix_plan' | 'restart_impact' | 'runbook_proposal'>;

/** A cluster in `GET /api/v1/clusters` and in the live events. Its pods, nodes and namespaces load when it is opened. */
export interface ClusterSummary {
  cluster_id: string;
  id?: string;
  name: string;
  provider: string;
  overall_status: ClusterStatus;
  total_nodes: number;
  ready_nodes: number;
  total_pods: number;
  problematic_pods_count: number;
  /** How many of them keep crashing or ran out of memory: one makes the cluster critical. */
  critical_pods_count?: number;
  top_issue?: TopIssue | null;
  /** A critical failure, when `top_issue` is a milder one with an automatic fix. */
  worst_issue?: Pick<PodIssue, 'pod_name' | 'namespace' | 'status'> | null;
  last_checked_at: string;
  /** The usual time between its agent's reports, measured by the server; null until enough of them arrived. */
  report_every_seconds?: number | null;
  agent_version?: string | null;
  /** Whether the cluster's agent is recent enough; null for clusters without an agent. */
  agent_update?: AgentUpdate | null;
  token_prefix?: string | null;
  is_mock?: boolean;
  connection_mode?: ConnectionMode | null;
}

/** `GET /api/v1/clusters/{id}`: one cluster with everything its last report holds. */
export interface ClusterOverview extends ClusterSummary {
  nodes: NodeStatus[];
  issues: PodIssue[];
  namespaces: NamespaceUsage[];
  workloads: WorkloadSummary[];
  deployments?: Record<string, unknown>[];
  configmaps?: Record<string, unknown>[];
  security_findings?: Record<string, unknown>[];
  pvcs?: Record<string, unknown>[];
  /** What the agent looks for but can't see in this cluster, each with the reason. */
  not_checked?: string[];
  /** Only in the answer to the request that registered the cluster. */
  agent_token?: string | null;
}

/** An open cluster: the list's summary at once, the rest when it has loaded. */
export type OpenedCluster = ClusterSummary & Partial<ClusterOverview>;

/** `GET /api/v1/clusters/{id}/token`. The token itself is only in the answer that made it. */
export interface ClusterTokenInfo {
  cluster_id: string;
  token_prefix: string;
  agent_token?: string | null;
  created_at: string;
  last_used_at?: string | null;
}

/** One entry of `GET /api/v1/clusters/{id}/events`. Today's problems are there too, without an id. */
export interface ClusterEvent {
  id?: string;
  timestamp: string;
  type: string;
  reason: string;
  object: string;
  namespace?: string | null;
  message: string;
}

/** `POST /api/v1/clusters/{id}/self-heal`: what became of a fix somebody asked for. */
export interface HealingResult {
  status: string;
  action_id?: string | null;
  message?: string | null;
  policy_reason?: string | null;
  verification_state?: string | null;
  error_code?: string | null;
  error_category?: string | null;
  error_message?: string | null;
  raw_stderr?: string | null;
  suggested_fix?: string | null;
  /** What it means for the app's users. */
  blast_radius?: string | null;
}

/** `POST /api/v1/clusters/{id}/ai-scan` */
export interface AiScanResult {
  status: string;
  message?: string | null;
  ai_provider?: string | null;
  scan_results?: {
    pod_name: string;
    namespace: string;
    status: string;
    root_cause?: string | null;
    action_type?: string | null;
    kubectl_command?: string | null;
    queued_action_id?: string | null;
  }[];
}

/** `GET /api/v1/clusters/{id}/observability-context`: what Prometheus and Loki know about a pod. */
export interface PodObservabilityContext {
  enabled: boolean;
  prometheus: {
    ok: boolean;
    window_minutes?: number;
    cpu_cores_rate?: number | null;
    memory_working_set_mb?: number | null;
    restarts_delta?: number | null;
    error?: string;
  } | null;
  loki: { ok: boolean; line_count?: number; lines?: string[]; error?: string } | null;
}

/** One page of a `GET /api/v1/fleet/...` list; `total` counts every page. */
export interface FleetPage<T> {
  total: number;
  items: T[];
  /** How many match the search in each state, whichever state is asked for. Not for namespaces. */
  counts?: Record<string, number>;
}

/** Which cluster an entry of a fleet list belongs to. */
export interface InCluster {
  cluster_id: string;
  cluster_name: string;
}

export type FleetFailingPod = InCluster & Pick<PodIssue, 'namespace' | 'pod_name' | 'status' | 'last_reason' | 'restart_count' | 'node_name'> & {
  /** "offline": its cluster stopped reporting, so this is from its last report. */
  state?: 'critical' | 'warning' | 'offline';
};
export type FleetNode = InCluster & NodeStatus & {
  state?: 'not_ready' | 'ready' | 'offline';
  /** Null when the node's size wasn't reported. */
  cpu_cores?: number | null;
  memory_mb?: number | null;
};
export type FleetNamespace = InCluster & NamespaceUsage;

/** `GET /api/v1/clusters/{id}/changes`: one difference between two reports of a cluster. */
export interface WorkloadChange {
  id: string;
  /** The workload; a ConfigMap no workload uses stands for itself. */
  pod_name: string;
  namespace: string;
  change_type: string;
  previous_value: string;
  new_value: string;
  /** The change as one line. */
  diff: string;
  ts: string;
}

/** `GET /api/v1/org/plan`. A null limit is no limit; a null plan has none. */
export interface OrgPlan {
  plan: string | null;
  name: string | null;
  limits: { clusters: number | null; nodes: number | null; users: number | null };
  /** Admins get every figure; somebody limited to chosen clusters gets null for the first two, and isn't shown this page. */
  usage: { clusters: number; nodes: number; users: number; open_invites: number };
}

/** A certificate the identity provider signs SAML answers with, as `GET /api/v1/org/sso/saml` describes it. */
export interface SamlCertificate {
  subject: string;
  sha256_fingerprint: string;
  not_valid_after: string;
  expired: boolean;
}

/** `GET /api/v1/org/sso/saml`: the settings, and this service's addresses to give the identity provider. */
export interface OrgSamlConfig {
  org_id: string;
  enabled: boolean;
  provider_name: string;
  idp_entity_id: string;
  idp_sso_url: string;
  idp_certificates: string;
  certificates: SamlCertificate[];
  allowed_domains: string[];
  default_role: 'viewer' | 'operator' | 'admin';
  auto_provision: boolean;
  /** Null when the server has no public address set (`sp_problem` says why). */
  entity_id: string | null;
  acs_url: string | null;
  sp_problem: string | null;
}

export interface ScimToken {
  id: string;
  /** The token's last 4 characters. */
  hint: string;
  created_by: string | null;
  /** False once its creator was suspended, removed or demoted. */
  creator_is_admin: boolean;
  created_at: string;
  last_used_at: string | null;
}

/** `POST /api/v1/org/scim/tokens`: the only answer that carries the token itself. */
export interface NewScimToken extends ScimToken {
  token: string;
}

/** `GET /api/v1/org/deletion`: what deleting the organization removes and what confirms it. */
export interface OrgDeletionTerms {
  name: string;
  /** Why it can't be deleted (the server's own organization, or the only one of an invite-only server), or null. */
  problem: string | null;
  clusters: number;
  users: number;
  needs_password: boolean;
  needs_code: boolean;
  /** Single sign-on accounts have no password here: they confirm with a new sign-in. */
  needs_new_sign_in: boolean;
  sign_in_minutes: number;
}

/** `GET /api/v1/org/scim` */
export interface OrgScimSettings {
  /** Null when the server has no public address set (`problem` says why). */
  base_url: string | null;
  problem: string | null;
  sso_enabled: boolean;
  /** Single sign-on also creates an account at someone's first sign-in. */
  jit_enabled: boolean;
  default_role: 'viewer' | 'operator' | 'admin';
  max_tokens: number;
  tokens: ScimToken[];
}

/** A group the organization's identity provider sent through SCIM. */
export interface IdpGroup {
  id: string;
  name: string;
  members: number;
  /** What an admin here lets its members do; null: the group decides nothing. */
  role: 'viewer' | 'operator' | 'admin' | null;
  /** The clusters that role is for. */
  all_clusters?: boolean;
  cluster_ids?: string[];
  updated_at: string;
}

/** A team an admin made here: `GET /api/v1/org/teams`. */
/** A key for the organization's own scripts: GET /api/v1/org/api-keys. */
export interface ApiKey {
  id: string;
  name: string;
  /** Its last 4 characters. */
  hint: string;
  all_clusters: boolean;
  cluster_ids: string[];
  created_by?: string | null;
  creator_is_admin: boolean;
  created_at: string;
  expires_at: string;
  last_used_at?: string | null;
}

export interface Team {
  id: string;
  name: string;
  role: 'viewer' | 'operator' | 'admin';
  all_clusters: boolean;
  cluster_ids: string[];
  member_ids: string[];
  updated_at: string;
}

/** `GET /api/v1/org/groups` */
export interface OrgGroups {
  /** What somebody has whom no group gives a role any more, unless theirs is lower. */
  default_role: 'viewer' | 'operator' | 'admin';
  groups: IdpGroup[];
}

export interface ClusterAccessView {
  all_clusters: boolean;
  cluster_ids: string[];
  operator_cluster_ids: string[] | null;
}

/** The answer to changing a team or what a group gives: whose access it changed, or would change with `preview`. */
export interface AccessChange {
  id: string | null;
  role: 'viewer' | 'operator' | 'admin' | null;
  changed: number;
  /** How many keep what they have, which is changed by hand from now on. */
  released: number;
  /** The first few of them, whoever asked in front. */
  changes: {
    user_id: string;
    email: string;
    from: 'viewer' | 'operator' | 'admin';
    to: 'viewer' | 'operator' | 'admin';
    clusters_from?: ClusterAccessView;
    clusters_to?: ClusterAccessView;
  }[];
}

export interface AgentUpdate {
  state: 'current' | 'outdated' | 'unknown';
  severity: 'critical' | 'warning' | null;
  current: string | null;
  latest: string;
  /** What updating would add; always empty in the cluster list, filled for one cluster. */
  missing: string[];
}

export interface RemediationPolicy {
  cluster_id: string;
  org_id: string;
  mode: PolicyMode;
  allowed_actions: string[];
  allowed_namespaces: string[];
  max_actions_per_hour: number;
  updated_at?: string | null;
}

export interface RemediationAction {
  action_id: string;
  cluster_id: string;
  cluster_name?: string;
  action_type: string;
  pod_name: string;
  namespace: string;
  status:
    | 'PENDING_APPROVAL'
    | 'PENDING'
    | 'DISPATCHED'
    | 'COMPLETED'
    | 'UNVERIFIED'
    | 'REGRESSED'
    | 'SIMULATED'
    | 'FAILED'
    | 'REJECTED'
    | 'EXPIRED'
    | 'PULL_REQUEST';
  proposed_command?: string | null;
  reason?: string | null;
  target_memory_limit?: string | null;
  approved_by?: string | null;
  approved_at?: string | null;
  rolled_back?: boolean;
  verification_details?: string | null;
  queued_at: string;
  dispatched_at?: string | null;
  completed_at?: string | null;
}

export interface TelemetryTrendPoint {
  timestamp: string;
  ts?: string;
  // null for a snapshot whose usage wasn't measured.
  cpu_usage_pct: number | null;
  memory_usage_pct: number | null;
  active_pods: number;
  issues_count?: number;
  nodes?: number;
}

/** An incident as the list returns it. */
export interface Incident {
  id: string;
  cluster_id: string;
  cluster_name: string;
  issue_type: string;
  namespace: string | null;
  pod_name: string | null;
  severity: string;
  message: string | null;
  status: string; // ACTIVE | RESOLVED
  assigned_to: string; // "unassigned" when nobody has it
  created_at: string;
  resolved_at: string | null;
}

/** An incident in the list, which also asks what is done about it. */
export interface ListedIncident extends Incident {
  /** The newest fix of its pod. */
  latest_fix: { action_type: string; runbook_name: string | null; status: string } | null;
  /** What ZELQORA would do now; null for a resolved incident, while a fix is on its way, or when the last report doesn't say. */
  planned_fix: {
    /** Null when a person has to do it, or while ZELQORA is still measuring. */
    action_type: string | null;
    measuring: boolean;
    /** Nothing arrives from the cluster now: it comes from its last report. */
    out_of_date: boolean;
  } | null;
}

export interface IncidentEvent {
  id: string;
  event_type: string;
  details: string | null;
  ts: string;
}

/** A fix, as the Approvals page and its incident show it. Only one that waits for approval has a preview. */
export interface Fix {
  action_id: string;
  cluster_id: string;
  cluster_name: string;
  action_type: string;
  pod_name: string;
  namespace: string | null;
  status: string;
  /** What it runs in the cluster; null once the cluster got the fix from Git instead. */
  proposed_command: string | null;
  reason: string | null;
  /** A lower request proposed on the Costs page: nothing is broken. */
  for_costs?: boolean;
  approved_by: string | null;
  approved_at: string | null;
  rolled_back: boolean;
  verification_details: string | null;
  queued_at: string | null;
  /** When it can't run any more if nobody decides; only while it waits for approval. */
  expires_at?: string | null;
  completed_at: string | null;
  preview: ApprovalPreview | null;
  dry_run: DryRun | null;
  rollback_plan: RollbackPlan | null;
  /** The open incident a waiting fix would solve; only in the approvals list. */
  incident_id?: string | null;
  /** The pull request with this fix in the connected repository. */
  pull_request?: PullRequestLink | null;
  can_open_pull_request?: boolean;
}

export interface PullRequestLink {
  url: string;
  /** False when only its branch is in the repository, and `url` is where somebody opens it. */
  opened: boolean;
  /** While the fix waits for Git: since when the cluster runs something else than before. */
  arrived_at?: string | null;
}

export interface PullRequestDiffLine {
  kind: 'same' | 'added' | 'removed' | 'place';
  text: string;
}

/** A connected repository that has the app of a fix. */
interface PullRequestTarget {
  repository_id: string;
  repository: string;
  /** Empty: the top folder. */
  folder: string;
  base: string;
}

/** What a pull request with a fix would change and say in one repository; nothing is written yet. */
export interface PullRequestChange extends PullRequestTarget {
  branch: string;
  title: string;
  body: string;
  files: { path: string; created: boolean; lines: PullRequestDiffLine[] }[];
  /** This Git host has a page where a person opens it. */
  opened_by_hand: boolean;
  /** The fix's cluster, when the organization has several and the repository may describe another one. */
  check_cluster: string | null;
  /** Sent back to open exactly what was shown. */
  digest: string;
}

export interface PullRequestPreview extends PullRequestChange {
  action_id: string;
  /** The cluster's other repositories that have the app too: with their change, or why there can't be one. */
  elsewhere: (PullRequestChange | (PullRequestTarget & { problem: string }))[];
  /** The ones of which it isn't known. */
  not_read: { repository: string; problem: string }[];
}

/** An open incident's pod in its cluster's last report. */
export interface PodReport {
  /** Null for a cluster that never reported, such as a demo cluster. */
  reported_at: string | null;
  is_demo: boolean;
  /** Nothing arrives from the cluster now: the pod may have changed since. */
  out_of_date: boolean;
  /** Null when the report lists no failing pod of that name. */
  issue: PodIssue | null;
}

export interface IncidentDetail extends Incident {
  timeline: IncidentEvent[];
  /** What changed in the workload before the incident opened, oldest first. */
  changes_before: IncidentEvent[];
  /** Newest first. */
  fixes: Fix[];
  /** Null once the incident is resolved. */
  pod_report: PodReport | null;
  postmortem_markdown: string;
}

/** Counts for the filters in use, and everything the incidents can be filtered by. */
export interface IncidentSummary {
  open: number;
  resolved: number;
  namespaces: string[];
  clusters: Array<{ id: string; name: string }>;
  owners: string[];
}

/** One problem in the security report. */
export interface SecurityFinding {
  id: string;
  severity: string; // CRITICAL | HIGH | MEDIUM | LOW
  category: string;
  /** Where the check comes from; runtime problems have none. */
  standard?: string | null;
  cluster_name?: string;
  namespace?: string | null;
  resource: string;
  title: string;
  description: string;
  /** Commands in it are between backticks. */
  remediation: string;
  references?: string[];
}

/** What the report could read from Trivy Operator in one cluster. A part's state is "ok" or why it is missing. */
export type TrivyOperatorStatus =
  | { cluster_name: string; reported: false }
  | {
    cluster_name: string;
    reported: true;
    vulnerabilities: string;
    config_audit: string;
    compliance: string;
    images_scanned: number;
    failed_checks_total: number;
    failed_checks_shown: number;
  };

export interface ComplianceReport {
  cluster_name: string;
  framework: string;
  framework_id: string;
  pass_count: number;
  fail_count: number;
  failed_controls: { id: string; name: string; severity: string; total_fail: number }[];
}

/** `GET /api/v1/security-audit` */
export interface SecurityAudit {
  security_score: number;
  security_grade: string;
  critical_vulnerabilities: number;
  high_risks: number;
  medium_risks: number;
  critical_severity_count: number;
  high_severity_count: number;
  medium_severity_count: number;
  low_severity_count: number;
  findings: SecurityFinding[];
  /** The checks that cost the most of the score. */
  score_breakdown: { check_id: string; standard: string; title: string; severity: string; affected: number; penalty: number }[];
  compliance: ComplianceReport[];
  trivy_operator: TrivyOperatorStatus[];
}
