import { useCallback, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Check, Copy, Pencil, Plus, Send, Trash2 } from 'lucide-react';
import { apiFetch } from '../api/client';
import { formatApiError } from './MfaEnrollment';
import type { AuditExport } from '../types/api';

type ToastType = 'info' | 'success' | 'warning' | 'error';
type Kind = AuditExport['kind'];

export interface AuditExportsCardProps {
  triggerToast?: (msg: string, type?: ToastType) => void;
}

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

const formatTime = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : '');

/** Calls the exports API. Resolves with the answer's body, or throws an Error whose message can be shown. */
async function call<T>(path: string, fallback: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await apiFetch(BASE + path, init);
  } catch {
    throw new Error(fallback);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(formatApiError(data.detail) || fallback);
  return data as T;
}

const messageOf = (err: unknown) => (err instanceof Error ? err.message : String(err));

function Status({ item }: { item: AuditExport }) {
  const waiting = item.pending > 0 ? `${item.pending.toLocaleString()} ${item.pending === 1 ? 'event' : 'events'} waiting` : '';
  return (
    <>
      {!item.enabled && <span className="zq-alertdest-muted">Paused{waiting && `, ${waiting}`}</span>}
      {item.enabled && item.last_error && (
        <p className="zq-alertdest-bad">
          {item.last_error} {waiting && `${waiting}. `}
          {item.next_attempt_at && `Next try ${formatTime(item.next_attempt_at)}.`}
        </p>
      )}
      {item.enabled && !item.last_error && <span className="zq-alertdest-ok">{waiting ? `Sending: ${waiting}` : 'Up to date'}</span>}
      <div className="zq-alertdest-muted">{item.last_success_at ? `Last sent ${formatTime(item.last_success_at)}` : 'Nothing sent yet'}</div>
    </>
  );
}

