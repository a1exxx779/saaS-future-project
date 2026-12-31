import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Pencil, Plus, Send } from 'lucide-react';
import { getJson } from '../api/fleetLists';
import { request } from '../api/request';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import type { TriggerToast } from '../hooks/useToast';
import type { AuditExport } from '../types/api';
import { formatTime, messageOf } from '../utils/incidents';
import type { SortValue } from '../utils/sortRows';
import ConfirmButton from './ConfirmButton';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import OneTimeSecret from './OneTimeSecret';
import StateBadge from './StateBadge';

type Kind = AuditExport['kind'];

interface FormValues {
  name: string;
  kind: Kind;
  url: string;
  splunk_token: string;
  splunk_index: string;
  start: 'now' | 'beginning';
  enabled: boolean;
}

const BASE = '/api/v1/audit-logs/exports';
const REFRESH_MS = 15_000; // how often the worker sends
const KIND_LABELS: Record<Kind, string> = { splunk: 'Splunk', webhook: 'Signed webhook' };
const EMPTY_FORM: FormValues = { name: '', kind: 'splunk', url: '', splunk_token: '', splunk_index: '', start: 'now', enabled: true };

const NONE: FleetCluster[] = [];
const SORT_BY: Record<string, (item: AuditExport) => SortValue> = { name: (i) => i.name, sent: (i) => i.last_success_at };

function Status({ item }: { item: AuditExport }) {
  const waiting = item.pending > 0 ? `${item.pending.toLocaleString()} ${item.pending === 1 ? 'event' : 'events'} waiting` : '';
  if (!item.enabled) return <StateBadge health="offline">Paused{waiting && `, ${waiting}`}</StateBadge>;
  if (!item.last_error) return <StateBadge health="healthy">{waiting ? `Sending: ${waiting}` : 'Up to date'}</StateBadge>;
  return (
    <div>
      <StateBadge health="critical">Not arriving</StateBadge>
      <p className="zq-section-note">
        {item.last_error} {waiting && `${waiting}. `}
        {item.next_attempt_at && `Next try ${formatTime(item.next_attempt_at)}.`}
      </p>
    </div>
  );
}

/** Adds a receiver of the audit events, or changes one. */
function ExportForm({ editing, onSaved, onCancel }: { editing: AuditExport | null; onSaved: (secret?: string) => void; onCancel: () => void }) {
  const [form, setForm] = useState<FormValues>(() => (editing
    ? { ...EMPTY_FORM, name: editing.name, kind: editing.kind, splunk_index: editing.splunk_index ?? '', enabled: editing.enabled }
    : EMPTY_FORM));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => first.current?.focus(), []);
  const set = (changes: Partial<FormValues>) => setForm((f) => ({ ...f, ...changes }));
  const splunk = form.kind === 'splunk';

  const save = async (e: FormEvent) => {
    e.preventDefault();
    const { kind, start, url, splunk_token, splunk_index, ...common } = form;
    setSaving(true);
    setError('');
    try {
      const saved = await request<{ signing_secret?: string }>(editing ? `${BASE}/${editing.id}` : BASE, 'Could not save the audit export.', editing ? 'PUT' : 'POST', {
        ...common,
        ...(url.trim() && { url }),
        ...(splunk && { splunk_index, ...(splunk_token.trim() && { splunk_token }) }),
        ...(!editing && { kind, start }),
      });
      onSaved(saved.signing_secret);
    } catch (err) {
      setError(messageOf(err));
      setSaving(false);
    }
  };

  return (
    <form className="zq-inline-form" onSubmit={save} aria-label={editing ? `Edit ${editing.name}` : 'New audit export'}>
      <div className="zq-tiles zq-tiles--fields">
        <label className="zq-field">
          <span>Name</span>
          <input ref={first} className="form-input" required maxLength={80} placeholder="e.g. Security team Splunk" value={form.name} onChange={(e) => set({ name: e.target.value })} />
        </label>
        <label className="zq-field">
          <span>Send to</span>
          <select className="form-input" disabled={editing !== null} value={form.kind} onChange={(e) => set({ kind: e.target.value as Kind })}>
            {Object.entries(KIND_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <label className="zq-field">
          <span>{splunk ? 'HTTP Event Collector address' : 'Webhook URL'}</span>
          <input
            className="form-input" type="url" autoComplete="off" required={!editing} maxLength={2048}
            placeholder={editing ? `Leave empty to keep ${editing.url_hint}` : splunk ? 'https://splunk.example.com:8088' : 'https://siem.example.com/zelqora'}
            value={form.url} onChange={(e) => set({ url: e.target.value })}
          />
        </label>
        {splunk && (
          <>
            <label className="zq-field">
              <span>Token</span>
              <input
                className="form-input" type="password" autoComplete="off" required={!editing} maxLength={200} placeholder={editing ? 'Leave empty to keep the current one' : ''}
                value={form.splunk_token} onChange={(e) => set({ splunk_token: e.target.value })}
              />
            </label>
            <label className="zq-field">
              <span>Index (optional)</span>
              <input className="form-input" maxLength={80} placeholder="The token's default index" value={form.splunk_index} onChange={(e) => set({ splunk_index: e.target.value })} />
            </label>
          </>
        )}
        {!editing && (
          <label className="zq-field">
            <span>Start with</span>
            <select className="form-input" value={form.start} onChange={(e) => set({ start: e.target.value as FormValues['start'] })}>
              <option value="now">New events only</option>
              <option value="beginning">The whole audit log</option>
            </select>
          </label>
        )}
      </div>
      <p className="zq-section-note">The address needs https, a public name and a trusted certificate.</p>
      <label className="zq-check">
        <input type="checkbox" checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
        <span>Enabled. While it is off, events wait and are sent when you turn it back on.</span>
      </label>
      {error && <p className="zq-form-error" role="alert">{error}</p>}
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? 'Saving…' : editing ? 'Save changes' : 'Add export'}</button>
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={saving}>Cancel</button>
      </div>
    </form>
  );
}

