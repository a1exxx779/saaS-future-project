/** The fields of a cluster its health is read from. */
export interface ClusterHealthFields {
  overall_status?: string | null;
  problematic_pods_count?: number | null;
}

export type ClusterHealth = 'healthy' | 'warning' | 'critical' | 'offline';

/**
 * The health every view colours, filters and counts a cluster by. It is the status the cluster reported: the agent
 * says Critical from 4 failing pods. A failing pod is never shown as healthy, and a status that isn't one of the usual
 * ones (Unreachable) is critical.
 */
export function clusterHealth(cluster: ClusterHealthFields): ClusterHealth {
  switch (cluster.overall_status) {
    case 'Offline':
      return 'offline';
    case 'Warning':
      return 'warning';
    case 'Healthy':
    case null:
    case undefined:
    case '':
      return (cluster.problematic_pods_count || 0) > 0 ? 'warning' : 'healthy';
    default:
      return 'critical';
  }
}
