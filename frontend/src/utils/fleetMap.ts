import { isSilentAgent } from './attention';
import type { ClusterHealth } from './clusterHealth';
import { clusterState, type ReportingCluster } from './clusterState';
import { inferDeploymentName } from './deploymentName';
import type { ClusterOverview, PodIssue, TopIssue } from '../types/api';
import { otherKind } from './problemKind';

/** One cluster as the 3D view and its list show it. */
export interface MapCluster {
  id: string;
  name: string;
  health: ClusterHealth;
  /** "Critical", "Offline", "No report yet": the same words as on the Overview. */
  label: string;
  /** What is wrong, short enough to stand beside the name; the label when nothing is. */
  note: string;
  nodes: number;
  ready: number;
  pods: number;
  failing: number;
}

export interface MapPod {
  name: string;
  namespace: string;
  status: string;
  restarts: number;
  /** Null when the pod isn't placed on a node yet, or its node wasn't reported. */
  node: string | null;
}

export interface MapWorkload {
  /** The deployment's name; empty for the namespace's pods that belong to none of the reported deployments. */
  name: string;
  pods: number;
  /** Copies that aren't ready without being reported as failing: starting, for example. */
  waiting: number;
  /** Copies ready and wanted; null when not reported. */
  ready: number | null;
  wanted: number | null;
  failing: MapPod[];
}

export interface MapNamespace {
  name: string;
  pods: number;
  failing: number;
  workloads: MapWorkload[];
}

export interface MapNode {
  name: string;
  role: string;
  status: string;
  ready: boolean;
  cpu: string;
  memory: string;
}

/** What is inside one cluster, from its last report. */
export interface ClusterContents {
  health: ClusterHealth;
  nodes: MapNode[];
  namespaces: MapNamespace[];
  failing: MapPod[];
  /** What fails and isn't a pod, so it isn't drawn: a job, a volume. */
  others: { name: string; namespace: string; status: string; kind: string }[];
}

type MappedCluster = ReportingCluster & {
  cluster_id?: string;
  id?: string;
  total_pods?: number | null;
  top_issue?: TopIssue | null;
};

const count = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`;

export function mapCluster(cluster: MappedCluster): MapCluster {
  const { health, label } = clusterState(cluster);
  const nodes = cluster.total_nodes || 0;
  const ready = cluster.ready_nodes || 0;
  // For these the server counts an entry of its own as a failing pod. It isn't one.
  const overdue = Boolean(cluster.top_issue && isSilentAgent(cluster.top_issue));
  const unreachable = cluster.overall_status === 'Unreachable';
  const failing = health === 'offline' || overdue || unreachable ? 0 : cluster.problematic_pods_count || 0;
  let note = label;
  if (unreachable) note = 'Unreachable';
  else if (health !== 'offline') {
    if (failing) note = `${failing} failing`;
    else if (overdue) note = 'Report overdue';
    else if (ready < nodes) note = `${count(nodes - ready, 'node')} not ready`;
  }
  return { id: cluster.cluster_id || cluster.id || '', name: cluster.name, health, label, note, nodes, ready, pods: cluster.total_pods || 0, failing };
}

const isPlaceholder = (issue: PodIssue) => isSilentAgent(issue) || issue.status === 'Unreachable';
const wholeNumber = (value: unknown): number | null => (typeof value === 'number' && Number.isFinite(value) ? Math.max(0, Math.round(value)) : null);

/** The deployment a failing pod belongs to: as reported, or read from the pod's name for agents that don't report it. */
function deploymentOf(issue: PodIssue): string {
  if (typeof issue.owner_kind === 'string') return issue.owner_kind === 'Deployment' ? issue.owner_name || '' : '';
  return inferDeploymentName(issue.pod_name);
}

export function clusterContents(cluster: ClusterOverview): ClusterContents {
  const nodes = (cluster.nodes || []).map((n) => ({
    name: n.name, role: n.role, status: n.status, ready: n.status === 'Ready', cpu: n.cpu_capacity, memory: n.memory_capacity,
  }));
  const known = new Set(nodes.map((n) => n.name));
  const byNamespace = new Map<string, { pods: number | null; workloads: MapWorkload[]; failing: MapPod[] }>();
  const space = (name: string) => {
    let entry = byNamespace.get(name);
    if (!entry) byNamespace.set(name, entry = { pods: null, workloads: [], failing: [] });
    return entry;
  };
  for (const n of cluster.namespaces || []) space(n.namespace).pods = n.pod_count;

  const workloads = new Map<string, MapWorkload>();
  for (const d of cluster.deployments || []) {
    const name = typeof d.name === 'string' ? d.name : '';
    if (!name) continue;
    const namespace = typeof d.namespace === 'string' && d.namespace ? d.namespace : 'default';
    const wanted = wholeNumber(d.replicas);
    const workload: MapWorkload = { name, pods: wanted || 0, waiting: 0, ready: wholeNumber(d.ready_replicas), wanted, failing: [] };
    workloads.set(`${namespace}/${name}`, workload);
    space(namespace).workloads.push(workload);
  }

  const failing: MapPod[] = [];
  const others: ClusterContents['others'] = [];
  for (const issue of cluster.issues || []) {
    if (isPlaceholder(issue)) continue;
    const namespace = issue.namespace || 'default';
    const kind = otherKind(issue.status);
    if (kind) {
      others.push({ name: issue.pod_name, namespace, status: issue.status, kind });
      continue;
    }
    const node = issue.node_name && known.has(issue.node_name) ? issue.node_name : null;
    const pod: MapPod = { name: issue.pod_name, namespace, status: issue.status, restarts: issue.restart_count || 0, node };
    failing.push(pod);
    (workloads.get(`${namespace}/${deploymentOf(issue)}`) || space(namespace)).failing.push(pod);
  }

  const namespaces = [...byNamespace].map(([name, { pods, workloads: own, failing: others }]) => {
    for (const w of own) {
      w.pods = Math.max(w.pods, w.failing.length);
      if (w.ready !== null) w.waiting = Math.max(0, w.pods - w.ready - w.failing.length);
    }
    const inDeployments = own.reduce((sum, w) => sum + w.pods, 0);
    const rest = Math.max((pods ?? 0) - inDeployments, others.length);
    const all = rest ? [...own, { name: '', pods: rest, waiting: 0, ready: null, wanted: null, failing: others }] : own;
    return {
      name,
      pods: pods ?? inDeployments + rest,
      failing: all.reduce((sum, w) => sum + w.failing.length, 0),
      workloads: all.filter((w) => w.pods > 0 || w.name),
    };
  });
  return { health: clusterState(cluster).health, nodes, namespaces, failing, others };
}

/** Whether there is anything to draw or list: not for a cluster that never reported. */
export const hasContents = (contents: ClusterContents) => contents.nodes.length > 0 || contents.namespaces.length > 0;
