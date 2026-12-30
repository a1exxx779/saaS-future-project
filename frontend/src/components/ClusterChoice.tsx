import { useClusterLoad } from '../hooks/useClusterLoad';
import type { FleetCluster } from '../hooks/useClusters';
import { ClustersNotice } from './FleetListParts';

export interface ClusterChoiceProps {
  all: boolean;
  ids: string[];
  clusters: FleetCluster[];
  onChange: (change: { all_clusters?: boolean; cluster_ids?: string[] }) => void;
}

/** Which clusters something is for: all of them, or the ones that are ticked. */
export default function ClusterChoice({ all, ids, clusters, onChange }: ClusterChoiceProps) {
  const known = useClusterLoad().loaded || clusters.length > 0;
  return (
    <fieldset className="zq-fieldset">
      <legend>Clusters</legend>
      <label className="zq-check">
        <input type="checkbox" checked={all} onChange={(e) => onChange({ all_clusters: e.target.checked })} />
        <span>All clusters, including ones added later</span>
      </label>
      {!all && !known && <ClustersNotice />}
      {!all && known && clusters.length === 0 && <p className="zq-section-note">No clusters are connected yet.</p>}
      {!all && clusters.map(({ cluster_id: id, name }) => (
        <label key={id} className="zq-check">
          <input
            type="checkbox" checked={ids.includes(id)}
            onChange={() => onChange({ cluster_ids: ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id] })}
          />
          <span>{name || id}</span>
        </label>
      ))}
    </fieldset>
  );
}
