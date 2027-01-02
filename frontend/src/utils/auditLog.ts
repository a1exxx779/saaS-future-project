import { getJson } from '../api/fleetLists';

export interface AuditEntry {
  id: string;
  actor_id?: string | null;
  actor_email?: string | null;
  action: string;
  target?: string | null;
  result: string;
  ip_address?: string | null;
  details?: string | null;
  entry_hash?: string | null;
  created_at: string;
}

/** GET /api/v1/audit-logs: one page, the newest entry first. */
export interface AuditPageAnswer {
  logs: AuditEntry[];
  total: number;
  /** Every action the log has. */
  actions: string[];
}

export const AUDIT_PAGE = 50;

export const getAuditPage = (action: string, page: number): Promise<AuditPageAnswer> => {
  const params = new URLSearchParams({ limit: String(AUDIT_PAGE), offset: String(page * AUDIT_PAGE) });
  if (action) params.set('action', action);
  return getJson(`/api/v1/audit-logs?${params}`);
};

const ACTIONS: Record<string, string> = {
  AUTH_LOGIN: 'Sign-in',
  AUTH_REGISTER: 'Sign-up',
  AUTH_OIDC_LOGIN: 'Sign-in with SSO (OIDC)',
  AUTH_SAML_LOGIN: 'Sign-in with SSO (SAML)',
  AUTH_PASSWORD_CHANGE: 'Password change',
  AUTH_PASSWORD_RESET_REQUEST: 'Request to reset a password',
  AUTH_PASSWORD_RESET: 'Password reset',
  AUTH_MFA_VERIFY: 'Two-step sign-in code',
  AUTH_MFA_ENABLE: 'Two-step sign-in turned on',
  AUTH_MFA_DISABLE: 'Two-step sign-in turned off',
  AUTH_MFA_RECOVERY_CODES_REGENERATED: 'New recovery codes',
  ORG_INVITE_CREATE: 'Invitation',
  ORG_INVITE_REVOKE: 'Invitation withdrawn',
  NEW_ORG_INVITE_CREATE: 'Customer invited',
  NEW_ORG_INVITE_REVOKE: 'Customer invitation withdrawn',
  ORG_MEMBER_UPDATE: 'Member changed',
  ORG_MEMBER_REMOVE: 'Member removed',
  ORG_MEMBER_MFA_RESET: 'Member’s two-step sign-in reset',
  ORG_SECURITY_UPDATE: 'Security settings changed',
  ORG_OIDC_CONFIG_UPDATE: 'SSO (OIDC) settings changed',
  ORG_SAML_CONFIG_UPDATE: 'SSO (SAML) settings changed',
  ORG_SCIM_TOKEN_CREATE: 'SCIM token created',
  ORG_SCIM_TOKEN_REVOKE: 'SCIM token revoked',
  SCIM_USER_CREATE: 'User added through SCIM',
  SCIM_USER_UPDATE: 'User changed through SCIM',
  SCIM_USER_DELETE: 'User removed through SCIM',
  SCIM_GROUP_CREATE: 'Group added through SCIM',
  SCIM_GROUP_UPDATE: 'Group changed through SCIM',
  SCIM_GROUP_DELETE: 'Group removed through SCIM',
  ORG_GROUP_ROLE_SET: 'Role or clusters of a group changed',
  ORG_GROUP_REMOVE: 'Group removed',
  GROUP_ROLE_CHANGE: 'Access changed by a team or group',
  API_KEY_CREATE: 'API key created',
  API_KEY_REVOKE: 'API key withdrawn',
  API_KEY_USE: 'API key used',
  TEAM_CREATE: 'Team created',
  TEAM_UPDATE: 'Team changed',
  TEAM_DELETE: 'Team deleted',
  ORG_PLAN_CHANGED: 'Plan changed',
  ORG_DELETE: 'Request to delete an organization',
  ORG_DELETED: 'Organization deleted',
  CLUSTER_REGISTER: 'Cluster added',
  CLUSTER_DELETE: 'Cluster removed',
  CLUSTER_DELETE_ALL: 'All clusters removed',
  CLUSTER_KUBECONFIG_DELETED: 'Stored kubeconfig deleted',
  TOKEN_ROTATE: 'Agent token replaced',
  POLICY_UPDATE: 'Rules for fixes changed',
  INCIDENT_ASSIGN: 'Incident assigned',
  REMEDIATION_REQUEST: 'Fix requested',
  REMEDIATION_DRY_RUN: 'Fix tried without changing anything',
  REMEDIATION_APPROVE: 'Fix approved',
  REMEDIATION_REJECT: 'Fix rejected',
  REMEDIATION_ACK: 'Result of a fix',
  SLACK_REMEDIATION_APPROVED: 'Fix approved in Slack',
  SLACK_REMEDIATION_REJECTED: 'Fix rejected in Slack',
  RUNBOOK_CREATE: 'Runbook created',
  RUNBOOK_UPDATE: 'Runbook changed',
  RUNBOOK_DELETE: 'Runbook deleted',
  RUNBOOK_RUN: 'Runbook run',
  TERMINAL_EXEC: 'Terminal command', // ZELQORA had a terminal until January 2027
  ALERT_DESTINATION_CREATED: 'Alert destination added',
  ALERT_DESTINATION_UPDATED: 'Alert destination changed',
  ALERT_DESTINATION_DELETED: 'Alert destination deleted',
  ALERT_DESTINATION_TESTED: 'Alert destination tested',
  INTEGRATION_CONFIG_CREATE: 'Token for a tool created',
  INTEGRATION_CONFIG_REVOKE: 'Token for a tool revoked',
  PAGERDUTY_WEBHOOK_INGEST: 'Alert from PagerDuty',
  OPSGENIE_WEBHOOK_INGEST: 'Alert from Opsgenie',
  AUDIT_EXPORT_CREATED: 'Audit export added',
  AUDIT_EXPORT_UPDATED: 'Audit export changed',
  AUDIT_EXPORT_DELETED: 'Audit export deleted',
  AUDIT_EXPORT_TESTED: 'Audit export tested',
  GITOPS_REPOSITORY_CONNECT: 'Git repository connected',
  GITOPS_REPOSITORY_REMOVE: 'Git repository removed',
  GITOPS_CONFIG_UPDATE: 'Git repository settings changed',
  GITOPS_CONTROLLER_CONFIG_UPDATE: 'Argo CD and Flux settings changed',
  COST_RADAR_PRICING_CONFIG_UPDATE: 'Price settings changed',
  SETTINGS_AI_CONFIG_UPDATE: 'AI settings changed',
  SETTINGS_OBSERVABILITY_CONTEXT_UPDATE: 'Prometheus and Loki settings changed',
  SYSTEM_DATA_EXPORT: 'Data exported',
  SYSTEM_DATA_IMPORT: 'Data imported',
  SYSTEM_PURGE_METRICS: 'Old metrics deleted',
};

const RESULTS: Record<string, string> = {
  SUCCESS: 'Done', COMPLETED: 'Done', FAILURE: 'Failed', FAILED: 'Failed', ERROR: 'Failed', PENDING_MFA: 'Waits for the code',
};

/** "SOME_NEW_THING" as "Some new thing", for a name the lists above don't have. */
const inWords = (code: string) => code.charAt(0) + code.slice(1).toLowerCase().replace(/_/g, ' ');

export const actionName = (action: string): string => ACTIONS[action] || inWords(action);
export const resultName = (result: string): string => RESULTS[result] || inWords(result);
export const isDone = (result: string): boolean => resultName(result) === 'Done';
