import { CheckCircle2 } from 'lucide-react';

export function StatusBadge({ status }: { status: string }) {
  if (status === 'ACTIVE') {
    return <span className="badge badge-critical"><span className="pulse-dot critical" aria-hidden="true" />Open</span>;
  }
  return <span className="badge badge-healthy"><CheckCircle2 size={12} aria-hidden="true" />Resolved</span>;
}

export function SeverityBadge({ severity }: { severity: string }) {
  const critical = severity === 'CRITICAL';
  return <span className={`badge ${critical ? 'badge-critical' : 'badge-warning'}`}>{critical ? 'Critical' : 'Warning'}</span>;
}
