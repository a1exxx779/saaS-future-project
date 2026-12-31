import type { ReactNode } from 'react';
import { CheckCircle2, XCircle } from 'lucide-react';
import type { FixDecisions } from '../hooks/useFixDecisions';
import type { Fix } from '../types/api';
import ApprovalReview, { ApprovalBrief } from './ApprovalReview';
import SendToGit from './SendToGit';

export interface FixApprovalProps {
  fix: Pick<Fix, 'action_id' | 'status' | 'reason' | 'proposed_command' | 'preview' | 'dry_run' | 'rollback_plan' | 'can_open_pull_request'>;
  /** Operators and admins decide; viewers only read. */
  canAct: boolean;
  decisions: FixDecisions;
  /** The element that names the fix, read out with its buttons where a page shows several fixes. */
  describedBy?: string;
  /** What the buttons do. With it, only the effect of the fix is in view; the command, the dry run and undoing it are one press away. */
  children?: ReactNode;
}

/** A fix that waits for approval: what it would do, its dry run, how it is undone, and the decision. */
export default function FixApproval({ fix, canAct, decisions, describedBy, children }: FixApprovalProps) {
  const { decide, requestDryRun, deciding, dryRunning } = decisions;
  const id = fix.action_id;
  const review = (
    <ApprovalReview
      preview={fix.preview}
      dryRun={fix.dry_run}
      rollbackPlan={fix.rollback_plan}
      running={dryRunning.has(id)}
      onRunDryRun={canAct ? () => requestDryRun(id) : undefined}
      afterBrief={Boolean(children)}
    />
  );
  const inside = [
    fix.proposed_command && 'command', fix.dry_run && 'dry run', fix.rollback_plan && 'how to undo it',
  ].filter(Boolean);
  return (
    <>
      {!children ? review : (
        <>
          <ApprovalBrief preview={fix.preview} dryRun={fix.dry_run} rollbackPlan={fix.rollback_plan} />
          {(inside.length > 0 || fix.preview) && (
            <details className="zq-inc-more">
              <summary>Show the details{inside.length > 0 && `: ${inside.join(', ')}`}</summary>
              <div className="zq-inc-evidence">
                {fix.preview && fix.reason && <p className="zq-inc-text">{fix.reason}</p>}
                {fix.proposed_command && <code className="approval-review-code">{fix.proposed_command}</code>}
                {review}
              </div>
            </details>
          )}
          {canAct && children}
        </>
      )}
      {canAct ? (
        <div className="zq-inc-actions zq-decide">
          <button type="button" className="btn btn-primary" aria-describedby={describedBy} onClick={() => decide(id, 'approve')} disabled={deciding.has(id)}>
            <CheckCircle2 size={15} aria-hidden="true" /> Approve
          </button>
          <button type="button" className="btn btn-secondary" aria-describedby={describedBy} onClick={() => decide(id, 'reject')} disabled={deciding.has(id)}>
            <XCircle size={15} aria-hidden="true" /> Reject
          </button>
          <SendToGit fix={fix} decisions={decisions} describedBy={describedBy} />
        </div>
      ) : <p className="zq-section-note">An operator or an admin can approve or reject it.</p>}
    </>
  );
}
