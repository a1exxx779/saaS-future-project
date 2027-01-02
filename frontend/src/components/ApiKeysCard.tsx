import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { KeyRound, Plus } from 'lucide-react';
import { request } from '../api/request';
import { useAnswer } from '../hooks/useAnswer';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import { useNow } from '../hooks/useNow';
import type { TriggerToast } from '../hooks/useToast';
import type { ApiKey } from '../types/api';
import { clustersText, clustersToSend } from '../utils/clusterAccess';
import { formatTime, messageOf } from '../utils/incidents';
import type { SortValue } from '../utils/sortRows';
import ClusterChoice from './ClusterChoice';
import CommandBlock from './CommandBlock';
import ConfirmButton from './ConfirmButton';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import OneTimeSecret from './OneTimeSecret';
import { WHO } from './PagePanel';
import StateBadge from './StateBadge';

const KEYS = '/api/v1/org/api-keys';
const PUBLIC_API = '/api/public/v1';
const NONE: FleetCluster[] = [];
const DAYS: [number, string][] = [[30, '30 days'], [90, '90 days'], [180, '180 days'], [365, '1 year']];
const NEW = { name: '', days: 90, all_clusters: true, cluster_ids: [] as string[] };
const SOON_MS = 14 * 24 * 3600 * 1000;
const READS: [string, string][] = [
  ['clusters', 'your clusters and how each one is'],
  ['incidents', 'incidents'],
  ['fixes', 'fixes that were proposed, approved or done'],
  ['costs', 'what your clusters reserve and don’t use, as an estimate'],
  ['key', 'the key’s own name, end and clusters'],
];
const SORT_BY: Record<string, (k: ApiKey) => SortValue> = { name: (k) => k.name, until: (k) => k.expires_at, used: (k) => k.last_used_at || null };

const example = (key: string) => `curl -H "Authorization: Bearer ${key}" ${window.location.origin}${PUBLIC_API}/clusters`;

const stateOf = (key: ApiKey, now: number) => {
  const left = Date.parse(key.expires_at) - now;
  if (left <= 0) return <StateBadge health="offline">Ended</StateBadge>;
  return left <= SOON_MS ? <StateBadge health="warning">Ends soon</StateBadge> : <StateBadge health="healthy">Works</StateBadge>;
};

interface FormProps {
  clusters: FleetCluster[];
  onCreated: (key: ApiKey & { key: string }) => void;
  onCancel: () => void;
}

/** A new key's name, end and clusters. */
function KeyForm({ clusters, onCreated, onCancel }: FormProps) {
  const [v, setV] = useState(NEW);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => first.current?.focus(), []);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    const name = v.name.trim();
    const missing = !name ? 'Give the key a name.' : !v.all_clusters && !v.cluster_ids.length ? 'Choose at least one cluster, or let the key read all clusters.' : '';
    setError(missing);
    if (missing || busy) return;
    setBusy(true);
    try {
      onCreated(await request<ApiKey & { key: string }>(KEYS, 'Could not create the key.', 'POST', { name, expires_days: v.days, ...clustersToSend(v) }));
    } catch (err) {
      setError(messageOf(err));
      setBusy(false);
    }
  };

  return (
    <form className="zq-inline-form" onSubmit={create} aria-label="New key" noValidate>
      <div className="zq-tiles zq-tiles--fields">
        <label className="zq-field">
          <span>Name: what will use it?</span>
          <input ref={first} type="text" className="form-input" maxLength={80} placeholder="Grafana dashboard" value={v.name} onChange={(e) => setV((prev) => ({ ...prev, name: e.target.value }))} />
        </label>
        <label className="zq-field">
          <span>Works for</span>
          <select className="form-input" value={v.days} onChange={(e) => setV((prev) => ({ ...prev, days: Number(e.target.value) }))}>
            {DAYS.map(([days, label]) => <option key={days} value={days}>{label}</option>)}
          </select>
        </label>
      </div>
      <ClusterChoice all={v.all_clusters} ids={v.cluster_ids} clusters={clusters} onChange={(change) => setV((prev) => ({ ...prev, ...change }))} />
      {error && <p className="zq-form-error" role="alert">{error}</p>}
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={busy}><KeyRound size={15} aria-hidden="true" /> {busy ? 'Creating…' : 'Create the key'}</button>
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </form>
  );
}

