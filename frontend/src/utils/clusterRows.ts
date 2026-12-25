import { isSilentAgent } from './attention';
import type { ClusterHealth } from './clusterHealth';
import { lastReportAt } from './clusterState';
import { mapCluster } from './fleetMap';
import type { MapCluster } from './fleetMap';
import type { FleetCluster } from '../hooks/useClusters';
import type { TopIssue } from '../types/api';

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

type Value = string | number | null;
const SORT_BY: Record<string, (row: ClusterRow) => Value> = {
  state: (r) => WORST_FIRST.indexOf(r.health),
  cluster: (r) => r.name,
  provider: (r) => r.provider || null,
  problem: (r) => r.problem || null,
  nodes: (r) => r.ready,
  pods: (r) => r.pods,
  failing: (r) => r.failing,
  report: (r) => r.lastReport,
};

const words = new Intl.Collator('en', { numeric: true, sensitivity: 'base' }); // node-2 before node-10
const compare = (a: Value, b: Value) => (typeof a === 'string' && typeof b === 'string' ? words.compare(a, b) : Number(a) - Number(b));

/** Sorted by one column, what isn't known last either way. Equal ones: the most failing pods first, then by name. */
export function sortClusterRows(rows: ClusterRow[], key: string, desc: boolean): ClusterRow[] {
  const value = SORT_BY[key] || SORT_BY.state;
  return [...rows].sort((a, b) => {
    const [x, y] = [value(a), value(b)];
    if ((x === null) !== (y === null)) return x === null ? 1 : -1;
    const order = x === null ? 0 : compare(x, y);
    return (desc ? -order : order) || (b.failing || 0) - (a.failing || 0) || words.compare(a.name, b.name);
  });
}
