import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { RefreshCw, SlidersHorizontal, X } from 'lucide-react';
import IncidentDetail from '../components/IncidentDetail';
import StateBadge from '../components/StateBadge';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import { lastPage, usePage, useSettledSearch, useView } from '../hooks/useView';
import type { IncidentSummary, ListedIncident, UserResponse } from '../types/api';
import { callIncidentsApi, formatTime, incidentDuration, isOwned, messageOf } from '../utils/incidents';
import { listedFix } from '../utils/listedFix';
import { problemWords, statusesFor } from '../utils/problemWords';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import Placeholder, { TableShape } from '../components/Placeholder';
import '../styles/tables.css';

const PAGE_SIZE = 50;
/** The columns of the list, for its shape while it loads. */
const SHAPE = [
  { key: 'severity', title: 'State', className: 'zq-inc-severity' }, { key: 'problem', className: 'zq-inc-problem', lines: 2 },
  { key: 'where', className: 'zq-inc-where', lines: 2 }, { key: 'fix', className: 'zq-inc-tofix', lines: 2 }, { key: 'when', className: 'zq-inc-since' },
];
const REFRESH_MS = 30_000;

const STATES = [
  { value: 'ACTIVE', label: 'Open' },
  { value: 'RESOLVED', label: 'Resolved' },
  { value: 'all', label: 'All' },
];
const PERIODS = [
  { value: '', label: 'Any time' },
  { value: '24', label: 'Last 24 hours' },
  { value: '168', label: 'Last 7 days' },
  { value: '720', label: 'Last 30 days' },
];
const SEVERITIES = [
  { value: '', label: 'Any severity' },
  { value: 'CRITICAL', label: 'Critical' },
  { value: 'WARNING', label: 'Warning' },
];

/** Named after the server's parameters; an empty value filters nothing. */
const NO_FILTERS = { since_hours: '', cluster_id: '', namespace: '', severity: '', owner: '' };
type Filters = typeof NO_FILTERS;
const FIRST = { status: 'ACTIVE', ...NO_FILTERS };
/** The choices an address may name; the clusters, namespaces and owners are the organization's own. */
const ALLOWED = Object.fromEntries(Object.entries({ status: STATES, since_hours: PERIODS, severity: SEVERITIES })
  .map(([name, options]) => [name, options.map((o) => o.value)]));

export interface IncidentsPageProps {
  user: UserResponse | null;
  clusters: FleetCluster[];
  searchQuery: string;
  setSearchQuery: (query: string) => void;
  setSelectedCluster: (cluster: FleetCluster) => void;
  triggerToast?: TriggerToast;
}

interface SelectProps {
  label: string;
  value: string;
  options: Array<{ value: string; label: string }>;
  onChange: (value: string) => void;
}

function FilterSelect({ label, value, options, onChange }: SelectProps) {
  return (
    <label className="zq-inc-filter">
      <span className="form-label">{label}</span>
      <select className="form-input" value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </label>
  );
}

// An address may name one that has no incidents here, or the choices aren't loaded yet: it filters, so it shows.
const withChosen = (options: SelectProps['options'], value: string) =>
  (options.some((o) => o.value === value) ? options : [...options, { value, label: value }]);

const asOptions = (all: string, values: string[]) => [{ value: '', label: all }, ...values.map((v) => ({ value: v, label: v }))];

/** Current and past incidents: a filtered list, and one incident when the link names it (`?incident=`). */
export default function IncidentsPage(props: IncidentsPageProps) {
  const { user, clusters, setSelectedCluster, triggerToast } = props;
  const [params] = useSearchParams();
  const incidentId = params.get('incident');

  const clusterOpener = (clusterId: string) => {
    const cluster = clusters.find((c) => (c.cluster_id || c.id) === clusterId);
    return cluster ? () => setSelectedCluster(cluster) : undefined;
  };

  if (!user) return <div className="zq-page-card"><p className="zq-empty-cell">Sign in to see your organization’s incidents.</p></div>;
  // The list stays mounted under an open incident, so going back finds its filters and page as they were.
  return (
    <>
      {incidentId && (
        <IncidentDetail
          key={incidentId}
          incidentId={incidentId}
          user={user}
          refreshMs={REFRESH_MS}
          clusters={clusters}
          clusterOpener={clusterOpener}
          triggerToast={triggerToast}
        />
      )}
      <div hidden={Boolean(incidentId)}><IncidentList {...props} user={user} paused={Boolean(incidentId)} /></div>
    </>
  );
}

