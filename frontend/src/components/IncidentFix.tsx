import { useState } from 'react';
import { Zap } from 'lucide-react';
import { useFixDecisions } from '../hooks/useFixDecisions';
import type { TriggerToast } from '../hooks/useToast';
import type { Fix, IncidentDetail, PodIssue } from '../types/api';
import { formatTime, messageOf } from '../utils/incidents';
import { classifyRemediationAction, confirmPlannedFix } from '../utils/remediationClassifier';
import { describeAction, describeRemediationStatus, fixBadge, fixDetails } from '../utils/remediationStatus';
import { describeSentFix, sendFix } from '../utils/selfHeal';
import FixApproval from './FixApproval';
import FixInGit, { PullRequestLink } from './FixInGit';
import { proposalText } from './FixPlanNote';
import RestartImpactNote from './RestartImpactNote';
import SendToGit from './SendToGit';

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

/** A command, one press away: the words above it say what it does. */
function Command({ children }: { children: string }) {
  return (
    <details className="zq-inc-more">
      <summary>Show the command</summary>
      <code className="approval-review-code">{children}</code>
    </details>
  );
}

function FixTitle({ fix }: { fix: Fix }) {
  const status = describeRemediationStatus(fix.status);
  return (
    <div className="zq-inc-fix-title">
      <strong>{describeAction(fix.action_type)}</strong>
      <span className={`badge ${fixBadge(fix.status)}`}>{status.label}</span>
    </div>
  );
}

// Fixes of one pod, job or volume: a new version of the app doesn't bring them back.
const NOT_ABOUT_A_VERSION = ['rerun_job', 'grow_volume', 'clear_finalizers', 'delete', 'coredns_reload'];

/** The fixes of an incident: the latest one with its approval, what ZELQORA would do next, and the earlier ones. */
export default function IncidentFix({ incident, canAct, onChanged, triggerToast }: IncidentFixProps) {
  const decisions = useFixDecisions(onChanged, triggerToast);
  const [sending, setSending] = useState(false);
  const [refusal, setRefusal] = useState('');
  const [latest, ...earlier] = incident.fixes;
  const planned = plannedFor(incident);
  const { automatic, action, label } = classifyRemediationAction(planned);
  const waits = latest?.status === 'PENDING_APPROVAL';
  const rejected = latest?.status === 'REJECTED' && incident.status === 'ACTIVE';
  const nextTitle = rejected && canAct && latest.action_type === action ? 'You can still send it' : latest ? 'What ZELQORA would do next' : 'What ZELQORA would do';
  const manualTitle = planned?.fix_plan?.measuring ? 'No fix yet. ZELQORA is still measuring' : 'No safe automatic fix. What to do';

  const demo = Boolean(incident.pod_report?.is_demo);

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
          {latest.reason && !(waits && latest.preview) && <p className="zq-inc-text">{latest.reason}</p>}
          {!waits && latest.status !== 'PULL_REQUEST' && latest.proposed_command && <Command>{latest.proposed_command}</Command>}
          {latest.approved_by && (
            <p className="zq-section-note">
              {latest.status === 'REJECTED' ? 'Rejected' : latest.status === 'PULL_REQUEST' ? 'Sent to Git' : 'Approved'} by {latest.approved_by}{latest.approved_at ? `, ${formatTime(latest.approved_at)}` : ''}.
              {rejected && ` ZELQORA won’t propose it again${NOT_ABOUT_A_VERSION.includes(latest.action_type) ? '' : ' for this version of the app'} while this incident is open.`}
            </p>
          )}
          {waits && (
            <FixApproval fix={latest} canAct={canAct} decisions={decisions} describedBy="fix-decision">
              <p id="fix-decision" className="zq-inc-text">
                {demo ? 'Approve only simulates it, because this is a demo cluster.' : `Nothing has run yet. Approve runs it in ${incident.cluster_name}.`} Reject runs nothing.
              </p>
            </FixApproval>
          )}
          {latest.status === 'PULL_REQUEST' ? <FixInGit fix={latest} canAct={canAct} decisions={decisions} /> : <PullRequestLink fix={latest} />}
          {latest.status !== 'PENDING_APPROVAL' && canAct && latest.can_open_pull_request && (
            <div className="zq-inc-actions"><SendToGit fix={latest} decisions={decisions} /></div>
          )}
        </div>
      )}

      {planned?.fix_plan && (
        <div className="zq-inc-fix">
          <strong>{automatic ? nextTitle : manualTitle}</strong>
          <p className="zq-inc-text">{planned.fix_plan.fix}</p>
          {planned.runbook_proposal && <p className="zq-inc-text">{proposalText(planned.runbook_proposal)}</p>}
          {automatic ? <><RestartImpactNote impact={planned.restart_impact} />{planned.fix_plan.command && <Command>{planned.fix_plan.command}</Command>}</> : <code className="approval-review-code">{planned.fix_plan.command}</code>}
          {automatic && (canAct ? (
            <>
              <p id="fix-sends" className="zq-inc-text">
                {demo ? 'The button only simulates it, because this is a demo cluster.'
                  : `The button sends it to ${incident.cluster_name}. If that cluster’s rules ask for an approval, it waits for one first.`}
              </p>
              <div className="zq-inc-actions">
                <button type="button" className="btn btn-primary" aria-describedby="fix-sends" onClick={() => send(planned)} disabled={sending}>
                  <Zap size={15} aria-hidden="true" /> {sending ? 'Sending the fix…' : label}
                </button>
              </div>
            </>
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
                <p className="zq-section-note">{[formatTime(fix.queued_at), fixDetails(fix.verification_details) || fix.reason].filter(Boolean).join('. ')}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
