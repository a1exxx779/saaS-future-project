import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { RefreshCw, X } from 'lucide-react';
import { SeverityBadge, StatusBadge } from '../components/IncidentBadges';
import IncidentDetail from '../components/IncidentDetail';
import IncidentOwner from '../components/IncidentOwner';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import type { Incident, IncidentSummary, UserResponse } from '../types/api';
import { callIncidentsApi, formatTime, incidentDuration, isOwned, messageOf } from '../utils/incidents';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

const PAGE_SIZE = 50;
const REFRESH_MS = 30_000;
const SEARCH_DELAY_MS = 300;

const STATES = [
  { value: 'ACTIVE', label: 'Open' },
  { value: 'RESOLVED', label: 'Resolved' },
  { value: '', label: 'All' },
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

export interface IncidentsPageProps {
  user: UserResponse | null;
  clusters: FleetCluster[];
  searchQuery: string;
  setSearchQuery: (query: string) => void;
  setSelectedCluster: (cluster: FleetCluster) => void;
  onOpenApprovals: () => void;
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

const asOptions = (all: string, values: string[]) => [{ value: '', label: all }, ...values.map((v) => ({ value: v, label: v }))];

/** Current and past incidents: a filtered list, and one incident when the link names it (`?incident=`). */
export default function IncidentsPage(props: IncidentsPageProps) {
  const { user, clusters, setSelectedCluster, onOpenApprovals, triggerToast } = props;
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
          clusterOpener={clusterOpener}
          onOpenApprovals={onOpenApprovals}
          triggerToast={triggerToast}
        />
      )}
      <div hidden={Boolean(incidentId)}><IncidentList {...props} user={user} paused={Boolean(incidentId)} /></div>
    </>
  );
}

