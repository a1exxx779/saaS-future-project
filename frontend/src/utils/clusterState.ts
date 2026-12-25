import { fleetBucket, type SummarisedCluster } from './fleetSummary';
import { formatDuration } from './incidents';
import type { ClusterHealth } from './clusterHealth';

/** The fields of a cluster the overview reads. */
export interface ReportingCluster extends SummarisedCluster {
  name: string;
  /** "2026-12-25 08:14:18 UTC", or words when the cluster hasn't reported ("Waiting for the first report"). */
  last_checked_at?: string | null;
  is_mock?: boolean | null;
}

/** When the cluster last reported, in milliseconds; null when it never did. */
export function lastReportAt(cluster: Pick<ReportingCluster, 'last_checked_at'>): number | null {
  const parts = /^(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d:\d\d)/.exec(cluster.last_checked_at || '');
  const time = parts ? Date.parse(`${parts[1]}T${parts[2]}Z`) : NaN;
  return Number.isNaN(time) ? null : time;
}

/** "5 min ago", "less than a minute ago". */
export function timeAgo(time: number, now = Date.now()): string {
  return now - time < 60_000 ? 'less than a minute ago' : `${formatDuration(now - time)} ago`;
}

/** A cluster's state on the overview, counted as in the fleet's figures: a node that isn't ready makes it critical. */
export function clusterState(cluster: ReportingCluster): { health: ClusterHealth; label: string } {
  switch (fleetBucket(cluster)) {
    case 'critical':
      return { health: 'critical', label: 'Critical' };
    case 'warning':
      return { health: 'warning', label: 'Warning' };
    case 'healthy':
      return { health: 'healthy', label: 'Healthy' };
    default:
      if (cluster.overall_status === 'Offline') return { health: 'offline', label: 'Offline' };
      return { health: 'offline', label: lastReportAt(cluster) === null ? 'No report yet' : 'No ready node' };
  }
}

/** How fresh the fleet's figures are, in one line. Demo clusters have no agent, so they don't count. */
export function describeFreshness(clusters: readonly ReportingCluster[], now = Date.now()): string {
  const real = clusters.filter((c) => !c.is_mock);
  if (real.length === 0) return clusters.length ? 'Demo data only: no real cluster is connected.' : '';
  const reported = real
    .map((c) => ({ name: c.name, time: lastReportAt(c) }))
    .filter((c): c is { name: string; time: number } => c.time !== null)
    .sort((a, b) => a.time - b.time);
  const waiting = real.length - reported.length;
  const silent = waiting ? `${waiting} ${waiting === 1 ? 'cluster hasn’t' : 'clusters haven’t'} reported yet.` : '';
  if (reported.length === 0) return silent;
  const oldest = reported[0];
  const fresh = now - oldest.time < 60_000
    ? (waiting ? 'The others reported in the last minute.' : `${real.length === 1 ? real[0].name : real.length === clusters.length ? 'All' : 'All real clusters'} reported in the last minute.`)
    : `Oldest report: ${oldest.name}, ${timeAgo(oldest.time, now)}.`;
  return [silent, fresh].filter(Boolean).join(' ');
}
