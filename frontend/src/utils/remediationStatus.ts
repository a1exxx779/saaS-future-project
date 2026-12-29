/** How a remediation action's status (remediation_actions.status on the backend) is shown, and whether it can still change. */
export interface RemediationStatusView {
  label: string;
  tone: 'ok' | 'warn' | 'bad' | 'pending';
  final: boolean;
}

const VIEWS: Record<string, RemediationStatusView> = {
  COMPLETED: { label: 'Fixed and verified', tone: 'ok', final: true },
  UNVERIFIED: { label: 'Ran, but not confirmed', tone: 'warn', final: true },
  SIMULATED: { label: 'Simulated (demo cluster)', tone: 'ok', final: true },
  REGRESSED: { label: 'Fixed, but the error came back', tone: 'bad', final: true },
  FAILED: { label: 'Fix failed', tone: 'bad', final: true },
  REJECTED: { label: 'Rejected', tone: 'bad', final: true },
  EXPIRED: { label: 'Expired, not run', tone: 'warn', final: true },
  PENDING_APPROVAL: { label: 'Waiting for approval', tone: 'warn', final: false },
  DISPATCHED: { label: 'Agent is running the fix', tone: 'pending', final: false },
  PENDING: { label: 'Waiting for the agent', tone: 'pending', final: false },
  PULL_REQUEST: { label: 'Waiting in Git', tone: 'pending', final: false },
};

/** Window event sent when the live stream reports a fix's new status; `detail.cluster_id` names the cluster. */
export const REMEDIATION_UPDATE_EVENT = 'zelqora:remediation-update';

/** The badge class (index.css) for each tone. */
export const REMEDIATION_TONE_BADGE: Record<RemediationStatusView['tone'], string> = {
  ok: 'badge-healthy',
  warn: 'badge-warning',
  bad: 'badge-critical',
  pending: 'badge-warning',
};

/** The server uses the same names (backend/app/services/fix_names.py). */
const ACTIONS: Record<string, string> = {
  restart: 'Restart',
  scale_memory: 'Raise the memory limit',
  rollback: 'Roll back to an earlier version',
  delete: 'Delete the pod',
  clear_finalizers: 'Clear finalizers',
  coredns_reload: 'Restart CoreDNS',
  rerun_job: 'Run a job again',
  grow_volume: 'Make a volume bigger',
  lower_requests: 'Lower a CPU or memory request',
  scale_replicas: 'Change the number of pods',
  runbook: 'Runbook',
};

/** The badge of a fix's status. Red and amber are for what went wrong: a decision to make or made isn't. */
export function fixBadge(status?: string | null): string {
  const { tone } = describeRemediationStatus(status);
  if (tone === 'pending' || status === 'PENDING_APPROVAL') return 'badge-decision';
  return status === 'REJECTED' ? 'badge-offline' : REMEDIATION_TONE_BADGE[tone];
}

/** What a fix does, in a few words. */
export const describeAction = (action: string): string => ACTIONS[action] || action.replace(/_/g, ' ');

export function describeRemediationStatus(status?: string | null): RemediationStatusView {
  return VIEWS[status || ''] || { label: status || 'Unknown', tone: 'pending', final: false };
}

/** What the agent reported about a fix, without the note of statuses the server puts before it: a badge shows the result. */
export const fixDetails = (details?: string | null): string => (details || '').replace(/^\[Before -> After: [^\]]*\]\s*/, '');

/** Statuses that can still change on their own (approval waits for a person, so it is not polled). */
export function isRemediationInFlight(status?: string | null): boolean {
  return status === 'PENDING' || status === 'DISPATCHED';
}
