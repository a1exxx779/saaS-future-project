import type { Incident } from '../types/api';
import StateBadge from './StateBadge';

/** How serious an open incident is; for one that is over, that it is, and how serious it was. */
export default function IncidentState({ incident }: { incident: Pick<Incident, 'status' | 'severity'> }) {
  const critical = incident.severity === 'CRITICAL';
  if (incident.status === 'ACTIVE') return <StateBadge health={critical ? 'critical' : 'warning'}>{critical ? 'Critical' : 'Warning'}</StateBadge>;
  return <><StateBadge health="healthy">Resolved</StateBadge> <span className="zq-inc-muted">{critical ? 'Was critical' : 'Was a warning'}</span></>;
}
