import { soundFx } from '../utils/audioFx';
import { activatableProps } from '../utils/a11y';
import { summarizeFleet } from '../utils/fleetSummary';
import type { SummarisedCluster } from '../utils/fleetSummary';

export interface FleetSummaryBannerProps {
  clusters: readonly SummarisedCluster[];
  /** Opens a page: the overview, the clusters, or the incidents. */
  onNavigate: (page: 'overview' | 'clusters' | 'incidents') => void;
  onOpenScorecard: () => void;
}

/** The fleet's counts on the overview. Each card opens the page (or the scorecard) behind its number. */
export default function FleetSummaryBanner({ clusters, onNavigate, onOpenScorecard }: FleetSummaryBannerProps) {
  const { total, healthy, warning, critical, healthPct } = summarizeFleet(clusters);
  const go = (page: 'overview' | 'clusters' | 'incidents') => activatableProps(() => { soundFx.playClick(); onNavigate(page); });

  return (
    <div className="stats-banner">
      <div className="stat-card stat-card-wide" style={{ cursor: 'pointer' }} {...go('overview')}>
        <div className="stat-title">Fleet Universe</div>
        <div className="stat-value" style={{ color: 'var(--color-white)', fontSize: '1.8rem' }}>
          Real-time Health
        </div>
        <div className="stat-desc" style={{ color: 'var(--text-muted)' }}>
          Monitoring {total} {total === 1 ? 'cluster' : 'clusters'}
        </div>
      </div>

      <div className="stat-card" style={{ cursor: 'pointer' }} {...go('clusters')}>
        <div className="stat-title">Total Clusters</div>
        <div className="stat-value" style={{ color: 'var(--accent-cyan)' }}>{total}</div>
        <div style={{ height: '4px', background: 'linear-gradient(90deg, var(--color-cyan-500), transparent)', borderRadius: '2px', marginTop: '6px' }} />
      </div>

      <div className="stat-card" style={{ cursor: 'pointer' }} {...go('clusters')}>
        <div className="stat-title">Healthy</div>
        <div className="stat-value" style={{ color: 'var(--color-emerald-500)' }}>{healthy}</div>
        <div style={{ height: '4px', background: 'linear-gradient(90deg, var(--color-emerald-500), transparent)', borderRadius: '2px', marginTop: '6px' }} />
      </div>

      <div className="stat-card" style={{ cursor: 'pointer' }} {...go('incidents')}>
        <div className="stat-title">Warning</div>
        <div className="stat-value" style={{ color: 'var(--color-amber-500)' }}>{warning}</div>
        <div style={{ height: '4px', background: 'linear-gradient(90deg, var(--color-amber-500), transparent)', borderRadius: '2px', marginTop: '6px' }} />
      </div>

      <div className="stat-card" style={{ cursor: 'pointer' }} {...go('incidents')}>
        <div className="stat-title">Critical</div>
        <div className="stat-value" style={{ color: 'var(--color-red-500)' }}>{critical}</div>
        <div style={{ height: '4px', background: 'linear-gradient(90deg, var(--color-red-500), transparent)', borderRadius: '2px', marginTop: '6px' }} />
      </div>

      <div className="stat-card stat-card-health" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer' }} {...activatableProps(() => { soundFx.playClick(); onOpenScorecard(); })}>
        <div>
          <div className="stat-title">Fleet Health</div>
          <div className="stat-value" style={{ color: total === 0 ? 'var(--text-muted)' : healthPct >= 80 ? 'var(--color-emerald-500)' : healthPct >= 50 ? 'var(--color-amber-500)' : 'var(--color-red-500)', fontSize: '1.8rem' }}>{total === 0 ? 'N/A' : `${healthPct}%`}</div>
          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{total === 0 ? 'Awaiting Cluster Connection' : `${healthy} of ${total} clusters healthy`}</div>
        </div>
        <svg width="60" height="60" viewBox="0 0 36 36" aria-hidden="true">
          <path stroke="rgba(var(--rgb-white), 0.1)" strokeWidth="3.5" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
          <path stroke="var(--color-emerald-500)" strokeDasharray={`${healthPct}, 100`} strokeWidth="3.5" strokeLinecap="round" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
        </svg>
      </div>
    </div>
  );
}
