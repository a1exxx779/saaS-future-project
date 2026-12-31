import { clusterState, isSilentAgent, lastReportAt } from './clusterState';
import { problemWords } from './problemWords';
import { describeAction } from './remediationStatus';
import type { FleetCluster } from '../hooks/useClusters';
import type { FleetFailingPod, Incident } from '../types/api';

/** A fix waiting for approval, as `GET /api/v1/remediations/approvals` lists it. */
export interface WaitingFix {
  action_id: string;
  cluster_id: string;
  cluster_name: string;
  action_type: string;
  namespace: string | null;
  pod_name: string | null;
  queued_at: string | null;
}

/** One thing that needs somebody. A failing pod, its open incident and the fix waiting for it are one problem. */
export interface AttentionRow {
  id: string;
  level: 'critical' | 'warning' | 'offline' | null;
  title: string;
  /** The Kubernetes term for it, when the title says it in other words. */
  term?: string;
  where: string;
  /** The cluster it is in. */
  clusterId: string;
  /** The cluster has no current report, so what goes wrong in it now isn't known. */
  silent?: boolean;
  /** A fix for it waits for approval. */
  fixWaiting: boolean;
  /** When it started (ISO), or null when that isn't known. */
  since: string | null;
  /** When the cluster last reported, for a cluster that stopped. */
  lastReport?: number;
  /** Who has the incident: an email, or "unassigned". Only for incidents. */
  owner?: string;
  /** The page it opens, or else the cluster. */
  to?: string;
  cluster?: FleetCluster;
}

export interface AttentionSources {
  incidents: Incident[];
  /** How many incidents are open: more than `incidents` holds in a large fleet. */
  openIncidents: number;
  fixes: WaitingFix[];
  failingPods: FleetFailingPod[];
  clusters: FleetCluster[];
}

export { isSilentAgent };

export const CRITICAL_PODS = ['CrashLoopBackOff', 'OOMKilled']; // as the server decides an incident's severity

/** A cluster reports every few seconds. After this long without a new report here, what is shown may no longer be true. */
const OLD_MS = 5 * 60_000;

type InPod = { cluster_id: string; namespace?: string | null; pod_name?: string | null };
const podKey = (x: InPod) => `${x.cluster_id}|${x.namespace || 'default'}|${x.pod_name || ''}`;
const whereOf = (x: InPod & { cluster_name: string }) =>
  (x.pod_name ? `${x.namespace || 'default'}/${x.pod_name} on ${x.cluster_name}` : `Whole cluster ${x.cluster_name}`);
export const idOf = (c: FleetCluster) => c.cluster_id || c.id || c.name;

/** What a cluster itself needs, besides its failing pods; null when they already say why it isn't healthy. */
function clusterRow(cluster: FleetCluster, explained: boolean, now: number): AttentionRow | null {
  const { health, label } = clusterState(cluster);
  const missing = (cluster.total_nodes || 0) - (cluster.ready_nodes || 0);
  const lastReport = lastReportAt(cluster) ?? undefined;
  const row = (title: string, level: AttentionRow['level'], more: Partial<AttentionRow> = {}): AttentionRow => ({
    id: `cluster-${idOf(cluster)}`, level, title, where: cluster.name, clusterId: idOf(cluster), fixWaiting: false, since: null, cluster, ...more,
  });
  if (label === 'Offline') return row('Stopped reporting', 'offline', { lastReport, silent: true });
  if (label === 'No report yet') return row('Hasn’t reported yet', 'offline', { silent: true });
  if (cluster.top_issue && isSilentAgent(cluster.top_issue)) return row('Report overdue', 'warning', { lastReport, silent: true });
  // The server marks a silent cluster itself. Here its word didn't arrive, for example because the live updates stopped.
  if (!cluster.is_mock && lastReport && now - lastReport > OLD_MS) return row('No recent report', 'offline', { lastReport, silent: true });
  if (label === 'No ready node') return row(label, 'offline');
  if (missing > 0) return row(`${missing} of ${cluster.total_nodes} nodes not ready`, 'critical');
  if (health === 'healthy' || explained) return null;
  const failing = cluster.problematic_pods_count || 0;
  return row(
    cluster.overall_status !== 'Healthy' && cluster.overall_status !== label ? cluster.overall_status // "Unreachable"
      : failing ? `${failing} ${failing === 1 ? 'failure' : 'failures'}` : `Reports ${label.toLowerCase()}`,
    health,
  );
}

const urgency = (row: AttentionRow) =>
  (row.fixWaiting ? 0 : row.level === 'critical' ? 1 : row.level === 'offline' ? 2 : 3);

/**
 * Everything that needs attention, one row per problem: fixes that wait for a decision first, then what is critical,
 * silent clusters and warnings. Every cluster that isn't healthy, or whose last report is old, has a row that says why, so
 * no rows means a healthy fleet.
 */
export function listAttention({ incidents, openIncidents, fixes, failingPods, clusters }: AttentionSources, now = Date.now()): AttentionRow[] {
  const waiting = new Map(fixes.map((fix) => [podKey(fix), fix]));
  const known = new Set<string>();
  const explained = new Set<string>();
  const rows: AttentionRow[] = [];

  for (const inc of incidents) {
    const key = podKey(inc);
    known.add(key);
    explained.add(inc.cluster_id);
    rows.push({
      id: inc.id,
      level: inc.severity === 'CRITICAL' ? 'critical' : 'warning',
      ...problemWords(inc.issue_type),
      where: whereOf(inc),
      clusterId: inc.cluster_id,
      fixWaiting: waiting.delete(key),
      since: inc.created_at,
      owner: inc.assigned_to,
      to: `/incidents?incident=${encodeURIComponent(inc.id)}`,
    });
  }
  for (const [key, fix] of waiting) {
    known.add(key);
    rows.push({
      id: fix.action_id, level: null, title: `Proposed fix: ${describeAction(fix.action_type)}`, where: whereOf(fix), clusterId: fix.cluster_id,
      fixWaiting: true, since: fix.queued_at, to: '/approvals',
    });
  }
  for (const pod of failingPods) {
    if (isSilentAgent(pod)) continue;
    explained.add(pod.cluster_id);
    // With only a part of the open incidents at hand, this pod's may be among the others.
    if (known.has(podKey(pod)) || incidents.length < openIncidents) continue;
    known.add(podKey(pod));
    rows.push({
      id: `pod-${podKey(pod)}`, level: CRITICAL_PODS.includes(pod.status) ? 'critical' : 'warning', ...problemWords(pod.status),
      where: whereOf(pod), clusterId: pod.cluster_id, fixWaiting: false, since: null, to: '/pods',
    });
  }
  for (const cluster of clusters) {
    const row = clusterRow(cluster, explained.has(idOf(cluster)), now);
    if (row) rows.push(row);
  }
  return rows.sort((a, b) => urgency(a) - urgency(b));
}