function IncidentList({
  user, clusters, searchQuery, setSearchQuery, paused,
}: IncidentsPageProps & { user: UserResponse; paused: boolean }) {
  const [params] = useSearchParams();
  const [{ status, ...chosen }, show] = useView(FIRST, { allowed: ALLOWED });
  const search = useSettledSearch(searchQuery);
  const [incidents, setIncidents] = useState<ListedIncident[] | null>(null);
  const [summary, setSummary] = useState<IncidentSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [unfolded, setUnfolded] = useState(false); // the filters
  const filtersId = useId();
  const request = useRef(0);

  const filters: Filters = chosen;
  const asked = new URLSearchParams();
  for (const [key, value] of Object.entries({ ...filters, q: search, status: status === 'all' ? '' : status })) if (value) asked.set(key, value);
  for (const type of statusesFor(search)) asked.append('q_types', type);
  const query = asked.toString();
  const [page, setPage] = usePage(query, 'page');

  const load = useCallback(async () => {
    const id = ++request.current;
    setLoading(true);
    try {
      const [rows, counts] = await Promise.all([
        callIncidentsApi<ListedIncident[]>(`?${query}&limit=${PAGE_SIZE}&offset=${page * PAGE_SIZE}&fixes=true${status === 'ACTIVE' ? '&critical_first=true' : ''}`),
        callIncidentsApi<IncidentSummary>(`/summary?${query}`),
      ]);
      if (request.current !== id) return; // a later request answers instead
      setSummary(counts);
      setError('');
      if (rows.length === 0 && page > 0) { // it emptied meanwhile, or an address named it: that isn't "no incidents"
        const listed = status === 'ACTIVE' ? counts.open : status === 'RESOLVED' ? counts.resolved : counts.open + counts.resolved;
        setPage(Math.min(page - 1, lastPage(listed, PAGE_SIZE)));
      } else setIncidents(rows);
    } catch (err) {
      // The last list stays: an empty one would read as "nothing is wrong".
      if (request.current === id) setError(`Couldn't load the incidents: ${messageOf(err)}`);
    } finally {
      if (request.current === id) setLoading(false);
    }
  }, [query, page, setPage, status]);

  useEffect(() => {
    if (paused) return undefined;
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
    window.addEventListener(REMEDIATION_UPDATE_EVENT, load);
    return () => {
      request.current += 1;
      clearInterval(timer);
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, load);
    };
  }, [load, paused]);

  const setFilter = (key: keyof Filters) => (value: string) => show({ [key]: value });
  const clearFilters = () => { show(NO_FILTERS); setSearchQuery(''); };
  /** The incident on top of this list: "All incidents" and Back lead to the list as it is now. */
  const linkTo = (incidentId: string) => {
    const next = new URLSearchParams(params);
    next.set('incident', incidentId);
    return `/incidents?${next}`;
  };

  const filtered = Boolean(search) || Object.values(filters).some(Boolean);
  const counts: Record<string, number | undefined> = {
    ACTIVE: summary?.open, RESOLVED: summary?.resolved, all: summary ? summary.open + summary.resolved : undefined,
  };
  const total = counts[status] ?? 0;
  const first = page * PAGE_SIZE + 1;
  const clusterOptions = [{ value: '', label: 'All clusters' }, ...(summary?.clusters || []).map((c) => ({ value: c.id, label: c.name }))];
  const named = clusters.find((c) => (c.cluster_id || c.id) === filters.cluster_id);
  if (named && !clusterOptions.some((o) => o.value === filters.cluster_id)) clusterOptions.push({ value: filters.cluster_id, label: named.name });
  const owners = (summary?.owners || []).filter((o) => o !== user.email);
  const FIELDS: Array<{ key: keyof Filters; label: string; options: SelectProps['options'] }> = [
    { key: 'since_hours', label: 'Open during', options: PERIODS },
    { key: 'cluster_id', label: 'Cluster', options: clusterOptions },
    { key: 'namespace', label: 'Namespace', options: asOptions('All namespaces', summary?.namespaces || []) },
    { key: 'severity', label: 'Severity', options: SEVERITIES },
    { key: 'owner', label: 'Owner', options: [{ value: '', label: 'Anyone' }, { value: 'me', label: 'Me' }, { value: 'unassigned', label: 'Nobody yet' }, ...asOptions('', owners).slice(1)] },
  ];
  const fields = FIELDS.map((f) => ({ ...f, value: filters[f.key], options: withChosen(f.options, filters[f.key]) }));
  const inUse = fields.filter((f) => f.value);

  return (
    <div className="zq-page-card">
      <div className="zq-inc-bar">
        <div className="zq-table-title zq-inc-title">
          <h2 className="zq-page-title">Incidents</h2>
          <p className="zq-section-note zq-inc-order">{status === 'ACTIVE' ? 'Critical first, then the newest.' : 'The newest first.'}</p>
        </div>
        <div className="zq-inc-states" role="group" aria-label="Which incidents">
          {STATES.map((s) => (
            <button key={s.label} type="button" className="btn btn-secondary" aria-pressed={status === s.value} onClick={() => show({ status: s.value })}>
              {s.label}{counts[s.value] !== undefined && <span className="zq-inc-count">{counts[s.value]}</span>}
            </button>
          ))}
        </div>
        <button type="button" className="btn btn-secondary zq-inc-fold" aria-expanded={unfolded} aria-controls={filtersId} onClick={() => setUnfolded(!unfolded)}>
          <SlidersHorizontal size={14} aria-hidden="true" /> Filters{inUse.length > 0 && ` (${inUse.length})`}
        </button>
        <button type="button" className="btn btn-secondary zq-inc-refresh" onClick={load} disabled={loading}>
          <RefreshCw size={14} aria-hidden="true" /> <span>Refresh</span>
        </button>
      </div>

      <div id={filtersId} className={`zq-inc-filters ${unfolded ? 'is-unfolded' : ''}`}>
        {fields.map((f) => <FilterSelect key={f.key} label={f.label} value={f.value} options={f.options} onChange={setFilter(f.key)} />)}
      </div>

      {filtered && (
        <p className="zq-inc-active">
          {search && <span>Matching “{search}”.</span>}
          {/* Folded away or not, none of them works unseen. */}
          {inUse.length > 0 && !unfolded && <span className="zq-inc-chosen">{inUse.map((f) => `${f.label}: ${f.options.find((o) => o.value === f.value)?.label}`).join(', ')}.</span>}
          <button type="button" className="btn btn-secondary zq-btn-sm" onClick={clearFilters}>
            <X size={12} aria-hidden="true" /> Clear filters
          </button>
        </p>
      )}

      {error && (
        <div className="zq-approvals-error" role="alert">
          <span>{error}{incidents && ' The list below may be out of date.'}</span>
          <button type="button" className="btn btn-secondary" onClick={load} disabled={loading}>Try again</button>
        </div>
      )}

      {incidents === null && !error && (
        <Placeholder text="Loading incidents…"><TableShape className="data-table zq-inc-table" columns={SHAPE} /></Placeholder>
      )}
      {incidents?.length === 0 && !error && (
        <p className="zq-empty-cell">
          {filtered ? 'No incidents match these filters.'
            : status === 'ACTIVE' && counts.RESOLVED ? 'No open incidents. Earlier ones are under Resolved.'
              : status === 'RESOLVED' && counts.ACTIVE ? 'No incident has been resolved yet.'
                : 'No incidents. One opens when a connected cluster reports a problem.'}
        </p>
      )}

      {incidents !== null && incidents.length > 0 && (
        <>
          <table className="data-table zq-inc-table">
            <thead>
              <tr>
                <th scope="col">{status === 'ACTIVE' ? 'Severity' : 'State'}</th>
                <th scope="col">Problem</th>
                <th scope="col">Where</th>
                <th scope="col">Fix</th>
                <th scope="col">When</th>
              </tr>
            </thead>
            <tbody>
              {incidents.map((inc) => <IncidentRow key={inc.id} incident={inc} user={user} to={linkTo(inc.id)} />)}
            </tbody>
          </table>
          {total > PAGE_SIZE && (
            <nav className="zq-inc-pager" aria-label="Pages of incidents">
              <span role="status">{first} to {first + incidents.length - 1} of {total}</span>
              <button type="button" className="btn btn-secondary" disabled={page === 0 || loading} onClick={() => setPage(page - 1)}>Previous</button>
              <button type="button" className="btn btn-secondary" disabled={first + PAGE_SIZE > total || loading} onClick={() => setPage(page + 1)}>Next</button>
            </nav>
          )}
        </>
      )}
    </div>
  );
}

