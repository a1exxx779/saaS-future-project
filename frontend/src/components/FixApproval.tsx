import { CheckCircle2, XCircle } from 'lucide-react';
import type { FixDecisions } from '../hooks/useFixDecisions';
import type { Fix } from '../types/api';
import ApprovalReview from './ApprovalReview';
import SendToGit from './SendToGit';

export interface FixApprovalProps {
  fix: Pick<Fix, 'action_id' | 'status' | 'preview' | 'dry_run' | 'rollback_plan' | 'can_open_pull_request'>;
  /** Operators and admins decide; viewers only read. */
  canAct: boolean;
  decisions: FixDecisions;
  /** The element that names the fix, read out with its buttons where a page shows several fixes. */
  describedBy?: string;
}

/** A fix that waits for approval: what it would do, its dry run, how it is undone, and the decision. */
export default function FixApproval({ fix, canAct, decisions, describedBy }: FixApprovalProps) {
  const { decide, requestDryRun, deciding, dryRunning } = decisions;
  const id = fix.action_id;
  return (
    <>
      <ApprovalReview
        preview={fix.preview}
        dryRun={fix.dry_run}
        rollbackPlan={fix.rollback_plan}
        running={dryRunning.has(id)}
        onRunDryRun={canAct ? () => requestDryRun(id) : undefined}
      />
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
