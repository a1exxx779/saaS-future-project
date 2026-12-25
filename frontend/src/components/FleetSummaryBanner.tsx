import type { ReactNode } from 'react';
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
  const { total, healthy, warning, critical, other, healthPct } = summarizeFleet(clusters);
  const tone = total === 0 ? 'none' : healthPct >= 80 ? 'healthy' : healthPct >= 50 ? 'warning' : 'critical';
  const card = (page: SummaryPage, title: string, value: number, color = '', note?: ReactNode) => (
    <div className="stat-card" {...activatableProps(() => { soundFx.playClick(); onNavigate(page); })}>
      <div className="stat-title">{title}</div>
      <div className={`stat-value ${value ? color : ''}`}>{value}</div>
      {note && <div className="stat-note">{note}</div>}
    </div>
  );

  return (
    <div className="stats-banner">
      {/* Every cluster is counted: the ones in no other card are named here. */}
      {card('clusters', 'Clusters', total, 'is-total', other > 0 && `${other} without current data`)}
      {card('clusters', 'Healthy', healthy, 'is-healthy')}
      {card('incidents', 'Warning', warning, 'is-warning')}
      {card('incidents', 'Critical', critical, 'is-critical')}

      <div className="stat-card stat-card-health" {...activatableProps(() => { soundFx.playClick(); onNavigate('reports'); })}>
        <div>
          <div className="stat-title">Fleet health</div>
          <div className={`stat-value stat-value-sm is-${tone}`}>{total === 0 ? 'N/A' : `${healthPct}%`}</div>
          <div className="stat-note">{total === 0 ? 'No cluster connected' : `${healthy} of ${total} clusters healthy`}</div>
        </div>
        <svg className={`stat-ring is-${tone}`} width="60" height="60" viewBox="0 0 36 36" aria-hidden="true">
          <path className="stat-ring-track" d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
          <path strokeDasharray={`${healthPct}, 100`} d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831" />
        </svg>
      </div>
    </div>
  );
}
