import { soundFx } from '../utils/audioFx';
import { activatableProps } from '../utils/a11y';
import { summarizeFleet } from '../utils/fleetSummary';
import type { SummarisedCluster } from '../utils/fleetSummary';

type SummaryPage = 'clusters' | 'incidents' | 'reports';

export interface FleetSummaryBannerProps {
  clusters: readonly SummarisedCluster[];
  /** Opens the page behind a figure. */
  onNavigate: (page: SummaryPage) => void;
}

/** The fleet's counts on the overview. Each card opens the page behind its number. */
export default function FleetSummaryBanner({ clusters, onNavigate }: FleetSummaryBannerProps) {
  const { total, healthy, warning, critical, healthPct } = summarizeFleet(clusters);
  const go = (page: SummaryPage) => activatableProps(() => { soundFx.playClick(); onNavigate(page); });

  return (
    <div className="stats-banner">
      <div className="stat-card" style={{ cursor: 'pointer' }} {...go('clusters')}>
        <div className="stat-title">Clusters</div>
        <div className="stat-value" style={{ color: 'var(--color-white)' }}>{total}</div>
      </div>

      <div className="stat-card" style={{ cursor: 'pointer' }} {...go('clusters')}>
        <div className="stat-title">Healthy</div>
        <div className="stat-value" style={{ color: 'var(--color-emerald-500)' }}>{healthy}</div>
      </div>

      <div className="stat-card" style={{ cursor: 'pointer' }} {...go('incidents')}>
        <div className="stat-title">Warning</div>
        <div className="stat-value" style={{ color: warning ? 'var(--status-warning)' : 'var(--text-secondary)' }}>{warning}</div>
      </div>

      <div className="stat-card" style={{ cursor: 'pointer' }} {...go('incidents')}>
        <div className="stat-title">Critical</div>
        <div className="stat-value" style={{ color: critical ? 'var(--status-critical)' : 'var(--text-secondary)' }}>{critical}</div>
      </div>

      <div className="stat-card stat-card-health" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer' }} {...go('reports')}>
        <div>
          <div className="stat-title">Fleet health</div>
          <div className="stat-value" style={{ color: total === 0 ? 'var(--text-muted)' : healthPct >= 80 ? 'var(--color-emerald-500)' : healthPct >= 50 ? 'var(--color-amber-500)' : 'var(--color-red-500)', fontSize: 'var(--text-2xl)' }}>{total === 0 ? 'N/A' : `${healthPct}%`}</div>
          <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)' }}>{total === 0 ? 'No cluster connected' : `${healthy} of ${total} clusters healthy`}</div>
        </div>
        <svg width="60" height="60" viewBox="0 0 36 36" aria-hidden="true">
          <path stroke="rgba(var(--rgb-white), 0.1)" strokeWidth="3.5" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
          <path stroke="var(--color-emerald-500)" strokeDasharray={`${healthPct}, 100`} strokeWidth="3.5" strokeLinecap="round" fill="none" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
        </svg>
      </div>
    </div>
  );
}
