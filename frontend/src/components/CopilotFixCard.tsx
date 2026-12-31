import { useId, useState } from 'react';
import { Check, CheckCircle2, Copy, RefreshCw, X, XCircle, Zap } from 'lucide-react';
import type { FixDecision } from '../hooks/useCopilotChat';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import { soundFx } from '../utils/audioFx';
import { parseProposedCommand } from '../utils/copilotCommand';
import { messageOf } from '../utils/incidents';
import { clustersFailing } from '../utils/proposedFix';
import { describeSentFix, sendFix } from '../utils/selfHeal';
import ProposedFixNotes from './ProposedFixNotes';

/** A workload whose cluster is known, because the conversation is about it. */
export interface KnownWorkload {
  clusterId: string;
  namespace: string;
  /** The pod the fix is recorded for. */
  podName: string;
  /** Every name a command may use for it: the pod's and its deployment's. */
  names: string[];
}

export interface CopilotFixCardProps {
  code: string;
  decision?: FixDecision;
  onDecide: (decision: FixDecision) => void;
  clusters: FleetCluster[];
  known?: KnownWorkload;
  /** Viewers can read a proposal but not send it. */
  canSend: boolean;
  onSent?: () => void;
  triggerToast?: TriggerToast;
}

/** The cluster a proposed fix belongs in. Throws when that isn't certain: a guess could change the wrong cluster. */
async function clusterFor(target: string, namespace: string, clusters: FleetCluster[]): Promise<string> {
  let failing: string[];
  try {
    failing = await clustersFailing(target, namespace);
  } catch (err) {
    throw new Error(`Nothing was sent: couldn't check which cluster runs ${target}. ${messageOf(err)}`);
  }
  if (failing.length > 1) throw new Error(`${target} is failing in more than one cluster. Open the one you mean on the Clusters page and send the fix there.`);
  const only = clusters.length === 1 ? clusters[0].cluster_id || clusters[0].id : undefined;
  const clusterId = failing[0] || only;
  if (!clusterId) throw new Error(`Couldn't tell which cluster runs ${target}. Open that cluster on the Clusters page and send the fix there.`);
  return clusterId;
}

/** A command in the copilot's answer. One that ZELQORA can run as a fix can be approved here; others are only copied. */
export default function CopilotFixCard({ code, decision, onDecide, clusters, known, canSend, onSent, triggerToast }: CopilotFixCardProps) {
  const [copied, setCopied] = useState(false);
  const says = useId();
  const { namespace, target, action } = parseProposedCommand(code);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      triggerToast?.("The browser didn't allow copying. Select the command and copy it yourself.", 'error');
    }
  };

  const approve = async () => {
    soundFx.playClick();
    onDecide({ state: 'sending' });
    try {
      if (!target || !action) throw new Error("Couldn't tell from the command which workload it changes.");
      const here = known && known.namespace === namespace && known.names.includes(target) ? known : null;
      const result = await sendFix(here?.clusterId ?? await clusterFor(target, namespace, clusters), here?.podName ?? target, namespace, action);
      soundFx.playHealSweep();
      onDecide({ state: 'sent', message: describeSentFix(result) });
      onSent?.();
    } catch (err) {
      onDecide({ state: 'refused', message: messageOf(err) });
      triggerToast?.(messageOf(err), 'error');
    }
  };

  const sending = decision?.state === 'sending';
  return (
    <div className="zq-chat-command">
      <div className="zq-chat-command-head">
        <span>Command</span>
        <button type="button" className="btn btn-secondary zq-btn-sm" onClick={copy}>
          {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />} {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre><code>{code}</code></pre>

      {action && (
        <div className="zq-chat-decision">
          {decision && !sending ? (
            <p className={`zq-chat-outcome is-${decision.state}`} role="status">
              {decision.state === 'sent' ? <CheckCircle2 size={14} aria-hidden="true" /> : <XCircle size={14} aria-hidden="true" />}
              {decision.state === 'dismissed' ? 'Dismissed. Nothing was changed.' : decision.message}
            </p>
          ) : (
            <>
              <p id={says}>Proposed fix: nothing happens until you send it. If the cluster’s rules ask for an approval, it waits for one first.</p>
              <ProposedFixNotes target={target} namespace={namespace} action={action} />
              {canSend ? (
                <div className="zq-chat-buttons">
                  <button type="button" className="btn btn-primary" aria-describedby={says} onClick={approve} disabled={sending}>
                    {sending ? <RefreshCw size={13} className="spin" aria-hidden="true" /> : <Zap size={13} aria-hidden="true" />}
                    {sending ? 'Sending the fix…' : 'Send the fix'}
                  </button>
                  <button type="button" className="btn btn-secondary" onClick={() => onDecide({ state: 'dismissed' })} disabled={sending}>
                    <X size={13} aria-hidden="true" /> Dismiss
                  </button>
                </div>
              ) : <p className="zq-section-note">An operator or an admin can send it.</p>}
            </>
          )}
        </div>
      )}
    </div>
  );
}