/** Where the organization's audit events are sent: Splunk or a signed webhook. Admins only, like the page it is on. */
export default function AuditExportsCard({ triggerToast }: { triggerToast?: TriggerToast }) {
  const [items, setItems] = useState<AuditExport[] | null>(null);
  const [error, setError] = useState('');
  const [open, setOpen] = useState<AuditExport | 'new' | null>(null);
  const [busy, setBusy] = useState('');
  const [secret, setSecret] = useState('');

  const load = useCallback(async () => {
    try {
      setItems((await getJson<{ exports?: AuditExport[] }>(BASE)).exports ?? []);
      setError('');
    } catch (err) {
      setError(messageOf(err));
    }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const { sort, onSort, page } = useLocalTable(items, SORT_BY, { key: 'name', desc: false }, 20);
  const show = (item: AuditExport | 'new') => {
    setSecret('');
    setOpen(item);
  };

  const run = async (item: AuditExport, action: () => Promise<void>) => {
    setBusy(item.id);
    try {
      await action();
      load();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setBusy('');
    }
  };
  const test = (item: AuditExport) => run(item, async () => {
    const result = await request<{ delivered: boolean; error: string | null }>(`${BASE}/${item.id}/test`, 'Could not send the test event.', 'POST');
    if (result.delivered) triggerToast?.(`"${item.name}" accepted the test event.`, 'success');
    else triggerToast?.(`The test event to "${item.name}" failed: ${result.error}`, 'error');
  });
  const remove = (item: AuditExport) => run(item, async () => {
    await request(`${BASE}/${item.id}`, 'Could not delete the audit export.', 'DELETE');
    triggerToast?.(`Audit export "${item.name}" deleted.`, 'info');
    setOpen((o) => (o !== 'new' && o?.id === item.id ? null : o));
  });

  const columns: Column<AuditExport>[] = [
    { key: 'name', title: 'Name', sort: 'asc', cell: (i) => i.name },
    { key: 'to', title: 'Sends to', cell: (i) => <div>{KIND_LABELS[i.kind]}<div className="zq-inc-muted">{i.url_hint}{i.splunk_index && `, index ${i.splunk_index}`}</div></div> },
    { key: 'status', title: 'Status', cell: (i) => <Status item={i} /> },
    { key: 'sent', title: 'Last sent', sort: 'desc', className: 'zq-table-short', cell: (i) => (i.last_success_at ? formatTime(i.last_success_at) : 'Nothing sent yet') },
    {
      key: 'actions', title: 'Actions', cell: (i) => (
        <div className="zq-row-actions">
          <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => test(i)} disabled={busy === i.id} aria-label={`Send a test to ${i.name}`}><Send size={12} aria-hidden="true" /> Send a test</button>
          <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => show(i)} aria-label={`Edit ${i.name}`}><Pencil size={12} aria-hidden="true" /> Edit</button>
          <ConfirmButton action="Delete" name={i.name} what={`New entries are no longer sent to ${i.name}. The audit log here stays complete.`} onConfirm={() => remove(i)} disabled={busy === i.id} />
        </div>
      ),
    },
  ];

  return (
    <FleetTable expected={2}
      title="Send to your security tools" name="audit exports" clusters={NONE} list={{ ...page, error, reload: load }} columns={columns} rowKey={(i) => i.id} sort={sort} onSort={onSort}
      note="Sends every audit entry to Splunk or a signed webhook, in order, within about 15 seconds. If the receiver is down, entries wait and are sent when it is back."
      empty="The audit log isn’t sent anywhere yet."
      above={(
        <>
          {secret && (
            <OneTimeSecret title="Signing secret" value={secret} testId="audit-export-secret" onDone={() => setSecret('')}>
              Check <code>X-Zelqora-Signature: sha256=…</code> on each request: an HMAC-SHA256 of <code>&lt;X-Zelqora-Timestamp&gt;.&lt;body&gt;</code> with
              this secret.
            </OneTimeSecret>
          )}
          {open && (
            <ExportForm
              key={open === 'new' ? 'new' : open.id} editing={open === 'new' ? null : open}
              onSaved={(value) => { setSecret(value || ''); setOpen(null); load(); }} onCancel={() => setOpen(null)}
            />
          )}
        </>
      )}
    >
      {!open && <button type="button" className="btn btn-secondary" onClick={() => show('new')}><Plus size={15} aria-hidden="true" /> Add export</button>}
    </FleetTable>
  );
}
