import { useMemo } from 'react';
import { RefreshCw } from 'lucide-react';
import FleetTable, { InCluster } from '../components/FleetTable';
import type { Column } from '../components/FleetTable';
import HealthMatrix from '../components/HealthMatrix';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalPage } from '../hooks/useFleetList';
import { useNow } from '../hooks/useNow';
import { useSort, useView } from '../hooks/useView';
import { useWorkloadChanges } from '../hooks/useWorkloadChanges';
import type { WorkloadChange } from '../types/api';
import { clusterRow, isCurrent, sortClusterRows } from '../utils/clusterRows';
import type { ClusterRow } from '../utils/clusterRows';
import { lastReportAt, neverReported, reportedAgo } from '../utils/clusterState';
import { formatTime } from '../utils/incidents';
import { compareWords } from '../utils/sortRows';
import { changeKind, sortChanges } from '../utils/workloadChanges';

export interface ResourcesPageProps {
  clusters: FleetCluster[];
  /** The clusters were loaded at least once. */
  loaded: boolean;
  loadError: string;
  onRetry: () => void;
  setSelectedCluster: (cluster: FleetCluster) => void;
}

/** What an address may say: the columns to sort by, and the cluster whose changes are listed. */
const SIZE_SORTS = ['cluster', 'nodes', 'pods'];
const CHANGE_SORTS = ['workload', 'namespace', 'kind', 'when'];
const CHANGES_IN = { in: '' };

const idOf = (cluster?: FleetCluster) => cluster?.cluster_id || cluster?.id || '';

function ClusterSizes({ clusters, loaded, loadError, onRetry, setSelectedCluster }: ResourcesPageProps) {
  const [sort, setSort] = useSort(SIZE_SORTS, { key: 'pods', desc: true });
  const rows = useMemo(() => sortClusterRows(clusters.map(clusterRow), sort.key, sort.desc), [clusters, sort]);
  const page = useLocalPage(loaded || clusters.length > 0 ? rows : null, `${sort.key} ${sort.desc}`, 5, 'page');
  const muted = (row: ClusterRow, value: string) => (isCurrent(row) ? value : <span className="zq-inc-muted">{value}</span>);
  const columns: Column<ClusterRow>[] = [
    { key: 'cluster', title: 'Cluster', sort: 'asc', cell: (r) => <InCluster id={r.id} name={r.name} clusters={clusters} onOpen={setSelectedCluster} /> },
    { key: 'nodes', title: 'Nodes ready', sort: 'desc', cell: (r) => muted(r, r.ready === null ? 'Not known' : `${r.ready} of ${r.nodes}`) },
    { key: 'pods', title: 'Pods', sort: 'desc', cell: (r) => muted(r, r.pods === null ? 'Not known' : String(r.pods)) },
  ];
  return (
    <FleetTable
      title="Nodes and pods per cluster" name="clusters" clusters={clusters} list={{ ...page, error: loadError, reload: onRetry }} columns={columns}
      rowKey={(r) => r.id} sort={sort} onSort={setSort} empty="No cluster is connected yet." expected={4}
    />
  );
}

/** Whether the cluster's agent reports, or did, and when. */
function reported(cluster: FleetCluster, now: number): string {
  if (cluster.is_mock) return 'This is a demo cluster: no agent reports its changes.';
  const last = reportedAgo(cluster, now);
  return last ? `Last report: ${last}.` : `${cluster.name} hasn’t reported yet.`;
}

function Changes({ clusters }: Pick<ResourcesPageProps, 'clusters'>) {
  const now = useNow();
  const [{ in: chosen }, choose] = useView(CHANGES_IN, { resets: 'changes_page' });
  const byName = useMemo(() => [...clusters].sort((a, b) => compareWords(a.name, b.name)), [clusters]);
  // Until one is chosen: the first that can have changes.
  const cluster = byName.find((c) => idOf(c) === chosen) || byName.find((c) => !c.is_mock && lastReportAt(c) !== null) || byName[0];
  const id = idOf(cluster);
  const { items, error, loading, reload } = useWorkloadChanges(id, cluster?.last_checked_at);
  const [sort, setSort] = useSort(CHANGE_SORTS, { key: 'when', desc: true }, 'changes_sort', 'changes_page');
  const rows = useMemo(() => items && sortChanges(items, sort.key, sort.desc), [items, sort]);
  const page = useLocalPage(rows, `${id} ${sort.key} ${sort.desc}`, 50, 'changes_page');

  const columns: Column<WorkloadChange>[] = [
    { key: 'workload', title: 'Workload', sort: 'asc', cell: (c) => c.pod_name || 'Not recorded' },
    { key: 'namespace', title: 'Namespace', sort: 'asc', cell: (c) => c.namespace || 'Not recorded' },
    { key: 'kind', title: 'What changed', sort: 'asc', cell: changeKind },
    { key: 'before', title: 'Before', more: true, cell: (c) => c.previous_value || <span className="zq-inc-muted">Not recorded</span> },
    { key: 'after', title: 'After', more: true, cell: (c) => c.new_value || c.diff },
    { key: 'when', title: 'When', sort: 'desc', cell: (c) => formatTime(c.ts) },
  ];
  return (
    <FleetTable
      title="Recent changes to workloads" name="changes" clusters={clusters} list={{ ...page, error, reload }} columns={columns}
      note={`${cluster ? reported(cluster, now) : ''} New images, rollouts, ConfigMaps and pod settings, found by comparing each report with the one before. The latest 50.`.trim()}
      rowKey={(c) => c.id} sort={sort} onSort={setSort}
      empty={!cluster ? 'No cluster is connected yet.' : neverReported(cluster) ? `Nothing is known about ${cluster.name} until its first report.` : `No changes recorded for ${cluster.name} yet.`}
    >
      {cluster && (
        <div className="zq-table-pick">
          <select aria-label="Cluster" className="form-input" value={id} onChange={(e) => choose({ in: e.target.value })}>
            {byName.map((c) => <option key={idOf(c)} value={idOf(c)}>{c.name}</option>)}
          </select>
          <button type="button" className="btn btn-secondary" onClick={reload} disabled={loading}><RefreshCw size={14} aria-hidden="true" />Refresh</button>
        </div>
      )}
    </FleetTable>
  );
}

export default function ResourcesPage(props: ResourcesPageProps) {
  // Until the clusters are known, only their own table shows: it says whether they load or couldn't be loaded.
  if (!props.loaded && props.clusters.length === 0) return <ClusterSizes {...props} />;
  return (
    <div className="zq-stack-lg">
      <div className="zq-cols zq-cols--panels">
        <HealthMatrix clusterCount={props.clusters.length} waiting={props.clusters.every(neverReported)} />
        <ClusterSizes {...props} />
      </div>
      <Changes clusters={props.clusters} />
    </div>
  );
}
