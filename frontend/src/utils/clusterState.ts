import { fleetBucket, type SummarisedCluster } from './fleetSummary';
import { formatDuration } from './incidents';
import type { ClusterHealth } from './clusterHealth';
import type { FleetFailingPod } from '../types/api';

type PodName = Pick<FleetFailingPod, 'namespace' | 'pod_name'>;

/** The fields of a cluster the overview reads. */
export interface ReportingCluster extends SummarisedCluster {
  name: string;
  /** "2026-12-25 08:14:18 UTC", or words when the cluster hasn't reported ("Waiting for the first report"). */
  last_checked_at?: string | null;
  is_mock?: boolean | null;
  /** The first failing pod, in the list of clusters. An opened cluster has them all in `issues` instead. */
  top_issue?: PodName | null;
  issues?: readonly PodName[];
}

type Reports = Pick<ReportingCluster, 'last_checked_at' | 'overall_status' | 'top_issue' | 'issues'>;

/** The entry the server adds to the failing pods of a cluster whose agent went silent. It isn't a pod. */
export const isSilentAgent = (pod: PodName) => pod.namespace === 'zelqora-agent' && pod.pod_name === 'outbound-daemon';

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

/** The server waited too long for the cluster's report: from 45 seconds it says so, from 90 the cluster is offline. */
export const isOverdue = ({ overall_status: status, top_issue: top, issues = [] }: Reports): boolean =>
  status === 'Offline' || Boolean(top && isSilentAgent(top)) || issues.some(isSilentAgent);

/** When the cluster last reported, or null when it never did. Beside "Report overdue" it never reads as just now. */
export function reportedAgo(cluster: Reports, now = Date.now()): string | null {
  const time = lastReportAt(cluster);
  if (time === null) return null;
  return isOverdue(cluster) && now - time < 60_000 ? 'about a minute ago' : timeAgo(time, now);
}

/** "about every 30 seconds", as measured from its reports; null when that isn't known. */
export function reportRhythm({ report_every_seconds: seconds, is_mock: demo }: { report_every_seconds?: number | null; is_mock?: boolean | null }): string | null {
  if (demo || !seconds || seconds < 0) return null;
  const rounded = Math.max(5, Math.round(seconds / 5) * 5);
  if (rounded === 60) return 'about every minute';
  return rounded < 120 ? `about every ${rounded} seconds` : `about every ${Math.round(seconds / 60)} minutes`;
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

/** Nothing is known about the cluster yet: it is neither well nor broken. */
export const neverReported = (cluster: ReportingCluster): boolean => clusterState(cluster).label === 'No report yet';

/** Why a fleet list has nothing in it. `nothing`: what that means once the clusters have reported. */
export function whyEmpty(clusters: readonly ReportingCluster[], what: string, nothing: string): string {
  if (clusters.length === 0) return 'No cluster is connected yet.';
  return clusters.every(neverReported) ? `No cluster has reported yet. ${what} appear here after the first report.` : nothing;
}

/** How fresh the fleet's figures are, in one line. Demo clusters have no agent, so they don't count. */
export function describeFreshness(clusters: readonly ReportingCluster[], now = Date.now()): string {
  const real = clusters.filter((c) => !c.is_mock);
  if (real.length === 0) return clusters.length ? 'Demo data only: none of these clusters is real.' : '';
  const reported = real
    .map((c) => ({ name: c.name, time: lastReportAt(c), overdue: isOverdue(c), ago: reportedAgo(c, now) }))
    .filter((c): c is { name: string; time: number; overdue: boolean; ago: string } => c.time !== null)
    .sort((a, b) => a.time - b.time);
  const waiting = real.length - reported.length;
  const silent = waiting ? `${waiting} ${waiting === 1 ? 'cluster hasn’t' : 'clusters haven’t'} reported yet.` : '';
  if (reported.length === 0) return silent;
  const oldest = reported[0];
  const fresh = now - oldest.time < 60_000 && !oldest.overdue
    ? (waiting ? 'The others reported in the last minute.' : `${real.length === 1 ? real[0].name : real.length === clusters.length ? 'All' : 'All real clusters'} reported in the last minute.`)
    : `Oldest report: ${oldest.name}, ${oldest.ago}.`;
  return [silent, fresh].filter(Boolean).join(' ');
}
