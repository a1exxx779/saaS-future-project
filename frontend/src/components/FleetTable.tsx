import { useId } from 'react';
import type { ReactNode } from 'react';
import { ArrowDown, ArrowUp, ArrowUpDown, Columns3, X } from 'lucide-react';
import type { FleetCluster } from '../hooks/useClusters';
import { useNow } from '../hooks/useNow';
import type { ClusterHealth } from '../utils/clusterHealth';
import { clusterState, describeFreshness, reportedAgo } from '../utils/clusterState';
import { useView } from '../hooks/useView';
import type { Sort } from '../hooks/useView';
import { FleetListNotice, FleetListPager } from './FleetListParts';
import type { ShownList } from './FleetListParts';
import { TableShape } from './Placeholder';
import '../styles/tables.css';

export type { Sort };

export interface Column<T> {
  key: string;
  title: string;
  /** `all`: with all details. */
  cell: (row: T, all: boolean) => ReactNode;
  /** Sorts by this column. `desc`: the largest first, at the first press. */
  sort?: 'asc' | 'desc';
  className?: string;
  /** Not one of the few columns a page starts with: "Show all details" brings it, and so does sorting by it. */
  more?: boolean;
}

export interface StateFilter {
  value: string;
  label: string;
  /** None when it stands for several states. */
  health?: ClusterHealth;
  /** Several of the other states together, so its entries aren't counted twice. */
  several?: boolean;
  /** Offered with all details, or while it is chosen. */
  more?: boolean;
  /** What it means that there is nothing in it. */
  none?: string;
}

/** Whether all columns are shown, in the address: a link and Back keep it. */
const FEW = { columns: '' };
const COLUMNS = { columns: ['all'] };

export interface FleetTableProps<T> {
  title: string;
  /** In the middle of a sentence: "failing pods". */
  name: string;
  /** Every cluster: how fresh the figures are is said above the table, unless `note` says something else. */
  clusters: FleetCluster[];
  note?: string;
  /** Who may change what the table shows, where that is a setting. */
  who?: string;
  list: ShownList<T>;
  columns: Column<T>[];
  rowKey: (row: T, index: number) => string;
  sort: Sort;
  onSort: (sort: Sort) => void;
  /** Buttons that choose a state. Without any the list only says how many there are. */
  states?: StateFilter[];
  /** The state shown; empty for all. */
  state?: string;
  onState?: (state: string) => void;
  counts?: Record<string, number> | null;
  /** The search the list answers. */
  search?: string;
  onClearSearch?: () => void;
  /** Why there is nothing, when neither the search nor the state is the reason. */
  empty: ReactNode;
  /** Buttons beside the title. */
  children?: ReactNode;
  /** Between the title and the rows: a form that adds to them, for example. */
  above?: ReactNode;
  /** After the rows: a button for all of them, for example. */
  below?: ReactNode;
  /** On a phone, short values stand side by side (tables.css); each column's class says how much of the row it takes. */
  short?: boolean;
  /** How many rows to show the shape of while they load: few where there are rarely many. */
  expected?: number;
}

const pressed = <T,>(column: Column<T>, sort: Sort): Sort =>
  ({ key: column.key, desc: sort.key === column.key ? !sort.desc : column.sort === 'desc' });