/** One incident at a glance: how serious, what, where, what is done about it and since when. The row opens it. */
function IncidentRow({ incident, user, to }: { incident: ListedIncident; user: UserResponse; to: string }) {
  const { title, term } = problemWords(incident.issue_type);
  const fix = listedFix(incident);
  const duration = incidentDuration(incident);
  const open = incident.status === 'ACTIVE';
  const critical = incident.severity === 'CRITICAL';
  const owner = incident.assigned_to;
  return (
    <tr>
      <td className="zq-inc-severity">
        {open ? <StateBadge health={critical ? 'critical' : 'warning'}>{critical ? 'Critical' : 'Warning'}</StateBadge>
          : <><StateBadge health="healthy">Resolved</StateBadge> <span className="zq-inc-muted">{critical ? 'Was critical' : 'Was a warning'}</span></>}
      </td>
      <td className="zq-inc-problem">
        <Link to={to} className="zq-inc-link" data-row>{title}</Link>
        {term && <> <span className="zq-attn-term">{term}</span></>}
        <div>{incident.pod_name || 'Whole cluster'}</div>
      </td>
      <td className="zq-inc-where">
        <div>{incident.cluster_name}</div>
        <div className="zq-inc-muted">{incident.namespace || 'default'}</div>
      </td>
      <td className="zq-inc-tofix">
        <div className={fix.none ? 'zq-inc-muted' : ''}>{fix.name}</div>
        {fix.state && <div className="zq-inc-muted">{fix.state}</div>}
        {fix.before && <div className="zq-inc-muted">{fix.before}</div>}
      </td>
      <td className="zq-inc-since">
        <div>{!duration ? formatTime(incident.created_at) : open ? `Open for ${duration}` : `Lasted ${duration}`}</div>
        {!open && duration && <div className="zq-inc-muted">Until {formatTime(incident.resolved_at)}</div>}
        {isOwned(owner) && <div className="zq-inc-muted">{owner === user.email ? 'Yours' : `With ${owner}`}</div>}
      </td>
    </tr>
  );
}
