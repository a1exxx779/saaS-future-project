import { clusterHealth, type ClusterHealthFields } from './clusterHealth';

/** The fields of a cluster the fleet summary reads. */
export interface SummarisedCluster extends ClusterHealthFields {
  ready_nodes?: number | null;
  total_nodes?: number | null;
}

export type FleetBucket = 'critical' | 'warning' | 'healthy' | 'other';

/**
 * The one bucket a cluster counts in: its health (clusterHealth), except that a node not ready counts as critical, and
 * a cluster that is offline, or healthy without a ready node, counts as other.
 */
export function fleetBucket(c: SummarisedCluster): FleetBucket {
  const health = clusterHealth(c);
  const ready = c.ready_nodes || 0;
  const total = c.total_nodes || 0;
  if (health === 'offline') return 'other';
  if (health === 'critical' || (total > 0 && ready < total)) return 'critical';
  if (health === 'warning') return 'warning';
  if (c.overall_status === 'Healthy' && ready > 0) return 'healthy';
  return 'other';
}
