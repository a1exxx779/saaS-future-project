import { useRef, useState } from 'react';
import { apiFetch } from '../api/client';
import type { TriggerToast } from './useToast';

export interface FixDecisions {
  decide: (actionId: string, decision: 'approve' | 'reject') => Promise<void>;
  requestDryRun: (actionId: string) => Promise<void>;
  /** Fixes whose approve or reject is on its way: their buttons are off. */
  deciding: ReadonlySet<string>;
  dryRunning: ReadonlySet<string>;
}

const without = (set: ReadonlySet<string>, id: string) => new Set([...set].filter((x) => x !== id));

/** Approving, rejecting and checking a fix that waits for approval. `onChanged` runs when the list may have changed. */
export function useFixDecisions(onChanged: () => void, triggerToast?: TriggerToast): FixDecisions {
  const [deciding, setDeciding] = useState<ReadonlySet<string>>(() => new Set());
  const [dryRunning, setDryRunning] = useState<ReadonlySet<string>>(() => new Set());
  const decidingNow = useRef(new Set<string>()); // `deciding`, read without waiting for a render: a double click sends one

  const decide: FixDecisions['decide'] = async (actionId, decision) => {
    if (decidingNow.current.has(actionId)) return;
    decidingNow.current.add(actionId);
    setDeciding((prev) => new Set(prev).add(actionId));
    try {
      const res = await apiFetch(`/api/v1/remediations/${encodeURIComponent(actionId)}/${decision}`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        if (decision === 'reject') triggerToast?.('Fix rejected. Nothing was changed, and ZELQORA won’t propose it again for now.', 'info');
        else if (data.next_status === 'SIMULATED') triggerToast?.('Fix approved. This is a demo cluster, so it was simulated.', 'success');
        else triggerToast?.('Fix approved. The agent runs it with its next report.', 'success');
        onChanged();
      } else {
        triggerToast?.(data.detail || `Failed to ${decision} action.`, 'error');
        // 409: the fix expired instead (its error went away, the workload changed, or it waited too long).
        if (res.status === 409) onChanged();
      }
    } catch {
      triggerToast?.(`Failed to ${decision} action.`, 'error');
    } finally {
      decidingNow.current.delete(actionId);
      setDeciding((prev) => without(prev, actionId));
    }
  };

  // The agent checks the fix with a server-side dry run; its answer arrives as a live event.
  const requestDryRun: FixDecisions['requestDryRun'] = async (actionId) => {
    setDryRunning((prev) => new Set(prev).add(actionId));
    try {
      const res = await apiFetch(`/api/v1/remediations/${encodeURIComponent(actionId)}/dry-run`, { method: 'POST' });
      if (res.ok) {
        triggerToast?.('Dry run requested: the agent checks the fix with its next report.', 'info');
      } else {
        const data = await res.json().catch(() => ({}));
        triggerToast?.(data.detail || 'Could not request a dry run.', 'error');
      }
      onChanged();
    } catch {
      triggerToast?.('Could not request a dry run.', 'error');
    } finally {
      setDryRunning((prev) => without(prev, actionId));
    }
  };

  return { decide, requestDryRun, deciding, dryRunning };
}
