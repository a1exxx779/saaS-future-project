import type { FixPlan, PodIssue } from '../types/api';

export type RemediationActionType =
  | 'restart'
  | 'scale_memory'
  | 'rollback'
  | 'clear_finalizers'
  | 'coredns_reload';

export interface RemediationClassification {
  /** Action sent to /self-heal, or null when no automatic fix would help (the button is disabled). */
  action: RemediationActionType | null;
  automatic: boolean;
  label: string;
  tag: string;
  description: string;
  badgeColor: string;
  boxShadow: string;
  plan: FixPlan | null;
}

const STYLES: Record<RemediationActionType, { label: string; tag: string; badgeColor: string; boxShadow: string }> = {
  scale_memory: {
    label: '⚡ Raise Memory Limit (+50%)',
    tag: 'Raise memory',
    badgeColor: 'linear-gradient(135deg, var(--color-red-500), var(--color-amber-500))',
    boxShadow: '0 0 14px rgba(var(--rgb-red-500), 0.4)',
  },
  rollback: {
    label: '⚡ Roll Back to Previous Version',
    tag: 'Roll back',
    badgeColor: 'linear-gradient(135deg, var(--color-amber-500), var(--color-amber-600))',
    boxShadow: '0 0 14px rgba(var(--rgb-amber-500), 0.4)',
  },
  clear_finalizers: {
    label: '⚡ Clear Finalizers',
    tag: 'Clear finalizers',
    badgeColor: 'linear-gradient(135deg, var(--color-violet-500), var(--color-violet-700))',
    boxShadow: '0 0 14px rgba(var(--rgb-violet-500), 0.4)',
  },
  coredns_reload: {
    label: '⚡ Restart CoreDNS',
    tag: 'Restart DNS',
    badgeColor: 'linear-gradient(135deg, var(--color-cyan-500), var(--color-sky-600))',
    boxShadow: '0 0 14px rgba(var(--rgb-cyan-500), 0.4)',
  },
  restart: {
    label: '⚡ Try a Restart',
    tag: 'Restart',
    badgeColor: 'linear-gradient(135deg, var(--color-red-500), var(--color-amber-500))',
    boxShadow: '0 0 14px rgba(var(--rgb-red-500), 0.4)',
  },
};

const MANUAL = {
  label: 'No automatic fix',
  tag: 'Manual',
  badgeColor: 'linear-gradient(135deg, var(--color-slate-600), var(--color-slate-700))',
  boxShadow: 'none',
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
      action: null,
      automatic: false,
      description: plan?.fix || (issue ? 'No diagnosis for this issue yet.' : 'No failing pods.'),
      plan,
    };
  }
  const style = STYLES[action];
  return {
    ...style,
    label: plan.needs_approval ? `${style.label} (asks first)` : style.label,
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

/** Asks the user before actions whose plan says a person should confirm them. Returns false to cancel. */
export function confirmPlannedFix(plan?: FixPlan | null): boolean {
  if (!plan?.needs_approval || typeof window === 'undefined' || typeof window.confirm !== 'function') return true;
  return window.confirm(`${plan.problem}\n\n${plan.fix}\n\nRun this fix now?`);
}
