import type { ReactNode } from 'react';
import { CopyButton } from '../components/CopyValue';
import FleetTable, { InCluster } from '../components/FleetTable';
import type { Column, StateFilter } from '../components/FleetTable';
import StateBadge from '../components/StateBadge';
import { useFleetList } from '../hooks/useFleetList';
import { useSort, useView } from '../hooks/useView';
import type { FleetFailingPod } from '../types/api';
import { isSilentAgent } from '../utils/attention';
import { neverReported, whyEmpty } from '../utils/clusterState';
import { describeCommand, otherKind } from '../utils/problemKind';
import { problemWords } from '../utils/problemWords';
import type { FleetListPageProps } from './NodesPage';

const STATES: StateFilter[] = [
  { value: 'critical', label: 'Critical', health: 'critical' },
  { value: 'warning', label: 'Warning', health: 'warning' },
  { value: 'offline', label: 'Cluster offline', health: 'offline' },
];
/** The state the address may name, and the columns to sort by. */
const SHOWN = { state: '' };
const ALLOWED = { state: STATES.map((s) => s.value) };
const SORTS = ['pod', 'state', 'cluster', 'namespace', 'node', 'restarts'];

/** What the server's own entry for a cluster it hears nothing from says; empty for a pod. */
const notAPod = (p: FleetFailingPod) => {
  if (isSilentAgent(p)) return p.status === 'Offline' ? 'The cluster stopped reporting' : 'The cluster’s report is overdue';
  return p.status === 'Unreachable' ? 'The cluster can’t be reached' : '';
};

/** What is wrong in plain words, with the Kubernetes term and its last exit or reason where they say more. */
function Problem({ pod }: { pod: FleetFailingPod }) {
  const { title, term } = problemWords(pod.status);
  const more = [term, pod.last_reason !== pod.status && pod.last_reason].filter(Boolean).join(', ');
  return <><div>{title}</div>{more && <div className="zq-inc-muted">{more}</div>}</>;
}

export default function PodsPage({ clusters, searchQuery, setSearchQuery, setSelectedCluster }: FleetListPageProps) {
  const [{ state }, show] = useView(SHOWN, { allowed: ALLOWED });
  const [sort, setSort] = useSort(SORTS, { key: 'state', desc: false });
  const list = useFleetList('failing-pods', {
    clusterCount: clusters.length, pageSize: 50, search: searchQuery, state, sort: sort.key, order: sort.desc ? 'desc' : 'asc', pageParam: 'page',
  });

  const known = (cell: (p: FleetFailingPod) => ReactNode) => (p: FleetFailingPod) => (notAPod(p) ? null : cell(p));
  const ofPod = (cell: (p: FleetFailingPod) => ReactNode) => known((p) => (otherKind(p.status) ? null : cell(p)));
  const columns: Column<FleetFailingPod>[] = [
    { key: 'pod', title: 'Name', sort: 'asc', className: 'zq-cell-12', cell: (p) => notAPod(p) || <div>{p.pod_name}{otherKind(p.status) && <div className="zq-inc-muted">{otherKind(p.status)}</div>}</div> },
    {
      key: 'state', title: 'State', sort: 'asc', className: 'zq-cell-12', cell: (p) => (notAPod(p) ? <StateBadge health="offline">No data</StateBadge> : (
        <div>
          <StateBadge health={p.state || 'warning'}>{p.state === 'critical' ? 'Critical' : p.state === 'offline' ? 'No data' : 'Warning'}</StateBadge>
          <Problem pod={p} />
        </div>
      )),
    },
    { key: 'cluster', title: 'Cluster', sort: 'asc', className: 'zq-cell-8', cell: (p) => <div><InCluster id={p.cluster_id} name={p.cluster_name} clusters={clusters} onOpen={setSelectedCluster} /></div> },
    { key: 'namespace', title: 'Namespace', sort: 'asc', cell: known((p) => p.namespace) },
    { key: 'node', title: 'Node', sort: 'asc', className: 'zq-cell-8', more: true, cell: ofPod((p) => p.node_name || 'Not known') },
    { key: 'restarts', title: 'Restarts', sort: 'desc', more: true, cell: ofPod((p) => p.restart_count ?? 0) },
    {
      key: 'command', title: 'Look into it', className: 'zq-cell-12', more: true, cell: known((p) => (
        <CopyButton label={`the command for ${p.pod_name}`} value={describeCommand(p)} text="kubectl describe" className="zq-btn-sm zq-table-fix" />
      )),
    },
  ];

  return (
    <FleetTable
      title="What is failing" name="failures" clusters={clusters} list={list} columns={columns}
      rowKey={(p, i) => `${p.cluster_id}/${p.namespace}/${p.pod_name}/${i}`}
      sort={sort} onSort={setSort} states={STATES} state={state} onState={(chosen) => show({ state: chosen })} counts={list.counts}
      search={list.search} onClearSearch={() => setSearchQuery('')} short
      empty={whyEmpty(clusters, 'Failures', clusters.some(neverReported) ? 'Nothing is failing in the clusters that have reported.' : 'Nothing is failing in any connected cluster.')}
    />
  );
}