/** Where the organization's audit events are sent: Splunk or a signed webhook. Admins only, like the page it is on. */
export default function AuditExportsCard({ triggerToast }: AuditExportsCardProps) {
  const [items, setItems] = useState<AuditExport[] | null>(null);
  const [loadError, setLoadError] = useState('');
  const [editing, setEditing] = useState<AuditExport | null>(null); // the export being changed; null while adding one
  const [form, setForm] = useState<FormValues | null>(null);
  const [formError, setFormError] = useState('');
  const [busy, setBusy] = useState('');
  const [confirmDelete, setConfirmDelete] = useState('');
  const [issuedSecret, setIssuedSecret] = useState('');
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await call<{ exports?: AuditExport[] }>('', 'Could not load the audit exports.');
      setItems(data.exports ?? []);
      setLoadError('');
    } catch (err) {
      setLoadError(messageOf(err));
    }
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const set = (changes: Partial<FormValues>) => setForm((f) => f && { ...f, ...changes });

  const open = (item: AuditExport | null) => {
    setEditing(item);
    setForm(item ? { ...EMPTY_FORM, name: item.name, kind: item.kind, splunk_index: item.splunk_index ?? '', enabled: item.enabled } : EMPTY_FORM);
    setFormError('');
    setIssuedSecret('');
  };

  const save = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!form) return;
    const { kind, start, url, splunk_token, splunk_index, ...common } = form;
    const body = {
      ...common,
      ...(url.trim() && { url }),
      ...(kind === 'splunk' && { splunk_index, ...(splunk_token.trim() && { splunk_token }) }),
      ...(!editing && { kind, start }),
    };
    setBusy('save');
    setFormError('');
    try {
      const saved = await call<AuditExport & { signing_secret?: string }>(editing ? `/${editing.id}` : '', 'Could not save the audit export.', {
        method: editing ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      setIssuedSecret(saved.signing_secret ?? '');
      setCopied(false);
      setForm(null);
      load();
    } catch (err) {
      setFormError(messageOf(err));
    } finally {
      setBusy('');
    }
  };

  const test = async (item: AuditExport) => {
    setBusy(item.id);
    try {
      const result = await call<{ delivered: boolean; error: string | null }>(`/${item.id}/test`, 'Could not send the test event.', { method: 'POST' });
      if (result.delivered) triggerToast?.(`"${item.name}" accepted the test event.`, 'success');
      else triggerToast?.(`The test event to "${item.name}" failed: ${result.error}`, 'error');
      load();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setBusy('');
    }
  };

  const remove = async (item: AuditExport) => {
    setBusy(item.id);
    try {
      await call(`/${item.id}`, 'Could not delete the audit export.', { method: 'DELETE' });
      triggerToast?.(`Audit export "${item.name}" deleted.`, 'info');
      load();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setBusy('');
      setConfirmDelete('');
    }
  };

  const copySecret = () => {
    navigator.clipboard?.writeText(issuedSecret).then(() => setCopied(true)).catch(() => setCopied(false));
  };

  const splunk = form?.kind === 'splunk';

  return (
    <section className="zq-alertdest zq-auditexport" aria-labelledby="zq-auditexport-title">
      <div className="zq-alertdest-head">
        <div>
          <h3 id="zq-auditexport-title" className="zq-alertdest-title">
            <Send size={18} aria-hidden="true" />
            Send to your security tools
          </h3>
          <p className="zq-alertdest-sub">
            Sends every audit event to Splunk or a signed webhook, in order, within about 15 seconds. If the receiver is down, events wait and
            are sent when it is back.
          </p>
        </div>
        {!form && (
          <button type="button" className="btn btn-secondary" onClick={() => open(null)}>
            <Plus size={15} aria-hidden="true" />
            <span>Add export</span>
          </button>
        )}
      </div>

      {issuedSecret && (
        <div className="zq-alertdest-secret" role="status">
          <div className="zq-alertdest-secret-title">Signing secret. Copy it now: it won&apos;t be shown again.</div>
          <div className="zq-code-row">
            <code data-testid="audit-export-secret">{issuedSecret}</code>
            <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={copySecret}>
              {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
          </div>
          <p className="zq-alertdest-muted">
            Check <code>X-Zelqora-Signature: sha256=…</code> on each request: an HMAC-SHA256 of <code>&lt;X-Zelqora-Timestamp&gt;.&lt;body&gt;</code> with
            this secret.
          </p>
          <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => setIssuedSecret('')}>
            Done
          </button>
        </div>
      )}

      {form && (
        <form className="zq-alertdest-form" onSubmit={save} aria-label={editing ? `Edit ${editing.name}` : 'New audit export'}>
          <div className="zq-alertdest-grid">
            <div>
              <label className="form-label" htmlFor="auditexport-name">Name</label>
              <input
                id="auditexport-name" className="form-input" required maxLength={80} placeholder="e.g. Security team Splunk"
                value={form.name} onChange={(e) => set({ name: e.target.value })}
              />
            </div>
            <div>
              <label className="form-label" htmlFor="auditexport-kind">Send to</label>
              <select
                id="auditexport-kind" className="form-input" disabled={editing !== null}
                value={form.kind} onChange={(e) => set({ kind: e.target.value as Kind })}
              >
                {Object.entries(KIND_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </div>
            <div className="zq-alertdest-wide">
              <label className="form-label" htmlFor="auditexport-url">{splunk ? 'HTTP Event Collector address' : 'Webhook URL'}</label>
              <input
                id="auditexport-url" className="form-input" type="url" autoComplete="off" required={!editing} maxLength={2048}
                placeholder={editing ? `Leave empty to keep ${editing.url_hint}` : splunk ? 'https://splunk.example.com:8088' : 'https://siem.example.com/zelqora'}
                value={form.url} onChange={(e) => set({ url: e.target.value })}
              />
              <p className="zq-alertdest-muted">Needs https, a public address and a trusted certificate.</p>
            </div>
            {splunk && (
              <>
                <div>
                  <label className="form-label" htmlFor="auditexport-token">Token</label>
                  <input
                    id="auditexport-token" className="form-input" type="password" autoComplete="off" required={!editing} maxLength={200}
                    placeholder={editing ? 'Leave empty to keep the current one' : ''}
                    value={form.splunk_token} onChange={(e) => set({ splunk_token: e.target.value })}
                  />
                </div>
                <div>
                  <label className="form-label" htmlFor="auditexport-index">Index (optional)</label>
                  <input
                    id="auditexport-index" className="form-input" maxLength={80} placeholder="The token's default index"
                    value={form.splunk_index} onChange={(e) => set({ splunk_index: e.target.value })}
                  />
                </div>
              </>
            )}
            {!editing && (
              <div>
                <label className="form-label" htmlFor="auditexport-start">Start with</label>
                <select
                  id="auditexport-start" className="form-input"
                  value={form.start} onChange={(e) => set({ start: e.target.value as FormValues['start'] })}
                >
                  <option value="now">New events only</option>
                  <option value="beginning">The whole audit log</option>
                </select>
              </div>
            )}
          </div>
          <label className="zq-alertdest-check">
            <input type="checkbox" checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
            Enabled. While it is off, events wait and are sent when you turn it back on.
          </label>
          {formError && <p className="zq-alertdest-bad" role="alert">{formError}</p>}
          <div className="zq-alertdest-actions">
            <button type="submit" className="btn btn-primary" disabled={busy === 'save'}>
              {busy === 'save' ? 'Saving…' : editing ? 'Save changes' : 'Add export'}
            </button>
            <button type="button" className="btn btn-secondary" onClick={() => setForm(null)} disabled={busy === 'save'}>Cancel</button>
          </div>
        </form>
      )}

      {loadError && <p className="zq-alertdest-bad" role="alert">{loadError}</p>}

      {items !== null && items.length > 0 && (
        <div className="zq-table-shell">
          <table className="data-table zq-alertdest-table">
            <thead>
              <tr><th>Name</th><th>Sends to</th><th>Status</th><th>Actions</th></tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id} data-testid={`audit-export-${item.id}`}>
                  <td><strong>{item.name}</strong></td>
                  <td>
                    {KIND_LABELS[item.kind]}
                    <div className="zq-alertdest-muted">{item.url_hint}{item.splunk_index && `, index ${item.splunk_index}`}</div>
                  </td>
                  <td><Status item={item} /></td>
                  <td>
                    <div className="zq-alertdest-actions">
                      <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => test(item)} disabled={busy === item.id}>
                        <Send size={12} aria-hidden="true" />
                        <span>Send test event</span>
                      </button>
                      <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => open(item)}>
                        <Pencil size={12} aria-hidden="true" />
                        <span>Edit</span>
                      </button>
                      {confirmDelete === item.id ? (
                        <>
                          <button type="button" className="btn btn-secondary zq-alertdest-btn-sm zq-alertdest-danger" onClick={() => remove(item)} disabled={busy === item.id}>
                            Confirm delete
                          </button>
                          <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => setConfirmDelete('')}>Keep</button>
                        </>
                      ) : (
                        <button type="button" className="btn btn-secondary zq-alertdest-btn-sm zq-alertdest-danger" onClick={() => setConfirmDelete(item.id)}>
                          <Trash2 size={12} aria-hidden="true" />
                          <span>Delete</span>
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
