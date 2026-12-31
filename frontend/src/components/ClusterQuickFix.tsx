import { useId, useState } from 'react';
import { Check, RefreshCw, Zap } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import type { TopIssue } from '../types/api';
import { soundFx } from '../utils/audioFx';
import { classifyRemediationAction, confirmPlannedFix } from '../utils/remediationClassifier';

const NOT_SENT = ['BLOCKED_BY_POLICY', 'THROTTLED', 'FAILED', 'ERROR', 'SKIPPED'];

interface FixAnswer {
  status?: string;
  verification_state?: string;
  detail?: unknown;
  policy_reason?: string;
  message?: string;
  suggested_fix?: string;
}

export interface ClusterQuickFixProps {
  cluster: FleetCluster;
  /** The failing pod the server picked: the first with an automatic fix, or the first. */
  issue: TopIssue;
  triggerToast?: TriggerToast;
}

/** The automatic fix planned for a cluster's failing pod: what it does, and the button that sends it. Nothing without one: the cluster says what to do. */
export default function ClusterQuickFix({ cluster, issue, triggerToast }: ClusterQuickFixProps) {
  // A fix was sent. It doesn't make the cluster healthy: the next report shows whether it worked.
  const [step, setStep] = useState<'ready' | 'sending' | 'sent' | 'waiting'>('ready');
  const says = useId();
  const fix = classifyRemediationAction(issue);
  if (!fix.action) return null;

  const send = async () => {
    soundFx.playClick();
    if (!confirmPlannedFix(fix.plan)) return;
    setStep('sending');
    let next: typeof step = 'ready';
    try {
      const query = new URLSearchParams({ pod_name: issue.pod_name, namespace: issue.namespace || 'default', action: String(fix.action) });
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(cluster.cluster_id)}/self-heal?${query}`, { method: 'POST' });
      const data = ((await res.json().catch(() => null)) || {}) as FixAnswer;
      if (!res.ok || NOT_SENT.includes(data.status || '')) {
        const reason = typeof data.detail === 'string' ? data.detail : data.policy_reason || data.message;
        triggerToast?.(reason || `The fix wasn’t sent: the server answered ${res.status}.`, 'error');
      } else if (data.status === 'MANUAL_REQUIRED') {
        triggerToast?.(`${data.message} Command: ${data.suggested_fix}`, 'warning');
      } else if (data.status === 'PENDING_APPROVAL') {
        next = 'waiting';
        triggerToast?.(`The fix for ${cluster.name} waits for approval on the Approvals page.`, 'warning');
      } else {
        soundFx.playHealSweep();
        next = 'sent';
        triggerToast?.(data.verification_state === 'SIMULATED'
          ? `Demo cluster: ${fix.tag} simulated for ${issue.pod_name}.`
          : `${fix.tag} sent to the agent for ${issue.pod_name}. Open the cluster to see the result.`, 'success');
      }
    } catch (err) {
      triggerToast?.((err instanceof Error && err.message) || `The fix for ${cluster.name} wasn’t sent: the server can’t be reached.`, 'error');
    }
    setStep(next);
  };

  const Icon = step === 'sending' ? RefreshCw : step === 'sent' ? Check : Zap;
  return (
    <>
    <div className="zq-inc-muted" id={says}>Fix for {issue.namespace || 'default'}/{issue.pod_name}: {fix.description}</div>
    <button
      type="button"
      className="btn btn-secondary zq-btn-sm zq-table-fix"
      aria-describedby={says}
      onClick={send}
      disabled={step === 'sending' || step === 'sent'}
    >
      <Icon size={12} className={step === 'sending' ? 'spin' : undefined} aria-hidden="true" />
      {{ ready: fix.label, sending: 'Sending…', sent: 'Fix sent', waiting: 'Waiting for approval' }[step]}
    </button>
    </>
  );
}
