import { Gauge } from 'lucide-react';
import type { OrgPlan } from '../types/api';

function UsageRow({ label, used, limit, note }: { label: string; used: number; limit: number | null; note?: string }) {
  const full = limit !== null && used >= limit;
  return (
    <div className="zq-plan-row">
      <div className="zq-plan-count">
        <span>{label}</span>
        <strong className={full ? 'zq-plan-full' : undefined}>{limit === null ? `${used}, no limit` : `${used} of ${limit}`}</strong>
      </div>
      {limit !== null && <meter className="zq-plan-meter" aria-label={label} min={0} max={limit} value={Math.min(used, limit)} />}
      {note && <div className="zq-plan-note">{note}</div>}
    </div>
  );
}

/** The organization's plan and how much of it is used. Only the operator changes a plan, so there is nothing to edit. */
export default function PlanCard({ plan }: { plan: OrgPlan }) {
  const { limits, usage } = plan;
  const clustersFull = limits.clusters !== null && usage.clusters >= limits.clusters;
  const usersFull = limits.users !== null && usage.users + usage.open_invites >= limits.users;
  return (
    <section className="zq-plan" aria-labelledby="plan-title">
      <div className="zq-row">
        <Gauge size={18} color="var(--color-cyan-500)" aria-hidden="true" />
        <h3 id="plan-title">Plan: {plan.name || 'no limits'}</h3>
      </div>
      <div className="zq-plan-rows">
        <UsageRow label="Clusters" used={usage.clusters} limit={limits.clusters} note="Demo clusters don't count." />
        <UsageRow
          label="Users"
          used={usage.users}
          limit={limits.users}
          note={
            usage.open_invites > 0
              ? `${usage.open_invites} open ${usage.open_invites === 1 ? 'invite' : 'invites'} waiting. Suspended users don't count.`
              : "Suspended users don't count."
          }
        />
      </div>
      {(clustersFull || usersFull) && (
        <p className="zq-plan-hint">
          {clustersFull && usersFull ? 'No places left for clusters or users.' : clustersFull ? 'No places left for clusters.' : 'No places left for users.'}{' '}
          Everything already connected keeps working. To add more, free a place or ask for a bigger plan.
        </p>
      )}
    </section>
  );
}
