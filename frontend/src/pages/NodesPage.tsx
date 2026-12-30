import { useState } from 'react';
import FleetTable, { InCluster } from '../components/FleetTable';
import type { Column, Sort, StateFilter } from '../components/FleetTable';
import StateBadge from '../components/StateBadge';
import type { FleetCluster } from '../hooks/useClusters';
import { useFleetList } from '../hooks/useFleetList';
import type { FleetNode } from '../types/api';
import { whyEmpty } from '../utils/clusterState';
import { formatMemory } from '../utils/usage';

const STATES: StateFilter[] = [
  { value: 'not_ready', label: 'Not ready', health: 'critical' },
  { value: 'ready', label: 'Ready', health: 'healthy' },
  { value: 'offline', label: 'Cluster offline', health: 'offline' },
];

export interface FleetListPageProps {
  clusters: FleetCluster[];
  /** The header's search box also searches here. */
  searchQuery: string;
  setSearchQuery: (query: string) => void;
  setSelectedCluster: (cluster: FleetCluster) => void;
}

function NodeState({ node }: { node: FleetNode }) {
  const word = node.status === 'Ready' ? 'Ready' : 'Not ready';
  if (node.state === 'offline') {
    return <div><StateBadge health="offline">Not known</StateBadge><div className="zq-inc-muted">{word} in the last report</div></div>;
  }
  return <StateBadge health={node.status === 'Ready' ? 'healthy' : 'critical'}>{word}</StateBadge>;
}

export default function NodesPage({ clusters, searchQuery, setSearchQuery, setSelectedCluster }: FleetListPageProps) {
  const [state, setState] = useState('');
  const [sort, setSort] = useState<Sort>({ key: 'state', desc: false });
  const list = useFleetList('nodes', {
    clusterCount: clusters.length, pageSize: 50, search: searchQuery, state, sort: sort.key, order: sort.desc ? 'desc' : 'asc',
  });

  const columns: Column<FleetNode>[] = [
    { key: 'node', title: 'Node', sort: 'asc', cell: (n) => n.name },
    { key: 'state', title: 'State', sort: 'asc', cell: (n) => <NodeState node={n} /> },
    { key: 'cluster', title: 'Cluster', sort: 'asc', cell: (n) => <div><InCluster id={n.cluster_id} name={n.cluster_name} clusters={clusters} onOpen={setSelectedCluster} /></div> },
    { key: 'role', title: 'Role', sort: 'asc', cell: (n) => n.role || 'Not reported' },
    { key: 'version', title: 'Kubernetes version', sort: 'asc', cell: (n) => n.kubelet_version || 'Not reported' },
    { key: 'cpu', title: 'CPU cores', sort: 'desc', cell: (n) => n.cpu_cores ?? 'Not reported' },
    { key: 'memory', title: 'Memory', sort: 'desc', cell: (n) => (n.memory_mb ? formatMemory(n.memory_mb) : 'Not reported') },
  ];

  return (
    <FleetTable
      title="Nodes" name="nodes" clusters={clusters} list={list} columns={columns} rowKey={(n, i) => `${n.cluster_id}/${n.name}/${i}`}
      sort={sort} onSort={setSort} states={STATES} state={state} onState={setState} counts={list.counts}
      search={list.search} onClearSearch={() => setSearchQuery('')}
      empty={whyEmpty(clusters, 'Nodes', 'No nodes yet. They appear once a connected cluster’s agent reports.')}
    />
  );
}
