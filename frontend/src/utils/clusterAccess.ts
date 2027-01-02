import type { FleetCluster } from '../hooks/useClusters';

/** Which clusters a member may see, or an invite or a team gives. */
export interface ClusterAccess {
  /** False: only those in `cluster_ids`. An older server doesn't say. */
  all_clusters?: boolean;
  cluster_ids?: string[];
  /** An operator who may change only these, and look at the others. Null: no difference. */
  operator_cluster_ids?: string[] | null;
}

export const CHOOSE_ONE = 'Choose at least one cluster, or let them see all clusters.';

const namesOf = (ids: string[], clusters: FleetCluster[]) => ids.map((id) => clusters.find((c) => (c.cluster_id || c.id) === id)?.name || id).join(', ');

/** "All", or the clusters by name. */
export function clustersText({ all_clusters: all, cluster_ids: ids = [], operator_cluster_ids: changes }: ClusterAccess, clusters: FleetCluster[]): string {
  const sees = all !== false ? 'All' : namesOf(ids, clusters) || 'None';
  return changes ? `${sees}. Operator of: ${namesOf(changes, clusters) || 'none'}` : sees;
}

/** What the server takes: no clusters beside "all". */
export const clustersToSend = ({ all_clusters: all, cluster_ids: ids }: { all_clusters: boolean; cluster_ids: string[] }) =>
  ({ all_clusters: all, cluster_ids: all ? [] : ids });
