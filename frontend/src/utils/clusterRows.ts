import { isSilentAgent } from './attention';
import type { ClusterHealth } from './clusterHealth';
import { lastReportAt } from './clusterState';
import { mapCluster } from './fleetMap';
import type { MapCluster } from './fleetMap';
import type { FleetCluster } from '../hooks/useClusters';
import type { TopIssue } from '../types/api';
import { compareWords, sortRows } from './sortRows';
import type { SortValue } from './sortRows';

/** A cluster as its row shows it. Null: not known, as it never reported or stopped. */
export interface ClusterRow extends Pick<MapCluster, 'id' | 'name' | 'health' | 'label'> {
  cluster: FleetCluster;
  provider: string;
  ready: number | null;
  nodes: number | null;
  pods: number | null;
  failing: number | null;
  /** What is wrong, in a few words; empty when nothing is. */
  problem: string;
  /** The failing pod behind it, the one a fix is offered for. */
  issue: TopIssue | null;
  /** In milliseconds. */
  lastReport: number | null;
}

const WORST_FIRST: ClusterHealth[] = ['critical', 'offline', 'warning', 'healthy'];

export function clusterRow(cluster: FleetCluster): ClusterRow {
  const { id, name, health, label, note, nodes, ready, pods, failing } = mapCluster(cluster);
  const unknown = label === 'No report yet';
  const offline = label === 'Offline';
  const top = cluster.top_issue || null;
  // For a silent agent or an unreachable cluster the server puts an entry of its own there. It isn't a pod.
  const issue = top && failing > 0 && !isSilentAgent(top) && top.status !== 'Unreachable' ? top : null;
  const problem = unknown ? 'Waits for its first report' : offline ? 'Stopped reporting' : issue ? issue.status : note === 'Healthy' ? '' : note;
  return {
    id, name, health, label, cluster, problem, issue,
    provider: cluster.provider,
    ready: unknown ? null : ready,
    nodes: unknown ? null : nodes,
    pods: unknown ? null : pods,
    failing: unknown || offline ? null : failing,
    lastReport: cluster.is_mock ? null : lastReportAt(cluster),
  };
}

/** Whether a figure of the last report still holds: not when the cluster stopped reporting. */
export const isCurrent = (row: ClusterRow): boolean => row.label !== 'Offline' && row.label !== 'No report yet';

const SORT_BY: Record<string, (row: ClusterRow) => SortValue> = {
  state: (r) => WORST_FIRST.indexOf(r.health),
  cluster: (r) => r.name,
  provider: (r) => r.provider || null,
  problem: (r) => r.problem || null,
  nodes: (r) => r.ready,
  pods: (r) => r.pods,
  failing: (r) => r.failing,
  report: (r) => r.lastReport,
};

/** Sorted by one column, what isn't known last either way. Equal ones: the most failing pods first, then by name. */
export function sortClusterRows(rows: ClusterRow[], key: string, desc: boolean): ClusterRow[] {
  return sortRows(rows, SORT_BY[key] || SORT_BY.state, desc, (a, b) => (b.failing || 0) - (a.failing || 0) || compareWords(a.name, b.name));
}
