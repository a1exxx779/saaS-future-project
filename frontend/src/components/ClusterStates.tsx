import { Link } from 'react-router-dom';
import { useNow } from '../hooks/useNow';
import type { FleetCluster } from '../hooks/useClusters';
import { clusterState, describeFreshness, lastReportAt, timeAgo } from '../utils/clusterState';
import type { ClusterHealth } from '../utils/clusterHealth';
import { soundFx } from '../utils/audioFx';

const SHOWN = 12;
const WORST_FIRST: ClusterHealth[] = ['critical', 'offline', 'warning', 'healthy'];

export interface ClusterStatesProps {
  /** The clusters that match the search. */
  clusters: FleetCluster[];
  searchQuery: string;
  onOpenCluster: (cluster: FleetCluster) => void;
}

const plural = (count: number, one: string) => `${count} ${one}${count === 1 ? '' : 's'}`;

/** The clusters by name, the worst first, each with its state and the time of its last report. */
export default function ClusterStates({ clusters, searchQuery, onOpenCluster }: ClusterStatesProps) {
  const now = useNow();
  const sorted = clusters
    .map((cluster) => ({ cluster, ...clusterState(cluster) }))
    .sort((a, b) => WORST_FIRST.indexOf(a.health) - WORST_FIRST.indexOf(b.health));

  return (
    <section className="zq-page-card" aria-labelledby="clusters-title">
      <div className="zq-attn-head">
        <h2 id="clusters-title" className="zq-page-title">Clusters</h2>
        <p className="zq-section-note">{describeFreshness(clusters, now)}</p>
      </div>
      {clusters.length === 0 && <p className="zq-section-note">No cluster matches “{searchQuery.trim()}”.</p>}
      <ul className="zq-states">
        {sorted.slice(0, SHOWN).map(({ cluster, health, label }) => {
          const reportedAt = lastReportAt(cluster);
          const failing = cluster.problematic_pods_count || 0;
          return (
            <li key={cluster.cluster_id || cluster.id}>
              <button type="button" className="zq-state" onClick={() => { soundFx.playClick(); onOpenCluster(cluster); }}>
                <span className="zq-state-head">
                  <span className="zq-state-name">{cluster.name}</span>
                  <span className={`badge badge-${health}`}><span className={`pulse-dot ${health}`} aria-hidden="true" />{label}</span>
                </span>
                {label === 'No report yet'
                  ? <span className="zq-state-line">Nothing is known about it until its agent reports.</span>
                  : (
                    <span className="zq-state-line">
                      {cluster.ready_nodes} of {plural(cluster.total_nodes, 'node')} ready, {plural(cluster.total_pods, 'pod')}
                      {failing > 0 && `, ${failing} failing`}
                    </span>
                  )}
                {cluster.is_mock ? <span className="zq-state-time">Demo data</span>
                  : reportedAt !== null && <span className="zq-state-time">Reported {timeAgo(reportedAt, now)}</span>}
              </button>
            </li>
          );
        })}
      </ul>
      {clusters.length > SHOWN && (
        <p className="zq-section-note">The first {SHOWN}, the ones with problems first. <Link to="/clusters">All {clusters.length} clusters</Link></p>
      )}
    </section>
  );
}
