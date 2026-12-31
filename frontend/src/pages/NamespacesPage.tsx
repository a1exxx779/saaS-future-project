import type { ReactNode } from 'react';
import Bar from '../components/Bar';
import FleetTable, { InCluster } from '../components/FleetTable';
import type { Column } from '../components/FleetTable';
import { useFleetList } from '../hooks/useFleetList';
import { useSort } from '../hooks/useView';
import type { FleetNamespace } from '../types/api';
import { clusterState, whyEmpty } from '../utils/clusterState';
import { formatCores, formatMemory, isMeasured, NOT_MEASURED } from '../utils/usage';
import type { FleetListPageProps } from './NodesPage';

/** The columns to sort by, which an address may name. */
const SORTS = ['namespace', 'cluster', 'pods', 'cpu', 'cpu_requested', 'memory', 'memory_requested'];

export default function NamespacesPage({ clusters, searchQuery, setSearchQuery, setSelectedCluster }: FleetListPageProps) {
  const [sort, setSort] = useSort(SORTS, { key: 'namespace', desc: false });
  const list = useFleetList('namespaces', {
    clusterCount: clusters.length, pageSize: 50, search: searchQuery, sort: sort.key, order: sort.desc ? 'desc' : 'asc', pageParam: 'page',
  });
  const silent = new Set(clusters.filter((c) => clusterState(c).label === 'Offline').map((c) => c.cluster_id || c.id));
  /** Muted when the cluster stopped reporting, as it may no longer be true. */
  const figure = (ns: FleetNamespace, value: ReactNode) => (silent.has(ns.cluster_id) ? <span className="zq-inc-muted">{value}</span> : value);
  const used = (value: number | null | undefined, format: (value: number) => string) =>
    (isMeasured(value) ? format(Number(value)) : <span className="zq-inc-muted">{NOT_MEASURED}</span>);
  /** How much of what the namespace requested it uses: beside the column that says how much that is. */
  const share = (value: number | null | undefined, of: number) => isMeasured(value) && <Bar value={Number(value)} max={of} />;
  const requested = (value: number, format: (value: number) => string) => (value ? format(value) : 'None');

  const columns: Column<FleetNamespace>[] = [
    { key: 'namespace', title: 'Namespace', sort: 'asc', className: 'zq-cell-12', cell: (ns) => ns.namespace },
    { key: 'cluster', title: 'Cluster', sort: 'asc', className: 'zq-cell-8', cell: (ns) => <div><InCluster id={ns.cluster_id} name={ns.cluster_name} clusters={clusters} onOpen={setSelectedCluster} /></div> },
    {
      key: 'pods', title: 'Pods', sort: 'desc', more: true, cell: (ns) => (
        <div>
          {figure(ns, ns.pod_count)}
          {Boolean(ns.pods_without_requests) && <div className="zq-inc-muted">{ns.pods_without_requests} without requests</div>}
        </div>
      ),
    },
    { key: 'cpu', title: 'CPU used', sort: 'desc', className: 'zq-cell-6', cell: (ns, all) => <div>{figure(ns, used(ns.cpu_usage_cores, formatCores))}{all && share(ns.cpu_usage_cores, ns.cpu_request_cores)}</div> },
    { key: 'cpu_requested', title: 'CPU requested', sort: 'desc', more: true, className: 'zq-cell-6', cell: (ns) => figure(ns, requested(ns.cpu_request_cores, formatCores)) },
    { key: 'memory', title: 'Memory used', sort: 'desc', className: 'zq-cell-6', cell: (ns, all) => <div>{figure(ns, used(ns.memory_usage_mb, formatMemory))}{all && share(ns.memory_usage_mb, ns.memory_request_mb)}</div> },
    { key: 'memory_requested', title: 'Memory requested', sort: 'desc', more: true, className: 'zq-cell-6', cell: (ns) => figure(ns, requested(ns.memory_request_mb, formatMemory)) },
  ];

  return (
    <FleetTable
      title="Namespaces" name="namespaces" clusters={clusters} list={list} columns={columns}
      rowKey={(ns) => `${ns.cluster_id}/${ns.namespace}`} // a name can be used in several clusters
      sort={sort} onSort={setSort} search={list.search} onClearSearch={() => setSearchQuery('')} short
      empty={whyEmpty(clusters, 'Namespaces', 'No namespaces yet. They appear once a connected cluster’s agent reports.')}
    />
  );
}
