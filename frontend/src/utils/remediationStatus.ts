/** How a remediation action's status (remediation_actions.status on the backend) is shown, and whether it can still change. */
export interface RemediationStatusView {
  label: string;
  tone: 'ok' | 'warn' | 'bad' | 'pending';
  final: boolean;
}

const VIEWS: Record<string, RemediationStatusView> = {
  COMPLETED: { label: '✅ Fixed and verified', tone: 'ok', final: true },
  UNVERIFIED: { label: '⚠️ Ran, but not confirmed', tone: 'warn', final: true },
  SIMULATED: { label: '🧪 Simulated (demo cluster)', tone: 'ok', final: true },
  REGRESSED: { label: '↩️ Fixed, but the error came back', tone: 'bad', final: true },
  FAILED: { label: '❌ Fix failed', tone: 'bad', final: true },
  REJECTED: { label: '❌ Rejected', tone: 'bad', final: true },
  PENDING_APPROVAL: { label: '🛡️ Waiting for approval', tone: 'warn', final: false },
  DISPATCHED: { label: '⏳ Agent is running the fix', tone: 'pending', final: false },
  PENDING: { label: '⏳ Waiting for the agent', tone: 'pending', final: false },
};

export function describeRemediationStatus(status?: string | null): RemediationStatusView {
  return VIEWS[status || ''] || { label: status || 'Unknown', tone: 'pending', final: false };
}

/** Statuses that can still change on their own (approval waits for a person, so it is not polled). */
export function isRemediationInFlight(status?: string | null): boolean {
  return status === 'PENDING' || status === 'DISPATCHED';
}
