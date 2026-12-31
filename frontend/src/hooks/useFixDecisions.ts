import { useRef, useState } from 'react';
import { apiFetch } from '../api/client';
import type { PullRequestChange, PullRequestLink } from '../types/api';
import type { TriggerToast } from './useToast';

export interface FixDecisions {
  /** `inGit`: the fix waits for its pull request, which stays as it is. */
  decide: (actionId: string, decision: 'approve' | 'reject', inGit?: boolean) => Promise<void>;
  requestDryRun: (actionId: string) => Promise<void>;
  /** Opens the pull request that was shown. Without a link, `problem` says why. */
  sendToGit: (actionId: string, shown: Pick<PullRequestChange, 'digest' | 'repository_id'>) => Promise<{ link: PullRequestLink | null; problem: string }>;
  /** Loads the fixes again. */
  refresh: () => void;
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

  const decide: FixDecisions['decide'] = async (actionId, decision, inGit = false) => {
    if (decidingNow.current.has(actionId)) return;
    decidingNow.current.add(actionId);
    setDeciding((prev) => new Set(prev).add(actionId));
    try {
      const res = await apiFetch(`/api/v1/remediations/${encodeURIComponent(actionId)}/${decision}`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        if (decision === 'reject' && inGit) triggerToast?.('ZELQORA no longer waits for this pull request, and won’t propose the fix again for now. The pull request itself stays open in Git.', 'info');
        else if (decision === 'reject') triggerToast?.('Fix rejected. Nothing was changed, and ZELQORA won’t propose it again for now.', 'info');
        else if (data.next_status === 'SIMULATED') triggerToast?.('Fix approved. This is a demo cluster, so it was simulated.', 'success');
        else triggerToast?.('Fix approved. The agent runs it with its next report.', 'success');
        onChanged();
      } else {
        triggerToast?.(data.detail || `Couldn’t ${decision} the fix: the server answered ${res.status}.`, 'error');
        // 409: the fix expired instead (its error went away, the workload changed, or it waited too long).
        if (res.status === 409) onChanged();
      }
    } catch {
      triggerToast?.(`Couldn’t ${decision} the fix: the server can’t be reached.`, 'error');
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

  const sendToGit: FixDecisions['sendToGit'] = async (actionId, { digest, repository_id }) => {
    try {
      const res = await apiFetch(`/api/v1/remediations/${encodeURIComponent(actionId)}/pull-request`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ digest, repository_id }),
      });
      const data = await res.json().catch(() => null);
      if (res.ok && data?.pull_request) {
        if (data.pull_request.opened) triggerToast?.('The pull request is open. Somebody reviews and merges it in Git.', 'success');
        return { link: data.pull_request, problem: '' };
      }
      return { link: null, problem: typeof data?.detail === 'string' ? data.detail : 'The pull request couldn’t be opened. Try again.' };
    } catch {
      return { link: null, problem: 'The server can’t be reached. Reload the page to see whether the pull request was opened.' };
    }
  };

  return { decide, requestDryRun, sendToGit, refresh: onChanged, deciding, dryRunning };
}
