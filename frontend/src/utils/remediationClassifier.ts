import type { FixPlan, PodIssue } from '../types/api';

export type RemediationActionType =
  | 'restart'
  | 'scale_memory'
  | 'rollback'
  | 'clear_finalizers'
  | 'coredns_reload'
  | 'rerun_job'
  | 'grow_volume'
  | 'lower_requests';

export interface RemediationClassification {
  /** Action sent to /self-heal, or null when no automatic fix would help (the button is disabled). */
  action: RemediationActionType | null;
  automatic: boolean;
  label: string;
  tag: string;
  description: string;
  plan: FixPlan | null;
}

const STYLES: Record<RemediationActionType, { label: string; tag: string }> = {
  scale_memory: {
    label: 'Raise Memory Limit',
    tag: 'Raise memory',
  },
  rollback: {
    label: 'Roll Back to an Earlier Version',
    tag: 'Roll back',
  },
  clear_finalizers: {
    label: 'Clear Finalizers',
    tag: 'Clear finalizers',
  },
  coredns_reload: {
    label: 'Restart CoreDNS',
    tag: 'Restart DNS',
  },
  rerun_job: {
    label: 'Run the Job Again',
    tag: 'Run again',
  },
  grow_volume: {
    label: 'Make the Volume Bigger',
    tag: 'Make bigger',
  },
  lower_requests: {
    label: 'Lower the Request',
    tag: 'Lower request',
  },
  restart: {
    label: 'Try a Restart',
    tag: 'Restart',
  },
};

const MANUAL = {
  label: 'No automatic fix',
  tag: 'Manual',
};

/**
 * What the self-heal button does for an issue. The decision is the backend's (`issue.fix_plan`, from
 * backend/app/services/fix_planner.py), so the button, the diagnosis text and the command the agent runs agree.
 * Without a plan the button stays disabled rather than guessing from keywords.
 */
export function classifyRemediationAction(
  issue?: Partial<PodIssue> | null
): RemediationClassification {
  const plan = issue?.fix_plan || null;
  const action = plan?.automatic ? (plan.action as RemediationActionType | null) : null;
  if (!plan || !action || !STYLES[action]) {
    return {
      ...MANUAL,
      ...(plan?.measuring && { label: 'Still measuring' }),
      action: null,
      automatic: false,
      description: plan?.fix || (issue ? 'No diagnosis for this issue yet.' : 'Nothing is failing.'),
      plan,
    };
  }
  const style = STYLES[action];
  const asks = HELD_FOR_APPROVAL.has(action) ? 'needs approval' : 'asks first';
  return {
    ...style,
    label: plan.needs_approval ? `${style.label} (${asks})` : style.label,
    action,
    automatic: true,
    description: plan.fix,
    plan,
  };
}

/** The first issue in a list that has an automatic fix, for buttons that heal "the cluster". */
export function firstFixableIssue<T extends Partial<PodIssue>>(issues?: T[] | null): T | null {
  return (issues || []).find((i) => i?.fix_plan?.automatic) || null;
}

/** Fixes the server always holds for approval, whoever starts them: the question is asked there, with what they'd do. */
const HELD_FOR_APPROVAL = new Set(['rerun_job', 'grow_volume']);

/** Asks the user before actions whose plan says a person should confirm them. Returns false to cancel. */
export function confirmPlannedFix(plan?: FixPlan | null): boolean {
  if (!plan?.needs_approval || HELD_FOR_APPROVAL.has(plan.action || '') || typeof window === 'undefined' || typeof window.confirm !== 'function') return true;
  return window.confirm(`${plan.problem}\n\n${plan.fix}\n\nRun this fix now?`);
}
