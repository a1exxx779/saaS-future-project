import { describe, expect, it } from 'vitest';
import type { ClusterOverview, PodIssue } from '../types/api';
import { clusterContents, hasContents, mapCluster } from '../utils/fleetMap';

const cluster = (over: Partial<ClusterOverview> = {}): ClusterOverview => ({
  cluster_id: 'c1', name: 'shop', provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 2, ready_nodes: 2, total_pods: 10, problematic_pods_count: 0,
  last_checked_at: '2026-12-26 08:00:00 UTC', nodes: [], issues: [], namespaces: [], workloads: [], ...over,
});
const issue = (pod_name: string, over: Partial<PodIssue> = {}): PodIssue => ({ pod_name, namespace: 'shop', status: 'CrashLoopBackOff', restart_count: 3, ...over });
const node = (name: string, status: 'Ready' | 'NotReady' = 'Ready') => ({ name, status, role: 'worker' as const, kubelet_version: 'v1', cpu_capacity: '4', memory_capacity: '16Gi', container_runtime: '' });
const silent = issue('outbound-daemon', { namespace: 'zelqora-agent', status: 'HeartbeatLost' });

describe('a cluster on the map', () => {
  it.each([
    ['healthy', {}, 'healthy', 'Healthy', 0],
    ['failing pods', { overall_status: 'Warning', problematic_pods_count: 3 }, 'warning', '3 failing', 3],
    ['a node not ready', { ready_nodes: 1 }, 'critical', '1 node not ready', 0],
    ['two nodes not ready', { total_nodes: 3, ready_nodes: 1 }, 'critical', '2 nodes not ready', 0],
    ['stopped reporting', { overall_status: 'Offline', problematic_pods_count: 4 }, 'offline', 'Offline', 0],
    ['never reported', { total_nodes: 0, ready_nodes: 0, last_checked_at: 'Waiting for the first report' }, 'offline', 'No report yet', 0],
    ['can’t be reached', { overall_status: 'Unreachable', total_nodes: 0, ready_nodes: 0, problematic_pods_count: 1 }, 'critical', 'Unreachable', 0],
    ['a report that is late', { overall_status: 'Warning', problematic_pods_count: 1, top_issue: silent }, 'warning', 'Report overdue', 0],
    ['a status without a reason', { overall_status: 'Critical' }, 'critical', 'Critical', 0],
  ] as const)('%s', (_, over, health, note, failing) => {
    expect(mapCluster(cluster(over as Partial<ClusterOverview>))).toMatchObject({ id: 'c1', health, note, failing });
  });

  it('copes with what an old answer leaves out', () => {
    expect(mapCluster({ id: 'x', name: 'old' })).toEqual({ id: 'x', name: 'old', health: 'offline', label: 'No report yet', note: 'No report yet', nodes: 0, ready: 0, pods: 0, failing: 0 });
    expect(mapCluster({ name: 'none', overall_status: 'Warning', ready_nodes: 1, total_nodes: 1 })).toMatchObject({ id: '', failing: 0, note: 'Warning' });
  });
});

describe('what is inside a cluster', () => {
  it('puts a failing pod in its deployment, and on its node when the node was reported', () => {
    const contents = clusterContents(cluster({
      nodes: [node('n1'), node('n2', 'NotReady')],
      namespaces: [{ namespace: 'shop', pod_count: 6, cpu_request_cores: 0, memory_request_mb: 0 }],
      deployments: [{ name: 'web', namespace: 'shop', replicas: 4, ready_replicas: 1 }],
      issues: [
        issue('web-6d9f7c8b5-q2w4e', { node_name: 'n1' }),
        issue('odd-name', { owner_kind: 'Deployment', owner_name: 'web', node_name: 'gone' }),
      ],
    }));
    expect(contents.nodes.map((n) => [n.name, n.ready])).toEqual([['n1', true], ['n2', false]]);
    const [shop] = contents.namespaces;
    expect(shop).toMatchObject({ name: 'shop', pods: 6, failing: 2 });
    const [web, others] = shop.workloads;
    expect(web).toMatchObject({ name: 'web', pods: 4, waiting: 1, ready: 1, wanted: 4 });
    expect(web.failing.map((p) => [p.name, p.node])).toEqual([['web-6d9f7c8b5-q2w4e', 'n1'], ['odd-name', null]]);
    expect(others).toMatchObject({ name: '', pods: 2, failing: [] }); // 6 pods, 4 of them the deployment's
    expect(contents.failing).toHaveLength(2);
  });

  it('keeps the failing pods of other kinds of workloads apart', () => {
    const contents = clusterContents(cluster({
      deployments: [{ name: 'db', namespace: 'shop', replicas: 1, ready_replicas: 1 }],
      issues: [issue('db-0', { owner_kind: 'StatefulSet', owner_name: 'db' }), issue('alone', { owner_kind: '', namespace: '' }), issue('lost', { owner_kind: 'Deployment' })],
    }));
    const shop = contents.namespaces.find((n) => n.name === 'shop');
    expect(shop).toMatchObject({ pods: 3, failing: 2 });
    expect(shop?.workloads.map((w) => [w.name, w.pods, w.failing.length])).toEqual([['db', 1, 0], ['', 2, 2]]);
    expect(contents.namespaces.find((n) => n.name === 'default')).toMatchObject({ pods: 1, failing: 1 });
  });

  it('never makes up numbers that weren’t reported', () => {
    const contents = clusterContents(cluster({
      deployments: [{ name: 'web' }, { name: 'off', replicas: 0, ready_replicas: 0 }, { replicas: 3 }, { name: 'odd', replicas: '3', ready_replicas: null }],
      issues: [issue('web', { namespace: 'default' })],
    }));
    expect(contents.namespaces).toHaveLength(1);
    expect(contents.namespaces[0].workloads.map((w) => [w.name, w.pods, w.ready, w.wanted, w.waiting])).toEqual([['web', 1, null, null, 0], ['off', 0, 0, 0, 0], ['odd', 0, null, null, 0]]);
  });

  it('leaves out the entries that stand for the cluster, not for a pod', () => {
    const contents = clusterContents(cluster({ issues: [silent, issue('k8s-api-server', { namespace: 'kube-system', status: 'Unreachable' })] }));
    expect(contents).toMatchObject({ failing: [], namespaces: [] });
    expect(hasContents(contents)).toBe(false);
    expect(hasContents(clusterContents(cluster({ nodes: [node('n1')] })))).toBe(true);
  });

  it('reads an answer without lists', () => {
    expect(clusterContents({ cluster_id: 'x', name: 'x' } as ClusterOverview)).toEqual({ health: 'offline', nodes: [], namespaces: [], failing: [], others: [] });
  });
});