/** A page with one table: its title, the states to choose from, columns that sort, and the pages. All fleet lists use it. */
export default function FleetTable<T>({
  title, name, clusters, note, who, list, columns, rowKey, sort, onSort, states = [], state = '', onState, counts = null, search = '', onClearSearch, empty,
  children, above, below, short, expected = 8,
}: FleetTableProps<T>) {
  const now = useNow();
  const titleId = useId();
  const [{ columns: asked }, choose] = useView(FEW, { allowed: COLUMNS, resets: null });
  const all = asked === 'all';
  const canFold = columns.some((c) => c.more) && (list.items?.length !== 0 || states.some((s) => s.more)); // else there is nothing to show more of
  const shown = columns.filter((c) => !c.more || all || c.key === sort.key);
  const sortable = columns.filter((c) => c.sort);
  const total = counts ? states.reduce((sum, s) => sum + (s.several ? 0 : counts[s.value] || 0), 0) : undefined;
  const options = [{ value: '', label: 'All', count: total } as StateFilter & { count?: number }, ...states.map((s) => ({ ...s, count: counts?.[s.value] }))]
    .filter((o) => o.value === state || ((!o.more || all) && (o.health !== 'offline' || o.count))); // "offline" only when there are such
  const none = states.find((s) => s.value === state)?.none;
  const look = `data-table zq-stack-table zq-table ${short ? 'zq-table--short' : ''}`;
  const Arrow = sort.desc ? ArrowDown : ArrowUp;

  return (
    <section className="zq-page-card" aria-labelledby={titleId}>
      <div className="zq-inc-bar">
        <div className="zq-table-title">
          <h2 id={titleId} className="zq-page-title">{title}</h2>
          <p className="zq-section-note">{note ?? describeFreshness(clusters, now)}</p>
          {who && <p className="zq-section-note">{who}</p>}
        </div>
        {children}
      </div>
      {above}
      <div className="zq-table-tools">
        {states.length > 0 ? (
          <div className="zq-inc-states" role="group" aria-label="State">
            {options.map((o) => (
              <button key={o.value} type="button" className="btn btn-secondary zq-table-state" aria-pressed={state === o.value} onClick={() => onState?.(o.value)}>
                {o.health && <span className={`pulse-dot ${o.health}`} aria-hidden="true" />}
                {o.label}{' '}<Count of={o.count} />
              </button>
            ))}
          </div>
        ) : (
          <p className="zq-section-note">{list.total > 0 && `${list.total} in total`}</p>
        )}
        {(sortable.length > 0 || canFold) && <div className="zq-table-look">
          {/* Where the rows are blocks there are no column titles to press. */}
          {sortable.length > 0 && <div className="zq-table-sort">
            <label>
              Sort by{' '}
              <select className="form-input" value={sort.key} onChange={(e) => onSort({ key: e.target.value, desc: columns.find((c) => c.key === e.target.value)?.sort === 'desc' })}>
                {sortable.map((c) => <option key={c.key} value={c.key}>{c.title}</option>)}
              </select>
            </label>
            <button type="button" className="btn btn-secondary" aria-label="Turn the order around" onClick={() => onSort({ ...sort, desc: !sort.desc })}><Arrow size={14} aria-hidden="true" /></button>
          </div>}
          {canFold && (
            <button type="button" className="btn btn-secondary zq-table-all" onClick={() => choose({ columns: all ? '' : 'all' })}>
              <Columns3 size={14} aria-hidden="true" />{all ? 'Show fewer details' : 'Show all details'}
            </button>
          )}
        </div>}
      </div>
      {search && (
        <p className="zq-inc-active zq-table-search">
          <span>Matching “{search}”.</span>
          <button type="button" className="btn btn-secondary zq-btn-sm" onClick={onClearSearch}><X size={12} aria-hidden="true" />Clear the search</button>
        </p>
      )}
      <FleetListNotice list={list} name={name} shape={<TableShape className={look} columns={shown} rows={Math.min(expected, list.pageSize)} />} />
      {list.items?.length === 0 && !list.error && (
        <p className="zq-empty-cell">{state ? (!search && none) || `No ${name} in this state.` : search ? `No ${name} match “${search}”.` : empty}</p>
      )}
      {list.items && list.items.length > 0 && (
        <div className="table-scroll">
          <table className={look} aria-labelledby={titleId}>
            <thead>
              <tr>
                {shown.map((c) => {
                  const active = c.key === sort.key;
                  const Icon = active ? Arrow : ArrowUpDown;
                  return (
                    <th key={c.key} scope="col" className={c.className} aria-sort={active ? (sort.desc ? 'descending' : 'ascending') : undefined}>
                      {c.sort ? (
                        <button type="button" className="zq-table-by" onClick={() => onSort(pressed(c, sort))}>{c.title}<Icon size={12} aria-hidden="true" /></button>
                      ) : c.title}
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {list.items.map((row, index) => (
                <tr key={rowKey(row, index)}>
                  {shown.map((c, i) => (
                    <td key={c.key} data-label={i === 0 ? undefined : c.title} className={`${i === 0 ? 'zq-cell-name' : ''} ${c.className || ''}`}>{c.cell(row, all)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <FleetListPager list={list} name={name} />
      {below}
    </section>
  );
}

/** A count beside a name. Until it is known it only keeps its place, so what follows doesn't move. */
export function Count({ of }: { of: ReactNode }) {
  return of === undefined || of === null ? <span className="zq-inc-count" aria-hidden="true">{'\u2007\u2007'}</span> : <span className="zq-inc-count">{of}</span>;
}

/** The cluster an entry belongs to: its name opens it. A demo says that it is one; one that stopped reporting, when it last did. */
export function InCluster({ id, name, clusters, onOpen }: { id: string; name: string; clusters: FleetCluster[]; onOpen: (cluster: FleetCluster) => void }) {
  const now = useNow();
  const cluster = clusters.find((c) => (c.cluster_id || c.id) === id);
  if (!cluster) return <>{name}</>;
  const last = clusterState(cluster).label === 'Offline' ? reportedAgo(cluster, now) : null;
  return (
    <>
      <button type="button" className="zq-table-open" data-row aria-label={`Open ${name}`} onClick={() => onOpen(cluster)}>{name}</button>
      {cluster.is_mock && <div className="zq-inc-muted">Demo data</div>}
      {last && <div className="zq-inc-muted">Last report {last}</div>}
    </>
  );
}
