import { apiFetch } from '../api/client';
import { formatApiError } from '../components/MfaEnrollment';

/** The server's answer to a request to run a fix (POST /clusters/{id}/self-heal). */
export interface SentFix {
  status?: string;
  action_id?: string | null;
  verification_state?: string;
  message?: string;
  policy_reason?: string;
  error_message?: string;
}

/** Answers that mean nothing was sent to the cluster. */
const REFUSED = new Set(['BLOCKED_BY_POLICY', 'THROTTLED', 'ERROR', 'FAILED', 'MANUAL_REQUIRED']);

/** Asks for a fix of a pod's workload. The cluster's policy may hold it for approval. Throws an Error to show. */
export async function sendFix(clusterId: string, workload: string, namespace: string, action: string): Promise<SentFix> {
  const params = new URLSearchParams({ pod_name: workload, namespace, action });
  let res: Response;
  try {
    res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/self-heal?${params}`, { method: 'POST' });
  } catch {
    throw new Error("Nothing was sent: the server can't be reached.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok || REFUSED.has(data?.status)) {
    throw new Error(formatApiError(data?.detail) || data?.policy_reason || data?.error_message || data?.message || `The fix was refused (the server answered ${res.status}).`);
  }
  return data as SentFix;
}

/** What happened to a fix that was sent. A demo cluster has no agent, so there it is only simulated. */
export function describeSentFix(result?: SentFix | null): string {
  if (result?.status === 'PENDING_APPROVAL') return 'Sent for approval. It waits on the Approvals page.';
  return result?.verification_state === 'SIMULATED' ? 'Approved. This is a demo cluster, so the fix was simulated.' : 'Approved. The fix was sent.';
}
