import { CRITICAL_PODS, isSilentAgent } from './attention';
import type { ClusterHealth } from './clusterHealth';
import { lastReportAt } from './clusterState';
import { mapCluster } from './fleetMap';
import type { MapCluster } from './fleetMap';
import type { FleetCluster } from '../hooks/useClusters';
import type { AgentUpdate, TopIssue } from '../types/api';
import { problemWords } from './problemWords';
import { compareWords, sortRows } from './sortRows';
import type { SortValue } from './sortRows';
import { count } from './words';

/** A cluster as its row shows it. Null: not known, as it never reported or stopped. */
export interface ClusterRow extends Pick<MapCluster, 'id' | 'name' | 'health' | 'label'> {
  cluster: FleetCluster;
  provider: string;
  ready: number | null;
  nodes: number | null;
  pods: number | null;
  failing: number | null;
  /** The worst that is known to be wrong, in plain words; empty when nothing is. */
  problem: string;
  /** The Kubernetes term for it, when the words are others. */
  term?: string;
  /** Where that is, and what else is wrong; empty when there is nothing to add. */
  detail: string;
  /** The failing pod behind it, the one a fix is offered for. */
  issue: TopIssue | null;
  /** In milliseconds. */
  lastReport: number | null;
  /** The agent's version, without the v. 'none': a demo, or read with a kubeconfig. Null: not known yet. */
  agent: string | null;
  /** The newer version, when there is one. */
  update: AgentUpdate | null;
}

const WORST_FIRST: ClusterHealth[] = ['critical', 'offline', 'warning', 'healthy'];

/** What is wrong, the worst first. The server's `top_issue` is the failing pod a fix is offered for, which may be a milder one. */
function problemOf(cluster: FleetCluster, { health, label, note, nodes, ready, failing }: MapCluster, issue: TopIssue | null): Pick<ClusterRow, 'problem' | 'term' | 'detail'> {
  if (label === 'No report yet') return { problem: 'Waits for its first report', detail: '' };
  if (label === 'Offline') return { problem: 'Stopped reporting', detail: '' };
  if (health === 'offline') return { problem: note, detail: '' };
  const down = ready < nodes ? `${nodes - ready} of ${nodes} nodes not ready` : '';
  if (note === 'Unreachable' || note === 'Report overdue') return { problem: note, detail: down };
  if (!failing) return { problem: down || (note === 'Healthy' ? '' : note), detail: '' };
  const worst = (issue && cluster.worst_issue) || issue;
  const failures = count(failing, 'failure', 'failures');
  if (!worst) return { problem: down || failures, detail: down && `Also ${failures}` };
  if (down && !CRITICAL_PODS.includes(worst.status)) return { problem: down, detail: `Also ${failures}` };
  const { title: problem, term } = problemWords(worst.status);
  return { problem, term, detail: [`${worst.namespace}/${worst.pod_name}${failing > 1 ? `, and ${failing - 1} more` : ''}`, down].filter(Boolean).join('. ') };
}

export function clusterRow(cluster: FleetCluster): ClusterRow {
  const mapped = mapCluster(cluster);
  const { id, name, health, label, nodes, ready, pods, failing } = mapped;
  const unknown = label === 'No report yet';
  const offline = label === 'Offline';
  const top = cluster.top_issue || null;
  // For a silent agent or an unreachable cluster the server puts an entry of its own there. It isn't a pod.
  const issue = top && failing > 0 && !isSilentAgent(top) && top.status !== 'Unreachable' ? top : null;
  return {
    id, name, health, label, cluster, issue, ...problemOf(cluster, mapped, issue),
    provider: cluster.provider,
    ready: unknown ? null : ready,
    nodes: unknown ? null : nodes,
    pods: unknown ? null : pods,
    failing: unknown || offline ? null : failing,
    lastReport: cluster.is_mock ? null : lastReportAt(cluster),
    agent: cluster.is_mock || cluster.connection_mode === 'direct' ? 'none' : unknown ? null : cluster.agent_version?.replace(/^v/, '') || null,
    update: cluster.agent_update?.state === 'outdated' ? cluster.agent_update : null,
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
  agent: (r) => (r.agent === 'none' ? null : r.agent), // 1.9.0 before 1.24.0: the oldest first
};

/** Sorted by one column, what isn't known last either way. Equal ones: the most failing pods first, then by name. */
export function sortClusterRows(rows: ClusterRow[], key: string, desc: boolean): ClusterRow[] {
  return sortRows(rows, SORT_BY[key] || SORT_BY.state, desc, (a, b) => (b.failing || 0) - (a.failing || 0) || compareWords(a.name, b.name));
}
