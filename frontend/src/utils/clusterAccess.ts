import type { FleetCluster } from '../hooks/useClusters';

/** Which clusters a member may see, or an invite gives. */
export interface ClusterAccess {
  /** False: only those in `cluster_ids`. An older server doesn't say. */
  all_clusters?: boolean;
  cluster_ids?: string[];
}

export const CHOOSE_ONE = 'Choose at least one cluster, or let them see all clusters.';

/** "All", or the clusters by name. */
export function clustersText({ all_clusters: all, cluster_ids: ids = [] }: ClusterAccess, clusters: FleetCluster[]): string {
  if (all !== false) return 'All';
  return ids.map((id) => clusters.find((c) => (c.cluster_id || c.id) === id)?.name || id).join(', ') || 'None: the chosen ones were removed';
}

/** What the server takes: no clusters beside "all". */
export const clustersToSend = ({ all_clusters: all, cluster_ids: ids }: { all_clusters: boolean; cluster_ids: string[] }) =>
  ({ all_clusters: all, cluster_ids: all ? [] : ids });
