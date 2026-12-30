import { useMemo } from 'react';
import { ArrowUpCircle, Plus, Trash2 } from 'lucide-react';
import ClusterQuickFix from '../components/ClusterQuickFix';
import FleetTable from '../components/FleetTable';
import type { Column, StateFilter } from '../components/FleetTable';
import StateBadge from '../components/StateBadge';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalPage } from '../hooks/useFleetList';
import { useNow } from '../hooks/useNow';
import type { TriggerToast } from '../hooks/useToast';
import { useSort, useView } from '../hooks/useView';
import type { UserResponse } from '../types/api';
import { soundFx } from '../utils/audioFx';
import { clusterRow, sortClusterRows } from '../utils/clusterRows';
import type { ClusterRow } from '../utils/clusterRows';
import { isOverdue, reportedAgo } from '../utils/clusterState';
import { hasRole } from '../utils/roles';

const PAGE_SIZE = 50;
const STATES: StateFilter[] = [
  { value: 'critical', label: 'Critical', health: 'critical' },
  { value: 'warning', label: 'Warning', health: 'warning' },
  { value: 'healthy', label: 'Healthy', health: 'healthy' },
  { value: 'offline', label: 'No data', health: 'offline' },
];
/** The state the address may name, and the columns to sort by. */
const SHOWN = { state: '' };
const ALLOWED = { state: STATES.map((s) => s.value) };
const SORTS = ['cluster', 'state', 'problem', 'failing', 'pods', 'nodes', 'provider', 'report', 'agent'];

export interface ClustersPageProps {
  /** Operators connect, fix and remove clusters, admins also remove all at once; viewers only look. */
  user: UserResponse | null;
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
  user, clusters, filteredClusters, loaded, loadError, onRetry, searchQuery, setSearchQuery, setSelectedCluster, setShowAddModal,
  handleDeleteCluster, handleDeleteAllClusters, triggerToast,
}: ClustersPageProps) {
  const now = useNow();
  const canManage = hasRole(user, 'operator');
  const [{ state }, show] = useView(SHOWN, { allowed: ALLOWED });
  const [sort, setSort] = useSort(SORTS, { key: 'state', desc: false });
  const search = searchQuery.trim();

  const all = useMemo(() => filteredClusters.map(clusterRow), [filteredClusters]);
  const rows = useMemo(() => sortClusterRows(all.filter((r) => !state || r.health === state), sort.key, sort.desc), [all, state, sort]);
  const counts = Object.fromEntries(STATES.map((s) => [s.value, all.filter((r) => r.health === s.value).length]));
  const page = useLocalPage(loaded || clusters.length > 0 ? rows : null, [search, state, sort.key, sort.desc].join('\n'), PAGE_SIZE, 'page');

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
    { key: 'cluster', title: 'Cluster', sort: 'asc', cell: (r) => <button type="button" className="zq-table-open zq-table-row" data-row aria-label={`Open ${r.name}`} onClick={() => open(r.cluster)}>{r.name}</button> },
    { key: 'state', title: 'State', sort: 'asc', cell: (r) => <StateBadge health={r.health}>{r.label}</StateBadge> },
    {
      key: 'problem', title: 'Problem', sort: 'asc', className: 'zq-table-wide', cell: (r) => (
        <div>
          {r.problem || <span className="zq-inc-muted">None reported</span>}
          {r.issue && <div className="zq-inc-muted">{r.issue.namespace}/{r.issue.pod_name}</div>}
          {canManage && r.issue && <ClusterQuickFix key={`${r.issue.namespace}/${r.issue.pod_name}/${r.issue.status}`} cluster={r.cluster} issue={r.issue} triggerToast={triggerToast} />}
        </div>
      ),
    },
    { key: 'failing', title: 'Failing', sort: 'desc', className: 'zq-cell-3', cell: (r) => figure(r, r.failing) },
    { key: 'pods', title: 'Pods', sort: 'desc', className: 'zq-cell-3', cell: (r) => figure(r, r.pods) },
    { key: 'nodes', title: 'Nodes ready', sort: 'desc', cell: (r) => figure(r, r.ready === null ? null : `${r.ready} of ${r.nodes}`) },
    { key: 'provider', title: 'Provider', sort: 'asc', cell: (r) => r.provider },
    { key: 'report', title: 'Last report', sort: 'asc', cell: (r) => (r.cluster.is_mock ? 'Demo data' : r.lastReport === null ? 'Never' : now - r.lastReport < 60_000 && !isOverdue(r.cluster) ? 'Just now' : reportedAgo(r.cluster, now)) },
    {
      key: 'agent', title: 'Agent version', sort: 'asc', cell: (r) => (
        <div>
          {r.agent === 'none' ? 'None' : r.agent ? (
            <span className="zq-agent-version">v{r.agent}{r.update && <>{' '}<ArrowUpCircle size={14} aria-hidden="true" /></>}</span>
          ) : <span className="zq-inc-muted">Not known</span>}
          {r.update && <div className="zq-agent-update">{r.update.severity === 'critical' ? 'Update needed: can’t run fixes' : `Update to v${r.update.latest}`}</div>}
        </div>
      ),
    },
  ];
  if (canManage) {
    columns.push({
      key: 'remove', title: 'Remove', className: 'zq-cell-end', cell: (r) => (
        <button type="button" className="btn btn-secondary zq-btn-sm" aria-label={`Remove ${r.name}`} onClick={() => remove(r)}><Trash2 size={12} aria-hidden="true" /></button>
      ),
    });
  }

  return (
    <FleetTable
      title="Clusters" name="clusters" clusters={clusters} list={{ ...page, error: loadError, reload: onRetry }} columns={columns} rowKey={(r) => r.id}
      sort={sort} onSort={setSort} states={STATES} state={state} onState={(chosen) => show({ state: chosen })} counts={loaded || clusters.length > 0 ? counts : null}
      search={search} onClearSearch={() => setSearchQuery('')} empty={`No cluster is connected yet.${canManage ? '' : ' An operator or admin of your organization can connect one.'}`}
      short
      // Removes every cluster, also the ones a search hides: the button counts them all. It stands after them, away from the everyday buttons.
      below={hasRole(user, 'admin') && clusters.length > 0 && (
        <div className="zq-inc-actions">
          <button type="button" className="btn btn-secondary zq-table-remove" onClick={removeAll}><Trash2 size={13} aria-hidden="true" />Remove all ({clusters.length})</button>
        </div>
      )}
    >
      {canManage && (
        <button type="button" className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowAddModal(); }}><Plus size={16} aria-hidden="true" />Connect a cluster</button>
      )}
    </FleetTable>
  );
}
