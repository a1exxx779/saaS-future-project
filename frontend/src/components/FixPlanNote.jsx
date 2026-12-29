import React from 'react';
import { BookOpen, Info, Wrench } from 'lucide-react';

/** What happened to the organization's runbook linked to this error type (v4 item 20), in words. */
export function proposalText(proposal) {
  if (!proposal || !proposal.name) return null;
  const name = `"${proposal.name}" (version ${proposal.version})`;
  if (proposal.action_id) return `Your runbook ${name} is proposed instead and waits for approval on the Approvals page.`;
  if (proposal.status === 'SKIPPED') return `Your runbook ${name} is linked to this error; it is proposed when AI auto-heal is on.`;
  if (proposal.blocked_by === 'earlier_fixes') return `Your runbook ${name} is linked to this error. ${proposal.reason}`;
  if (proposal.status === 'BLOCKED_BY_POLICY') return `Your runbook ${name} is linked to this error, but the cluster's rules refused it: ${proposal.reason}`;
  return `Your runbook ${name} is linked to this error${proposal.reason ? `: ${proposal.reason}` : '.'}`;
}

/**
 * What is wrong with a pod and what the self-heal button does about it, from the backend's fix plan
 * (backend/app/services/fix_planner.py). When no automatic fix would help, says what a person should do instead.
 * `proposal` is the runbook proposed for the error in place of the built-in fix, when the organization linked one.
 */
export default function FixPlanNote({ plan, proposal = null }) {
  if (!plan) return null;
  const runbook = proposalText(proposal);
  const fixLabel = plan.automatic ? 'What the button does:' : plan.measuring ? 'No fix yet:' : 'No safe automatic fix:';
  return (
    <div className={`zq-fixplan ${plan.automatic ? '' : 'zq-fixplan--manual'}`} role="note" aria-label="Self-heal plan">
      <div className="zq-fixplan__row">
        <Info size={14} aria-hidden="true" className="zq-fixplan__icon" />
        <span>
          <strong>What&apos;s wrong:</strong> {plan.problem}
        </span>
      </div>
      <div className="zq-fixplan__row">
        <Wrench size={14} aria-hidden="true" className="zq-fixplan__icon" />
        <span>
          <strong>{fixLabel}</strong> {plan.fix}
        </span>
      </div>
      {runbook && (
        <div className="zq-fixplan__row">
          <BookOpen size={14} aria-hidden="true" className="zq-fixplan__icon" />
          <span>
            <strong>Runbook:</strong> {runbook}
          </span>
        </div>
      )}
    </div>
  );
}
