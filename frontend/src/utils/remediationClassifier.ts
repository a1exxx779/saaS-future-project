import type { PodIssue } from '../types/api';

export type RemediationActionType =
  | 'restart'
  | 'scale_memory'
  | 'rollback'
  | 'clear_finalizers'
  | 'coredns_reload';

export interface RemediationClassification {
  action: RemediationActionType;
  label: string;
  tag: string;
  description: string;
  badgeColor: string;
  boxShadow: string;
}

/**
 * Central deterministic classifier for Kubernetes incidents.
 * Maps error signatures, exit codes, and failure reasons to optimal,
 * non-destructive 1-click remediation actions.
 */
export function classifyRemediationAction(
  issue?: Partial<PodIssue> | null
): RemediationClassification {
  if (!issue) {
    return {
      action: 'restart',
      label: '⚡ 1-Click Self-Heal',
      tag: 'Restart',
      description: 'Trigger a rolling restart (pods replaced one at a time)',
      badgeColor: 'linear-gradient(135deg, #10B981, #059669)',
      boxShadow: '0 0 12px rgba(16, 185, 129, 0.25)',
    };
  }

  const status = (issue.status || '').toLowerCase();
  const msg = (issue.message || '').toLowerCase();
  const reason = (issue.last_reason || '').toLowerCase();
  const rawStatus = issue.status || 'Unknown';

  // 1. Memory Exhaustion / OOMKilled (Exit Code 137)
  if (status.includes('oom') || msg.includes('137') || msg.includes('memory') || reason.includes('oom')) {
    return {
      action: 'scale_memory',
      label: '⚡ 1-Click Scale Memory (+50%)',
      tag: 'Scale RAM',
      description: 'Expand container memory limit to 1024Mi with rolling surge',
      badgeColor: 'linear-gradient(135deg, #EF4444, #F59E0B)',
      boxShadow: '0 0 14px rgba(239, 68, 68, 0.4)',
    };
  }

  // 2. Broken Image / Bad Tag (ImagePullBackOff, ErrImagePull)
  if (status.includes('image') || msg.includes('image') || status.includes('errimage') || status.includes('pull')) {
    return {
      action: 'rollback',
      label: '⚡ 1-Click Rollback Image',
      tag: 'Rollback',
      description: 'Revert deployment to previous stable container image revision',
      badgeColor: 'linear-gradient(135deg, #F59E0B, #D97706)',
      boxShadow: '0 0 14px rgba(245, 158, 11, 0.4)',
    };
  }

  // 3. Stuck "Terminating" Pod / Hung Finalizers
  if (status.includes('terminating') || msg.includes('terminating') || msg.includes('finalizer')) {
    return {
      action: 'clear_finalizers',
      label: '⚡ 1-Click Clear Finalizers',
      tag: 'Purge Finalizers',
      description: 'Release hung volume lock and force-recycle stuck pod',
      badgeColor: 'linear-gradient(135deg, #8B5CF6, #6D28D9)',
      boxShadow: '0 0 14px rgba(139, 92, 246, 0.4)',
    };
  }

  // 4. Stale DNS / Upstream CoreDNS 502
  if (status.includes('dns') || msg.includes('dns') || msg.includes('coredns') || msg.includes('502')) {
    return {
      action: 'coredns_reload',
      label: '⚡ 1-Click Reload DNS',
      tag: 'DNS Reload',
      description: 'Flush and reload CoreDNS routing table',
      badgeColor: 'linear-gradient(135deg, #06B6D4, #0284C7)',
      boxShadow: '0 0 14px rgba(6, 182, 212, 0.4)',
    };
  }

  // 5. Default Runtime CrashLoopBackOff / Deadlock
  return {
    action: 'restart',
    label: '⚡ 1-Click Self-Heal',
    tag: 'Restart',
    description: `Trigger a rolling restart for ${rawStatus}`,
    badgeColor: 'linear-gradient(135deg, #EF4444, #F59E0B)',
    boxShadow: '0 0 14px rgba(239, 68, 68, 0.4)',
  };
}
