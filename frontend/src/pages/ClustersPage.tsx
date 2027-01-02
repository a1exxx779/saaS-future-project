import { useMemo } from 'react';
import { ArrowUpCircle, Plus } from 'lucide-react';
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
import { canConnectClusters, hasRole, LIMITED } from '../utils/roles';

const PAGE_SIZE = 50;
/** Every cluster that isn't healthy: one without data isn't known to be well. */
const PROBLEMS = 'problems';
const STATES: StateFilter[] = [
  { value: PROBLEMS, label: 'With problems', several: true, none: 'No cluster has a problem.' },
  { value: 'critical', label: 'Critical', health: 'critical', more: true },
  { value: 'warning', label: 'Warning', health: 'warning', more: true },
  { value: 'healthy', label: 'Healthy', health: 'healthy', more: true },
  { value: 'offline', label: 'No data', health: 'offline', more: true },
];
const isIn = (row: ClusterRow, state: string) => !state || (state === PROBLEMS ? row.health !== 'healthy' : row.health === state);
/** The state the address may name, and the columns to sort by. */
const SHOWN = { state: '' };
const ALLOWED = { state: STATES.map((s) => s.value) };
const SORTS = ['cluster', 'state', 'problem', 'failing', 'pods', 'nodes', 'provider', 'report', 'agent'];

export interface ClustersPageProps {
  /** Operators connect and fix clusters; viewers only look. One is removed in its own window, all of them in Settings, Your data. */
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
  triggerToast?: TriggerToast;
}

/** A figure of the last report: muted when the cluster stopped reporting, as it may no longer be true. */
const figure = (row: ClusterRow, value: number | string | null) =>
  (value === null || row.label === 'Offline' ? <span className="zq-inc-muted">{value ?? 'Not known'}</span> : value);

export default function ClustersPage({
  user, clusters, filteredClusters, loaded, loadError, onRetry, searchQuery, setSearchQuery, setSelectedCluster, setShowAddModal, triggerToast,
}: ClustersPageProps) {
  const now = useNow();
  const canManage = hasRole(user, 'operator');
  const canConnect = canConnectClusters(user);
  const limited = Boolean(user?.limited_to_clusters);
  const [{ state }, show] = useView(SHOWN, { allowed: ALLOWED });
  const [sort, setSort] = useSort(SORTS, { key: 'state', desc: false });
  const search = searchQuery.trim();

  const all = useMemo(() => filteredClusters.map(clusterRow), [filteredClusters]);
  const rows = useMemo(() => sortClusterRows(all.filter((r) => isIn(r, state)), sort.key, sort.desc), [all, state, sort]);
  const counts = Object.fromEntries(STATES.map((s) => [s.value, all.filter((r) => isIn(r, s.value)).length]));
  const page = useLocalPage(loaded || clusters.length > 0 ? rows : null, [search, state, sort.key, sort.desc].join('\n'), PAGE_SIZE, 'page');

  const open = (cluster: FleetCluster) => {
    soundFx.playOrbitPing();
    setSelectedCluster(cluster);
  };

  const columns: Column<ClusterRow>[] = [
    // Its button covers the row, so all of it opens the cluster; the row's other buttons stay above it.
    { key: 'cluster', title: 'Cluster', sort: 'asc', cell: (r) => <button type="button" className="zq-table-open zq-table-row" data-row aria-label={`Open ${r.name}`} onClick={() => open(r.cluster)}>{r.name}</button> },
    { key: 'state', title: 'State', sort: 'asc', cell: (r) => <StateBadge health={r.health}>{r.label}</StateBadge> },
    {
      key: 'problem', title: 'Problems', sort: 'asc', className: 'zq-table-wide', cell: (r, all) => (
        <div>
          {r.problem || <span className="zq-inc-muted">None reported</span>}{r.term && <>{' '}<span className="zq-attn-term">{r.term}</span></>}
          {r.detail && <div className="zq-inc-muted">{r.detail}</div>}
          {!all && r.update?.severity === 'critical' && <div className="zq-agent-update">Its agent can’t run fixes until it is updated</div>}
          {all && canManage && r.issue && <ClusterQuickFix key={`${r.issue.namespace}/${r.issue.pod_name}/${r.issue.status}`} cluster={r.cluster} issue={r.issue} triggerToast={triggerToast} />}
        </div>
      ),
    },
    { key: 'report', title: 'Last report', sort: 'asc', className: 'zq-cell-12', cell: (r) => (r.cluster.is_mock ? 'Demo data' : r.lastReport === null ? 'Never' : now - r.lastReport < 60_000 && !isOverdue(r.cluster) ? 'Just now' : reportedAgo(r.cluster, now)) },
    { key: 'failing', title: 'Failing', sort: 'desc', className: 'zq-cell-3', more: true, cell: (r) => figure(r, r.failing) },
    { key: 'pods', title: 'Pods', sort: 'desc', className: 'zq-cell-3', more: true, cell: (r) => figure(r, r.pods) },
    { key: 'nodes', title: 'Nodes ready', sort: 'desc', more: true, cell: (r) => figure(r, r.ready === null ? null : `${r.ready} of ${r.nodes}`) },
    { key: 'provider', title: 'Provider', sort: 'asc', more: true, cell: (r) => r.provider },
    {
      key: 'agent', title: 'Agent version', sort: 'asc', more: true, cell: (r) => (
        <div>
          {r.agent === 'none' ? 'None' : r.agent ? (
            <span className="zq-agent-version">v{r.agent}{r.update && <>{' '}<ArrowUpCircle size={14} aria-hidden="true" /></>}</span>
          ) : <span className="zq-inc-muted">Not known</span>}
          {r.update && <div className="zq-agent-update">{r.update.severity === 'critical' ? 'Update needed: can’t run fixes' : `Update to v${r.update.latest}`}</div>}
        </div>
      ),
    },
  ];

  return (
    <FleetTable
      title="Clusters" name="clusters" clusters={clusters} list={{ ...page, error: loadError, reload: onRetry }} columns={columns} rowKey={(r) => r.id}
      sort={sort} onSort={setSort} states={STATES} state={state} onState={(chosen) => show({ state: chosen })} counts={loaded || clusters.length > 0 ? counts : null}
      search={search} onClearSearch={() => setSearchQuery('')} who={limited ? LIMITED : undefined}
      empty={limited ? 'None of them is connected now.' : `No cluster is connected yet.${canConnect ? '' : ' An operator or admin of your organization can connect one.'}`}
      short
    >
      {canConnect && (
        <button type="button" className="btn btn-primary" onClick={() => { soundFx.playClick(); setShowAddModal(); }}><Plus size={16} aria-hidden="true" />Connect a cluster</button>
      )}
    </FleetTable>
  );
}
