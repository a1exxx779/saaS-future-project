import { useEffect, useState } from 'react';
import type { IncidentDetail } from '../types/api';
import { classifyRemediationAction } from '../utils/remediationClassifier';
import { describeAction, describeRemediationStatus } from '../utils/remediationStatus';
import { plannedFor } from './IncidentFix';

/** The step of the incident's story that holds its fixes. */
export const FIX_STEP = 3;
const TITLE = `incident-step-${FIX_STEP}`;

/** The fix that waits for somebody: to approve it, to merge it, to send it, or to do it by hand. */
export function openFix(incident: IncidentDetail): { name: string; state: string } | null {
  const [latest] = incident.fixes;
  if (latest && ['PENDING_APPROVAL', 'PULL_REQUEST'].includes(latest.status)) {
    return { name: describeAction(latest.action_type), state: describeRemediationStatus(latest.status).label };
  }
  const planned = plannedFor(incident);
  if (!planned || planned.fix_plan?.measuring) return null;
  const { automatic, action } = classifyRemediationAction(planned);
  const old = incident.pod_report?.out_of_date ? ', from the last report' : '';
  if (planned.fix_plan?.already_tried) return { name: 'What to do', state: `The last try didn’t help${old}` };
  return automatic && action
    ? { name: describeAction(action), state: `Proposed fix${old}` }
    : { name: 'What to do', state: `No safe automatic fix${old}` };
}

/** On a phone: names the open fix at the bottom of the screen and leads to it, while it is out of sight. It decides nothing itself. */
export default function IncidentFixBar({ incident }: { incident: IncidentDetail }) {
  const [away, setAway] = useState(false);
  const fix = openFix(incident);
  const waiting = Boolean(fix);

  useEffect(() => {
    const section = document.getElementById(TITLE)?.closest('section');
    if (!waiting || !section || typeof IntersectionObserver !== 'function') return undefined;
    // A sliver above the bar isn't "in sight".
    const observer = new IntersectionObserver((entries) => setAway(!entries[entries.length - 1].isIntersecting), { rootMargin: '0px 0px -120px 0px' });
    observer.observe(section);
    return () => observer.disconnect();
  }, [waiting]);

  if (!fix) return null;
  const show = () => {
    const title = document.getElementById(TITLE);
    title?.scrollIntoView?.({ block: 'start' });
    title?.focus({ preventScroll: true });
  };
  return (
    <div className="zq-inc-fixbar" hidden={!away}>
      <p><strong>{fix.name}</strong><span>{fix.state}</span></p>
      <button type="button" className="btn btn-primary" onClick={show}>See the fix</button>
    </div>
  );
}
