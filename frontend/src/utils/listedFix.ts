import type { ListedIncident } from '../types/api';
import { describeAction, describeRemediationStatus } from './remediationStatus';

export interface FixInWords {
  /** The fix, or that there is none. */
  name: string;
  /** Where it stands: suggested, waiting for approval, failed… */
  state: string;
  /** The last fix, when another one is suggested: one that failed is never left out. */
  before?: string;
  /** Nothing is suggested and nothing was run. */
  none?: boolean;
}

const nameOf = (fix: NonNullable<ListedIncident['latest_fix']>) => (fix.runbook_name ? `Runbook: ${fix.runbook_name}` : describeAction(fix.action_type));

/** What is done about an incident, for its row: the fix that is on its way, else the one ZELQORA suggests, else the last one. */
export function listedFix({ status, latest_fix: latest, planned_fix: planned }: ListedIncident): FixInWords {
  const last = latest && { name: nameOf(latest), state: describeRemediationStatus(latest.status).label };
  if (planned) {
    const [name, now] = planned.action_type ? [describeAction(planned.action_type), 'Suggested']
      : planned.measuring ? ['Still measuring', 'No fix yet'] : ['Fix it by hand', 'No safe automatic fix'];
    return {
      name,
      state: planned.out_of_date ? `${now}, from an old report` : now,
      ...(last && { before: `Before: ${last.name}, ${last.state.toLowerCase()}` }),
    };
  }
  if (last) return last;
  return { name: status === 'ACTIVE' ? 'No fix known' : 'No fix was run', state: '', none: true };
}
