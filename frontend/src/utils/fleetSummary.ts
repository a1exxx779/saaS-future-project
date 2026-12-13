/** The fields of a cluster the fleet summary reads. */
export interface SummarisedCluster {
  overall_status?: string | null;
  problematic_pods_count?: number | null;
  ready_nodes?: number | null;
  total_nodes?: number | null;
}

export type FleetBucket = 'critical' | 'warning' | 'healthy' | 'other';

export interface FleetSummary {
  total: number;
  critical: number;
  warning: number;
  healthy: number;
  /** Clusters in none of the three: offline, or with no ready node yet. */
  other: number;
  /** Healthy clusters as a whole percentage of the fleet; 0 for an empty fleet. */
  healthPct: number;
}

/**
 * The one bucket a cluster counts in, worst first: critical (critical status, more than 2 failing pods, or a node
 * not ready), then warning (warning status or any failing pod), then healthy (healthy status with a ready node).
 */
export function fleetBucket(c: SummarisedCluster): FleetBucket {
  const failing = c.problematic_pods_count || 0;
  const ready = c.ready_nodes || 0;
  const total = c.total_nodes || 0;
  if (c.overall_status === 'Critical' || failing > 2 || (total > 0 && ready < total)) return 'critical';
  if (c.overall_status === 'Warning' || failing > 0) return 'warning';
  if (c.overall_status === 'Healthy' && ready > 0) return 'healthy';
  return 'other';
}

/** Counts the fleet by bucket. Every cluster counts once, so the buckets add up to the total. */
export function summarizeFleet(clusters: readonly SummarisedCluster[]): FleetSummary {
  const summary: FleetSummary = { total: clusters.length, critical: 0, warning: 0, healthy: 0, other: 0, healthPct: 0 };
  for (const c of clusters) summary[fleetBucket(c)] += 1;
  summary.healthPct = summary.total === 0 ? 0 : Math.round((summary.healthy / summary.total) * 100);
  return summary;
}
