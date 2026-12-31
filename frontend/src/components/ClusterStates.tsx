import { Link } from 'react-router-dom';
import { useNow } from '../hooks/useNow';
import type { FleetCluster } from '../hooks/useClusters';
import { idOf } from '../utils/attention';
import type { AttentionRow } from '../utils/attention';
import { clusterState, describeFreshness, reportedAgo } from '../utils/clusterState';
import type { ClusterHealth } from '../utils/clusterHealth';
import { soundFx } from '../utils/audioFx';
import { count } from '../utils/words';
import StateBadge from './StateBadge';

const SHOWN = 12;
const WORST_FIRST: ClusterHealth[] = ['critical', 'offline', 'warning', 'healthy'];
const LABELS: Record<ClusterHealth, string> = { critical: 'Critical', offline: 'No recent report', warning: 'Warning', healthy: 'Healthy' };

export interface ClusterStatesProps {
  /** The clusters that match the search. */
  clusters: FleetCluster[];
  /** What needs somebody; null while that isn't known. */
  rows: AttentionRow[] | null;
  searchQuery: string;
  onOpenCluster: (cluster: FleetCluster) => void;
}

/** A cluster as its tile shows it: as bad as the worst of what it reports and what is open for it. */
function tileOf(cluster: FleetCluster, all: AttentionRow[] | null, now: number) {
  const { health, label } = clusterState(cluster);
  const rows = (all || []).filter((row) => row.level && row.clusterId === idOf(cluster));
  const worst = WORST_FIRST.find((level) => level === health || rows.some((row) => row.level === level)) || health;
  const problems = Math.max(rows.filter((row) => !row.silent).length, all ? 0 : cluster.problematic_pods_count || 0);
  const reported = health === 'offline' || rows.some((row) => row.silent) ? reportedAgo(cluster, now) : null;
  return {
    cluster,
    health: worst,
    label: worst === health ? label : LABELS[worst],
    // Only what is out of the ordinary. The rest is on the Clusters page.
    notes: [
      cluster.is_mock && 'Demo data',
      problems > 0 && health !== 'offline' && count(problems, 'problem', 'problems'),
      reported && `Last report ${reported}`,
    ].filter(Boolean),
  };
}

/** One tile per cluster, the worst first: its name, its state, and what is out of the ordinary. */
export default function ClusterStates({ clusters, rows, searchQuery, onOpenCluster }: ClusterStatesProps) {
  const now = useNow();
  const tiles = clusters
    .map((cluster) => tileOf(cluster, rows, now))
    .sort((a, b) => WORST_FIRST.indexOf(a.health) - WORST_FIRST.indexOf(b.health));

  return (
    <section className="zq-page-card" aria-labelledby="clusters-title">
      <div className="zq-attn-head">
        <h2 id="clusters-title" className="zq-page-title">Clusters</h2>
        <p className="zq-section-note">{describeFreshness(clusters, now)}</p>
      </div>
      {clusters.length === 0 && <p className="zq-section-note">No cluster matches “{searchQuery.trim()}”.</p>}
      <ul className="zq-states">
        {tiles.slice(0, SHOWN).map(({ cluster, health, label, notes }) => (
          <li key={idOf(cluster)}>
            <button type="button" className="zq-state" onClick={() => { soundFx.playClick(); onOpenCluster(cluster); }}>
              <span className="zq-state-head">
                <span className="zq-state-name">{cluster.name}</span>
                <StateBadge health={health}>{label}</StateBadge>
              </span>
              {notes.length > 0 && <span className="zq-state-line">{notes.join(', ')}</span>}
            </button>
          </li>
        ))}
      </ul>
      {clusters.length > SHOWN && (
        <p className="zq-section-note">The first {SHOWN}, the ones with problems first. <Link to="/clusters">All {clusters.length} clusters</Link></p>
      )}
    </section>
  );
}