function IncidentList({
  user, searchQuery, setSearchQuery, triggerToast, paused,
}: IncidentsPageProps & { user: UserResponse; paused: boolean }) {
  const [status, setStatus] = useState('ACTIVE');
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [search, setSearch] = useState(searchQuery.trim().slice(0, 200));
  const [page, setPage] = useState(0);
  const [incidents, setIncidents] = useState<Incident[] | null>(null);
  const [summary, setSummary] = useState<IncidentSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const request = useRef(0);

  // The header's search box also searches here, once the typing pauses.
  useEffect(() => {
    const timer = setTimeout(() => {
      const next = searchQuery.trim().slice(0, 200);
      if (next === search) return;
      setSearch(next);
      setPage(0);
    }, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [searchQuery, search]);

  const query = useMemo(() => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries({ ...filters, q: search, status })) if (value) params.set(key, value);
    return params.toString();
  }, [filters, search, status]);

  const load = useCallback(async () => {
    const id = ++request.current;
    setLoading(true);
    try {
      const [rows, counts] = await Promise.all([
        callIncidentsApi<Incident[]>(`?${query}&limit=${PAGE_SIZE}&offset=${page * PAGE_SIZE}`),
        callIncidentsApi<IncidentSummary>(`/summary?${query}`),
      ]);
      if (request.current !== id) return; // a later request answers instead
      setIncidents(rows);
      setSummary(counts);
      setError('');
      if (rows.length === 0 && page > 0) setPage(page - 1); // the last page emptied meanwhile
    } catch (err) {
      // The last list stays: an empty one would read as "nothing is wrong".
      if (request.current === id) setError(`Couldn't load the incidents: ${messageOf(err)}`);
    } finally {
      if (request.current === id) setLoading(false);
    }
  }, [query, page]);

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

  const setFilter = (key: keyof Filters) => (value: string) => {
    setFilters((prev) => ({ ...prev, [key]: value }));
    setPage(0);
  };
  const showState = (value: string) => { setStatus(value); setPage(0); };
  const clearFilters = () => { setFilters(NO_FILTERS); setSearchQuery(''); setSearch(''); setPage(0); };

  const filtered = Boolean(search) || Object.values(filters).some(Boolean);
  const counts: Record<string, number | undefined> = {
    ACTIVE: summary?.open, RESOLVED: summary?.resolved, '': summary ? summary.open + summary.resolved : undefined,
  };
  const total = counts[status] ?? 0;
  const first = page * PAGE_SIZE + 1;
  const owners = (summary?.owners || []).filter((o) => o !== user.email);

  return (
    <div className="zq-page-card">
      <div className="zq-inc-bar">
        <h2 className="zq-page-title">Incidents</h2>
        <div className="zq-inc-states" role="group" aria-label="Which incidents">
          {STATES.map((s) => (
            <button key={s.label} type="button" className="btn btn-secondary" aria-pressed={status === s.value} onClick={() => showState(s.value)}>
              {s.label}{counts[s.value] !== undefined && <span className="zq-inc-count">{counts[s.value]}</span>}
            </button>
          ))}
        </div>
        <button type="button" className="btn btn-secondary" onClick={load} disabled={loading}>
          <RefreshCw size={14} aria-hidden="true" /> Refresh
        </button>
      </div>

      <div className="zq-inc-filters">
        <FilterSelect label="Open during" value={filters.since_hours} options={PERIODS} onChange={setFilter('since_hours')} />
        <FilterSelect
          label="Cluster"
          value={filters.cluster_id}
          options={[{ value: '', label: 'All clusters' }, ...(summary?.clusters || []).map((c) => ({ value: c.id, label: c.name }))]}
          onChange={setFilter('cluster_id')}
        />
        <FilterSelect label="Namespace" value={filters.namespace} options={asOptions('All namespaces', summary?.namespaces || [])} onChange={setFilter('namespace')} />
        <FilterSelect label="Severity" value={filters.severity} options={SEVERITIES} onChange={setFilter('severity')} />
        <FilterSelect
          label="Owner"
          value={filters.owner}
          options={[{ value: '', label: 'Anyone' }, { value: 'me', label: 'Me' }, { value: 'unassigned', label: 'Nobody yet' }, ...owners.map((o) => ({ value: o, label: o }))]}
          onChange={setFilter('owner')}
        />
      </div>

      {filtered && (
        <p className="zq-inc-active">
          {search && <span>Matching “{search}”.</span>}
          <button type="button" className="btn btn-secondary zq-inc-btn-sm" onClick={clearFilters}>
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

      {incidents === null && !error && <p className="zq-empty-cell" role="status">Loading incidents…</p>}
      {incidents?.length === 0 && !error && (
        <p className="zq-empty-cell">
          {filtered ? 'No incidents match these filters.'
            : status === 'ACTIVE' && counts.RESOLVED ? 'No open incidents. Earlier ones are under Resolved.'
              : status === 'RESOLVED' && counts.ACTIVE ? 'No incident has been resolved yet.'
                : 'No incidents. One opens when a connected cluster reports a failing pod.'}
        </p>
      )}

      {incidents !== null && incidents.length > 0 && (
        <>
          <table className="data-table zq-inc-table">
            <thead>
              <tr>
                <th>Incident</th>
                <th className="zq-inc-wide">Cluster and namespace</th>
                <th>State</th>
                <th className="zq-inc-wide">Owner</th>
                <th className="zq-inc-wide">Detected</th>
              </tr>
            </thead>
            <tbody>
              {incidents.map((inc) => {
                const duration = incidentDuration(inc);
                return (
                  <tr key={inc.id}>
                    <td>
                      <Link to={`/incidents?incident=${encodeURIComponent(inc.id)}`} className="zq-inc-link">{inc.issue_type}</Link>
                      <div>{inc.pod_name || 'Whole cluster'}</div>
                      <div className="zq-inc-muted zq-inc-narrow">
                        {inc.cluster_name} / {inc.namespace || 'default'}
                      </div>
                      <div className="zq-inc-muted zq-inc-narrow">
                        {duration ? (inc.status === 'ACTIVE' ? `Open for ${duration}` : `Lasted ${duration}`) : formatTime(inc.created_at)}
                        {isOwned(inc.assigned_to) && `, ${inc.assigned_to === user.email ? 'yours' : `owner ${inc.assigned_to}`}`}
                      </div>
                    </td>
                    <td className="zq-inc-wide">
                      <div>{inc.cluster_name}</div>
                      <div className="zq-inc-muted">{inc.namespace || 'default'}</div>
                    </td>
                    <td>
                      <div className="zq-inc-badges"><StatusBadge status={inc.status} /><SeverityBadge severity={inc.severity} /></div>
                    </td>
                    <td className="zq-inc-wide"><IncidentOwner incident={inc} user={user} onChanged={load} triggerToast={triggerToast} /></td>
                    <td className="zq-inc-wide">
                      <div>{formatTime(inc.created_at)}</div>
                      {duration && <div className="zq-inc-muted">{inc.status === 'ACTIVE' ? `Open for ${duration}` : `Lasted ${duration}`}</div>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {total > PAGE_SIZE && (
            <nav className="zq-inc-pager" aria-label="Pages of incidents">
              <span role="status">{first} to {first + incidents.length - 1} of {total}</span>
              <button type="button" className="btn btn-secondary" disabled={page === 0 || loading} onClick={() => setPage(page - 1)}>Newer</button>
              <button type="button" className="btn btn-secondary" disabled={first + PAGE_SIZE > total || loading} onClick={() => setPage(page + 1)}>Older</button>
            </nav>
          )}
        </>
      )}
    </div>
  );
}
