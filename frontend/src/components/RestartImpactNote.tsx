import React from 'react';
import { AlertOctagon, AlertTriangle, HelpCircle, ShieldCheck } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import type { RestartImpact } from '../types/api';

// Labels for the `restart_impact.level` values computed by backend/app/services/restart_impact.py.
const LEVELS: Record<RestartImpact['level'], { Icon: LucideIcon; tone: string; label: string }> = {
  no_interruption_expected: { Icon: ShieldCheck, tone: 'ok', label: 'No interruption expected' },
  interruption_possible: { Icon: AlertTriangle, tone: 'warn', label: 'Brief interruption possible' },
  interruption_expected: { Icon: AlertOctagon, tone: 'bad', label: 'Brief outage expected' },
  already_down: { Icon: AlertOctagon, tone: 'bad', label: 'App is already down' },
  unknown: { Icon: HelpCircle, tone: 'unknown', label: 'Impact unknown' },
};

/** One line saying what a restart will do to the app's users, based on how many copies are ready. */
export default function RestartImpactNote({ impact }: { impact?: RestartImpact | null }) {
  if (!impact) return null;
  const { Icon, tone, label } = LEVELS[impact.level] || LEVELS.unknown;
  return (
    <div className={`zq-impact zq-impact--${tone}`} role="note" aria-label={`Restart impact: ${label}`}>
      <Icon size={14} aria-hidden="true" className="zq-impact__icon" />
      <span>
        <strong>{label}.</strong> {impact.summary}
      </span>
    </div>
  );
}
