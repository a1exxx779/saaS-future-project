import { useLocalTable } from '../hooks/useLocalTable';
import type { ClusterHealth } from '../utils/clusterHealth';
import type { ArgoApplication, FluxResource } from '../utils/gitopsDrift';
import type { SortValue } from '../utils/sortRows';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import StateBadge from './StateBadge';

type State = [ClusterHealth, string];
const UNKNOWN: State = ['offline', 'Not known'];
const SYNC: Record<string, State> = { Synced: ['healthy', 'Matches Git'], OutOfSync: ['warning', 'Differs from Git'] };
const HEALTH: Record<string, State> = {
  Healthy: ['healthy', 'Healthy'],
  Progressing: ['warning', 'Rolling out'],
  Suspended: ['warning', 'Paused'],
  Degraded: ['critical', 'Degraded'],
  Missing: ['critical', 'Missing'],
};
const WORST_FIRST: ClusterHealth[] = ['critical', 'offline', 'warning', 'healthy'];
const rank = ([health]: State) => WORST_FIRST.indexOf(health);
const sync = (app: ArgoApplication) => SYNC[app.sync_status] || UNKNOWN;
const health = (app: ArgoApplication) => HEALTH[app.health_status] || UNKNOWN;
const ready = (r: FluxResource): State => (r.ready ? ['healthy', 'Ready'] : ['critical', 'Not ready']);
const badge = ([state, words]: State) => <StateBadge health={state}>{words}</StateBadge>;
const revision = (text: string | undefined, length: number) => (text ? <code>{text.slice(0, length)}</code> : 'Not reported');
const NEVER = { error: '', reload: () => {} }; // the page says when these couldn't be loaded

const APP_SORT: Record<string, (app: ArgoApplication) => SortValue> = { name: (a) => a.name, sync: (a) => rank(sync(a)), health: (a) => rank(health(a)) };
const APP_COLUMNS: Column<ArgoApplication>[] = [
  { key: 'name', title: 'Application', sort: 'asc', cell: (a) => a.name },
  { key: 'sync', title: 'Compared with Git', sort: 'asc', cell: (a) => badge(sync(a)) },
  { key: 'health', title: 'Health', sort: 'asc', cell: (a) => badge(health(a)) },
  { key: 'revision', title: 'Revision', cell: (a) => revision(a.target_revision, 10) },
];

/** What Argo CD says about its applications, the worst first. */
export function ArgoTable({ applications }: { applications: ArgoApplication[] }) {
  const { sort, onSort, page } = useLocalTable(applications, APP_SORT, { key: 'health', desc: false }, 10);
  return (
    <FleetTable
      title="Argo CD applications" name="applications" clusters={[]} note="As Argo CD reports them now." list={{ ...page, ...NEVER }} columns={APP_COLUMNS}
      rowKey={(a, i) => `${a.name}/${i}`} sort={sort} onSort={onSort} empty=""
    />
  );
}

const FLUX_SORT: Record<string, (r: FluxResource) => SortValue> = { name: (r) => r.name, kind: (r) => r.kind, state: (r) => rank(ready(r)) };
const FLUX_COLUMNS: Column<FluxResource>[] = [
  { key: 'name', title: 'Resource', sort: 'asc', cell: (r) => r.name },
  { key: 'kind', title: 'Kind', sort: 'asc', cell: (r) => r.kind },
  { key: 'state', title: 'State', sort: 'asc', cell: (r) => badge(ready(r)) },
  { key: 'revision', title: 'Revision', cell: (r) => revision(r.revision, 14) },
];

/** What Flux says about its resources, those that aren't ready first. */
export function FluxTable({ resources }: { resources: FluxResource[] }) {
  const { sort, onSort, page } = useLocalTable(resources, FLUX_SORT, { key: 'state', desc: false }, 10);
  return (
    <FleetTable
      title="Flux resources" name="resources" clusters={[]} note="As Flux reports them now." list={{ ...page, ...NEVER }} columns={FLUX_COLUMNS}
      rowKey={(r, i) => `${r.kind}/${r.name}/${i}`} sort={sort} onSort={onSort} empty=""
    />
  );
}
