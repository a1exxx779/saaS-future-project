import { useMemo, useState } from 'react';
import { Trash2 } from 'lucide-react';
import ClusterQuickFix from '../components/ClusterQuickFix';
import FleetTable from '../components/FleetTable';
import type { Column, Sort, StateFilter } from '../components/FleetTable';
import StateBadge from '../components/StateBadge';
import type { FleetCluster } from '../hooks/useClusters';
import { usePage } from '../hooks/useFleetList';
import { useNow } from '../hooks/useNow';
import type { TriggerToast } from '../hooks/useToast';
import { soundFx } from '../utils/audioFx';
import { clusterRow, sortClusterRows } from '../utils/clusterRows';
import type { ClusterRow } from '../utils/clusterRows';
import { timeAgo } from '../utils/clusterState';

const PAGE_SIZE = 50;
const STATES: StateFilter[] = [
  { value: 'critical', label: 'Critical', health: 'critical' },
  { value: 'warning', label: 'Warning', health: 'warning' },
  { value: 'healthy', label: 'Healthy', health: 'healthy' },
  { value: 'offline', label: 'No data', health: 'offline' },
];

export interface ClustersPageProps {
  /** All of them, and those that match the search. */
  clusters: FleetCluster[];
  filteredClusters: FleetCluster[];
  /** The clusters were loaded at least once. */
  loaded: boolean;
  loadError: string;
  onRetry: () => void;
  searchQuery: string;
  setSearchQuery: (query: string) => void;
  setSelectedCluster: (cluster: FleetCluster) => void;
  setShowAddModal: () => void;
  handleDeleteCluster: (clusterId: string) => void;
  handleDeleteAllClusters: () => void;
  triggerToast?: TriggerToast;
}

/** A figure of the last report: muted when the cluster stopped reporting, as it may no longer be true. */
const figure = (row: ClusterRow, value: number | string | null) =>
  (value === null || row.label === 'Offline' ? <span className="zq-inc-muted">{value ?? 'Not known'}</span> : value);

export default function ClustersPage({
  clusters, filteredClusters, loaded, loadError, onRetry, searchQuery, setSearchQuery, setSelectedCluster, setShowAddModal,
  handleDeleteCluster, handleDeleteAllClusters, triggerToast,
}: ClustersPageProps) {
  const now = useNow();
  const [state, setState] = useState('');
  const [sort, setSort] = useState<Sort>({ key: 'state', desc: false });
  const search = searchQuery.trim();
  const [wantedPage, setPage] = usePage([search, state, sort.key, sort.desc].join('\n'));

  const all = useMemo(() => filteredClusters.map(clusterRow), [filteredClusters]);
  const rows = useMemo(() => sortClusterRows(all.filter((r) => !state || r.health === state), sort.key, sort.desc), [all, state, sort]);
  const counts = Object.fromEntries(STATES.map((s) => [s.value, all.filter((r) => r.health === s.value).length]));
  const page = Math.min(wantedPage, Math.max(0, Math.ceil(rows.length / PAGE_SIZE) - 1)); // the last page may empty meanwhile
  const list = {
    items: loaded || clusters.length > 0 ? rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE) : null,
    total: rows.length, page, setPage, pageSize: PAGE_SIZE, error: loadError, reload: onRetry,
  };

  const open = (cluster: FleetCluster) => {
    soundFx.playOrbitPing();
    setSelectedCluster(cluster);
  };
  const remove = (row: ClusterRow) => {
    soundFx.playClick();
    if (window.confirm(`Disconnect and remove cluster '${row.name}'?`)) handleDeleteCluster(row.id);
  };
  const removeAll = () => {
    soundFx.playClick();
    const hidden = filteredClusters.length < clusters.length ? '\n\nThis includes the clusters your search hides.' : '';
    if (window.confirm(`Disconnect and remove all ${clusters.length} clusters from ZELQORA?${hidden}`)) handleDeleteAllClusters();
  };

  const columns: Column<ClusterRow>[] = [
    // Its button covers the row, so all of it opens the cluster; the row's other buttons stay above it.
    { key: 'cluster', title: 'Cluster', sort: 'asc', cell: (r) => <button type="button" className="zq-table-open zq-table-row" aria-label={`Open ${r.name}`} onClick={() => open(r.cluster)}>{r.name}</button> },
    { key: 'state', title: 'State', sort: 'asc', cell: (r) => <StateBadge health={r.health}>{r.label}</StateBadge> },
    {
      key: 'problem', title: 'Problem', sort: 'asc', className: 'zq-table-wide', cell: (r) => (
        <div>
          {r.problem || <span className="zq-inc-muted">None reported</span>}
          {r.issue && <div className="zq-inc-muted">{r.issue.namespace}/{r.issue.pod_name}</div>}
          {r.issue && <ClusterQuickFix key={`${r.issue.namespace}/${r.issue.pod_name}/${r.issue.status}`} cluster={r.cluster} issue={r.issue} triggerToast={triggerToast} />}
        </div>
      ),
    },
    { key: 'failing', title: 'Failing pods', sort: 'desc', cell: (r) => figure(r, r.failing) },
    { key: 'pods', title: 'Pods', sort: 'desc', cell: (r) => figure(r, r.pods) },
    { key: 'nodes', title: 'Nodes ready', sort: 'desc', cell: (r) => figure(r, r.ready === null ? null : `${r.ready} of ${r.nodes}`) },
    { key: 'provider', title: 'Provider', sort: 'asc', cell: (r) => r.provider },
    { key: 'report', title: 'Last report', sort: 'asc', cell: (r) => (r.cluster.is_mock ? 'Demo data' : r.lastReport === null ? 'Never' : now - r.lastReport < 60_000 ? 'Just now' : timeAgo(r.lastReport, now)) },
    {
      key: 'remove', title: 'Remove', cell: (r) => (
        <button type="button" className="btn btn-secondary zq-inc-btn-sm" aria-label={`Remove ${r.name}`} onClick={() => remove(r)}><Trash2 size={12} aria-hidden="true" /></button>
      ),
    },
  ];

  return (
    <FleetTable
      title="Clusters" name="clusters" clusters={clusters} list={list} columns={columns} rowKey={(r) => r.id}
      sort={sort} onSort={setSort} states={STATES} state={state} onState={setState} counts={loaded || clusters.length > 0 ? counts : null}
      search={search} onClearSearch={() => setSearchQuery('')} empty="No cluster is connected yet."
    >
      {/* Removes every cluster, also the ones a search hides: the button counts them all. */}
      {clusters.length > 0 && (
        <button type="button" className="btn btn-secondary zq-table-remove" onClick={removeAll}><Trash2 size={13} aria-hidden="true" />Remove all ({clusters.length})</button>
      )}
      <button type="button" className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowAddModal(); }}>+ Connect Cluster</button>
    </FleetTable>
  );
}
