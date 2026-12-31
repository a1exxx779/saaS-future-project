import { useId } from 'react';
import { CheckCircle2, XCircle } from 'lucide-react';
import type { FixDecisions } from '../hooks/useFixDecisions';
import { useNow } from '../hooks/useNow';
import type { Fix } from '../types/api';
import { formatDuration } from '../utils/incidents';
import ApprovalReview, { ApprovalBrief } from './ApprovalReview';
import SendToGit from './SendToGit';

export interface FixApprovalProps {
  fix: Pick<Fix, 'action_id' | 'cluster_name' | 'status' | 'expires_at' | 'proposed_command' | 'preview' | 'dry_run' | 'rollback_plan' | 'can_open_pull_request'>;
  /** On a demo cluster a fix is only simulated. */
  demo?: boolean;
  /** Operators and admins decide; viewers only read. */
  canAct: boolean;
  decisions: FixDecisions;
  /** The element that names the fix, read out with its buttons where a page shows several fixes. */
  describedBy?: string;
  /** Why it was proposed, for the details: where the page doesn't say it. */
  reason?: string | null;
}

/** What happens if nobody decides. Nothing when the server doesn't say until when the fix can run. */
function withoutDecision(expiresAt: string | null | undefined, now: number): string {
  const left = Date.parse(expiresAt || '') - now;
  if (Number.isNaN(left)) return '';
  return left > 0 ? ` If nobody decides, it expires in ${formatDuration(left)} and nothing runs.` : ' It waited too long and can’t run any more.';
}

/**
 * A fix that waits for approval, on the Approvals page and in its incident: what it would do and what users notice, what
 * the buttons do, and the decision. The command, the dry run and undoing it are one press away.
 */
export default function FixApproval({ fix, demo = false, canAct, decisions, describedBy, reason }: FixApprovalProps) {
  const { decide, requestDryRun, deciding, dryRunning } = decisions;
  const now = useNow();
  const note = useId();
  const id = fix.action_id;
  const described = [describedBy, note].filter(Boolean).join(' ');
  const inside = [
    fix.proposed_command && 'command', fix.dry_run && 'dry run', fix.rollback_plan && 'how to undo it',
  ].filter(Boolean);
  const buttons = `${demo ? 'Approve only simulates it, because this is a demo cluster.' : `Nothing has run yet. Approve runs it in ${fix.cluster_name}.`} Reject runs nothing.`;
  return (
    <>
      <ApprovalBrief preview={fix.preview} dryRun={fix.dry_run} rollbackPlan={fix.rollback_plan} />
      {(inside.length > 0 || fix.preview) && (
        <details className="zq-inc-more">
          <summary aria-describedby={describedBy}>Show the details{inside.length > 0 && `: ${inside.join(', ')}`}</summary>
          <div className="zq-inc-evidence">
            {reason && <p className="zq-inc-text">{reason}</p>}
            {fix.proposed_command && <code className="approval-review-code">{fix.proposed_command}</code>}
            <ApprovalReview
              preview={fix.preview}
              dryRun={fix.dry_run}
              rollbackPlan={fix.rollback_plan}
              running={dryRunning.has(id)}
              onRunDryRun={canAct ? () => requestDryRun(id) : undefined}
            />
          </div>
        </details>
      )}
      <p id={note} className="zq-inc-text">{canAct ? buttons : 'An operator or an admin can approve or reject it.'}{withoutDecision(fix.expires_at, now)}</p>
      {canAct && (
        <div className="zq-inc-actions zq-decide">
          <button type="button" className="btn btn-primary" aria-describedby={described} onClick={() => decide(id, 'approve')} disabled={deciding.has(id)}>
            <CheckCircle2 size={15} aria-hidden="true" /> Approve
          </button>
          <button type="button" className="btn btn-secondary" aria-describedby={described} onClick={() => decide(id, 'reject')} disabled={deciding.has(id)}>
            <XCircle size={15} aria-hidden="true" /> Reject
          </button>
          <SendToGit fix={fix} decisions={decisions} describedBy={described} />
        </div>
      )}
    </>
  );
}
