import { useState } from 'react';
import { CheckCircle2, XCircle, Zap } from 'lucide-react';
import { useFixDecisions } from '../hooks/useFixDecisions';
import type { TriggerToast } from '../hooks/useToast';
import type { Fix, IncidentDetail, PodIssue } from '../types/api';
import { formatTime, messageOf } from '../utils/incidents';
import { classifyRemediationAction, confirmPlannedFix } from '../utils/remediationClassifier';
import { describeAction, describeRemediationStatus, REMEDIATION_TONE_BADGE } from '../utils/remediationStatus';
import { describeSentFix, sendFix } from '../utils/selfHeal';
import ApprovalReview from './ApprovalReview';
import { proposalText } from './FixPlanNote';
import RestartImpactNote from './RestartImpactNote';

export interface IncidentFixProps {
  incident: IncidentDetail;
  /** Operators and admins send, approve and reject fixes; viewers only read them. */
  canAct: boolean;
  onChanged: () => void;
  triggerToast?: TriggerToast;
}

/** The fix ZELQORA plans for the pod as it is now, unless one is on its way or ran after the cluster's last report. */
export function plannedFor(incident: IncidentDetail): PodIssue | null {
  const report = incident.pod_report;
  if (incident.status !== 'ACTIVE' || !report?.issue?.fix_plan) return null;
  const latest = incident.fixes[0];
  if (!latest) return report.issue;
  const reportIsOlder = Date.parse(latest.completed_at || '') > Date.parse(report.reported_at || '');
  return describeRemediationStatus(latest.status).final && !reportIsOlder ? report.issue : null;
}

function FixTitle({ fix }: { fix: Fix }) {
  const status = describeRemediationStatus(fix.status);
  return (
    <div className="zq-inc-fix-title">
      <strong>{describeAction(fix.action_type)}</strong>
      <span className={`badge ${status.tone === 'pending' ? 'badge-decision' : REMEDIATION_TONE_BADGE[status.tone]}`}>{status.label}</span>
    </div>
  );
}

/** The fixes of an incident: the latest one with its approval, what ZELQORA would do next, and the earlier ones. */
export default function IncidentFix({ incident, canAct, onChanged, triggerToast }: IncidentFixProps) {
  const { decide, requestDryRun, deciding, dryRunning } = useFixDecisions(onChanged, triggerToast);
  const [sending, setSending] = useState(false);
  const [refusal, setRefusal] = useState('');
  const [latest, ...earlier] = incident.fixes;
  const planned = plannedFor(incident);
  const { automatic, action, label } = classifyRemediationAction(planned);

  const send = async (issue: PodIssue) => {
    if (!action || !confirmPlannedFix(issue.fix_plan)) return;
    setSending(true);
    setRefusal('');
    try {
      triggerToast?.(describeSentFix(await sendFix(incident.cluster_id, issue.pod_name, issue.namespace, action)), 'success');
      onChanged();
    } catch (err) {
      setRefusal(messageOf(err));
    } finally {
      setSending(false);
    }
  };

  return (
    <>
      {latest && (
        <div className="zq-inc-fix">
          <FixTitle fix={latest} />
          {latest.reason && <p className="zq-inc-text">{latest.reason}</p>}
          {latest.proposed_command && <code className="approval-review-code">{latest.proposed_command}</code>}
          {latest.approved_by && (
            <p className="zq-section-note">
              {latest.status === 'REJECTED' ? 'Rejected' : 'Approved'} by {latest.approved_by}{latest.approved_at ? `, ${formatTime(latest.approved_at)}` : ''}.
            </p>
          )}
          {latest.status === 'PENDING_APPROVAL' && (
            <>
              <ApprovalReview
                preview={latest.preview}
                dryRun={latest.dry_run}
                rollbackPlan={latest.rollback_plan}
                running={dryRunning.has(latest.action_id)}
                onRunDryRun={canAct ? () => requestDryRun(latest.action_id) : undefined}
              />
              {canAct ? (
                <div className="zq-inc-actions">
                  <button type="button" className="btn btn-primary" onClick={() => decide(latest.action_id, 'approve')} disabled={deciding.has(latest.action_id)}>
                    <CheckCircle2 size={15} aria-hidden="true" /> Approve
                  </button>
                  <button type="button" className="btn btn-secondary" onClick={() => decide(latest.action_id, 'reject')} disabled={deciding.has(latest.action_id)}>
                    <XCircle size={15} aria-hidden="true" /> Reject
                  </button>
                </div>
              ) : <p className="zq-section-note">An operator or an admin can approve or reject it.</p>}
            </>
          )}
        </div>
      )}

      {planned?.fix_plan && (
        <div className="zq-inc-fix">
          <strong>{automatic ? (latest ? 'What ZELQORA would do next' : 'What ZELQORA would do') : 'No safe automatic fix. What to do'}</strong>
          <p className="zq-inc-text">{planned.fix_plan.fix}</p>
          {planned.runbook_proposal && <p className="zq-inc-text">{proposalText(planned.runbook_proposal)}</p>}
          <code className="approval-review-code">{planned.fix_plan.command}</code>
          {automatic && <RestartImpactNote impact={planned.restart_impact} />}
          {automatic && (canAct ? (
            <div className="zq-inc-actions">
              <button type="button" className="btn btn-primary" onClick={() => send(planned)} disabled={sending}>
                <Zap size={15} aria-hidden="true" /> {sending ? 'Sending the fix…' : label}
              </button>
            </div>
          ) : <p className="zq-section-note">An operator or an admin can send it.</p>)}
          {refusal && <p className="zq-inc-refusal" role="alert">{refusal}</p>}
        </div>
      )}

      {!latest && !planned && (
        <p className="zq-inc-text">
          {incident.status === 'ACTIVE' ? 'ZELQORA has no fix to propose: the cluster’s last report doesn’t show what to fix.' : 'ZELQORA ran no fix for this incident.'}
        </p>
      )}

      {earlier.length > 0 && (
        <details className="zq-inc-more">
          <summary>Earlier fixes ({earlier.length})</summary>
          <ul className="zq-inc-earlier">
            {earlier.map((fix) => (
              <li key={fix.action_id}>
                <FixTitle fix={fix} />
                <p className="zq-section-note">{[formatTime(fix.queued_at), fix.verification_details || fix.reason].filter(Boolean).join('. ')}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