/** Keys for the organization's own scripts and dashboards (admins only: the server refuses everybody else). */
export default function ApiKeysCard({ clusters, triggerToast }: { clusters: FleetCluster[]; triggerToast?: TriggerToast }) {
  const now = useNow();
  const answer = useAnswer<{ api_keys?: ApiKey[]; max_keys?: number }>(KEYS);
  const [open, setOpen] = useState(false);
  const [created, setCreated] = useState<(ApiKey & { key: string }) | null>(null);
  const start = useRef<HTMLButtonElement>(null);
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !open) start.current?.focus(); // the form that had the keyboard is gone
    was.current = open;
  }, [open]);
  const keys = answer.data ? answer.data.api_keys || [] : null;
  const { sort, onSort, page } = useLocalTable(keys, SORT_BY, { key: 'name', desc: false }, 20);
  const full = Boolean(keys && answer.data?.max_keys && keys.length >= answer.data.max_keys);

  const done = (key: ApiKey & { key: string }) => {
    setCreated(key);
    setOpen(false);
    triggerToast?.('Key created. Copy it now: it is shown only once.', 'success');
    answer.reload();
  };
  const withdraw = async (key: ApiKey) => {
    try {
      await request(`${KEYS}/${encodeURIComponent(key.id)}`, 'Could not withdraw the key.', 'DELETE');
      setCreated((prev) => (prev?.id === key.id ? null : prev));
      triggerToast?.(`${key.name} was withdrawn.`, 'success');
      await answer.reload();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    }
  };

  const columns: Column<ApiKey>[] = [
    { key: 'name', title: 'Key', sort: 'asc', className: 'zq-table-mid', cell: (k) => <div>{k.name}<div className="zq-inc-muted">ends in {k.hint}{k.created_by && `, from ${k.created_by}`}</div></div> },
    { key: 'clusters', title: 'Clusters', cell: (k) => clustersText(k, clusters) },
    { key: 'until', title: 'Works until', sort: 'asc', cell: (k) => <div>{stateOf(k, now)}<div className="zq-inc-muted">{formatTime(k.expires_at)}</div></div> },
    { key: 'used', title: 'Last used', sort: 'desc', cell: (k) => (k.last_used_at ? formatTime(k.last_used_at) : 'Not yet') },
    {
      key: 'actions', title: 'Actions', cell: (k) => (
        <div className="zq-row-actions"><ConfirmButton action="Withdraw" name={k.name} what="What uses this key can’t read anything any more, from now on. That can’t be undone, but you can make a new key." onConfirm={() => withdraw(k)} /></div>
      ),
    },
  ];

  return (
    <FleetTable
      title="API keys" name="keys" clusters={NONE} list={{ ...page, error: answer.error, reload: answer.reload }} columns={columns} rowKey={(k) => k.id} sort={sort} onSort={onSort} expected={2}
      note="Let your own scripts and dashboards read your clusters, incidents, fixes and costs. A key only reads: it can’t approve a fix or change a setting." who={WHO.admins}
      empty="No keys yet."
      above={(
        <>
          {created && (
            <OneTimeSecret title={`Key for ${created.name}`} value={created.key} testId="api-key" onDone={() => setCreated(null)}>
              Keep it where you keep passwords. Whoever has it can read what it reads.
            </OneTimeSecret>
          )}
          {open && <KeyForm clusters={clusters} onCreated={done} onCancel={() => setOpen(false)} />}
          {full && <p className="zq-section-note">That is the most an organization can have: withdraw one to make another.</p>}
          {keys?.filter((k) => !k.creator_is_admin).map((k) => (
            <p key={k.id} className="zq-form-warning">Whoever made the key {k.name} is no longer an admin here. Replace it, in case they kept a copy.</p>
          ))}
          <details className="zq-inc-more">
            <summary>How to use a key</summary>
            <p className="zq-section-note">Send it with each request. This lists your clusters:</p>
            <CommandBlock label="the example" command={example('YOUR_KEY')} />
            <ul className="zq-roles">
              {READS.map(([path, what]) => <li key={path}><code>{PUBLIC_API}/{path}</code>: {what}</li>)}
            </ul>
            <p className="zq-section-note">At most 120 requests a minute for each key. Tools that read OpenAPI find every field at <a href={`${PUBLIC_API}/openapi.json`} target="_blank" rel="noreferrer">{PUBLIC_API}/openapi.json</a>.</p>
          </details>
        </>
      )}
    >
      <button ref={start} type="button" className="btn btn-secondary" disabled={open || full || !keys} onClick={() => setOpen(true)}><Plus size={14} aria-hidden="true" /> New key</button>
    </FleetTable>
  );
}
