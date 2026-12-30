import React, { useEffect, useState } from 'react';
import { issueForTarget } from '../utils/proposedFix';
import FixPlanNote from './FixPlanNote';
import RestartImpactNote from './RestartImpactNote';
import type { PodIssue } from '../types/api';

export interface ProposedFixNotesProps {
  target: string | null;
  namespace: string;
  action: string | null;
}

/**
 * Under a fix the copilot proposes: ZELQORA's own diagnosis of the pod when it says something else, and what a restart
 * would mean for users.
 */
export default function ProposedFixNotes({ target, namespace, action }: ProposedFixNotesProps) {
  const [issue, setIssue] = useState<PodIssue | null>(null);

  useEffect(() => {
    setIssue(null);
    if (!target) return undefined;
    let cancelled = false;
    issueForTarget(target, namespace)
      .then((found) => { if (!cancelled) setIssue(found); })
      .catch(() => {}); // only notes: approving checks the target again and says when it can't
    return () => { cancelled = true; };
  }, [target, namespace]);

  if (!issue) return null;
  const differs = issue.fix_plan && issue.fix_plan.action !== action;
  return (
    <>
      {differs && <FixPlanNote plan={issue.fix_plan} />}
      <RestartImpactNote impact={action ? issue.restart_impact : null} />
    </>
  );
}
