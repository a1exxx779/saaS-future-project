import React from 'react';
import { Info, Wrench } from 'lucide-react';

/**
 * What is wrong with a pod and what the self-heal button does about it, from the backend's fix plan
 * (backend/app/services/fix_planner.py). When no automatic fix would help, says what a person should do instead.
 */
export default function FixPlanNote({ plan }) {
  if (!plan) return null;
  const fixLabel = plan.automatic ? 'What the button does:' : 'No safe automatic fix:';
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
    </div>
  );
}
