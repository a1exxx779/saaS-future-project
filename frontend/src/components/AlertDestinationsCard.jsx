import React, { useState, useEffect, useCallback } from 'react';
import { Send, Plus, Trash2, Pencil, Copy, Check, X } from 'lucide-react';
import { apiFetch } from '../api/client';
import { soundFx } from '../utils/audioFx';

// Server-side checks decide (viewer < operator < admin); the role only hides buttons that would be refused.
const ROLE_LEVELS = { viewer: 0, operator: 1, admin: 2 };

const CHANNEL_LABELS = {
  slack: 'Slack',
  teams: 'Microsoft Teams',
  discord: 'Discord',
  webhook: 'Signed webhook',
  email: 'Email',
};

const TARGET_PLACEHOLDERS = {
  slack: 'https://hooks.slack.com/services/…',
  teams: 'https://…webhook.office.com/…',
  discord: 'https://discord.com/api/webhooks/…',
  webhook: 'https://alerts.example.com/zelqora',
  email: 'oncall@example.com, sre@example.com',
};

const SEVERITIES = ['INFO', 'WARNING', 'HIGH', 'CRITICAL'];
const EVENT_LABELS = { incident: 'Incidents', agent_offline: 'Agent offline' };
const MESSAGE_STYLES = { devops_witty: 'Casual', executive: 'Executive', standard: 'Plain' };

const emptyForm = () => ({
  name: '',
  channel: 'slack',
  target: '',
  min_severity: 'WARNING',
  all_clusters: true,
  cluster_ids: [],
  events: ['incident', 'agent_offline'],
  persona: 'standard',
  enabled: true,
});

async function errorDetail(res, fallback) {
  const data = await res.json().catch(() => ({}));
  if (typeof data.detail === 'string') return data.detail;
  if (Array.isArray(data.detail) && data.detail[0]?.msg) return data.detail[0].msg;
  return fallback;
}

function formatTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString();
}

export default function AlertDestinationsCard({ clusters = [], user = null, triggerToast }) {
  const roleLevel = ROLE_LEVELS[String(user?.role || 'viewer').toLowerCase()] ?? 0;
  const canEdit = roleLevel >= ROLE_LEVELS.admin;
  const canTest = roleLevel >= ROLE_LEVELS.operator;

  const [destinations, setDestinations] = useState([]);
  const [emailAvailable, setEmailAvailable] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [form, setForm] = useState(null); // { id: string|null, original: object|null, values: {...} }
  const [formError, setFormError] = useState('');
  const [saving, setSaving] = useState(false);
  const [issuedSecret, setIssuedSecret] = useState(null);
  const [copied, setCopied] = useState(false);
  const [testingId, setTestingId] = useState(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);

  const toast = useCallback((msg, type) => { if (triggerToast) triggerToast(msg, type); }, [triggerToast]);

  const load = useCallback(async () => {
    try {
      const [capsRes, listRes] = await Promise.all([
        apiFetch('/api/v1/alerts/capabilities'),
        apiFetch('/api/v1/alerts/destinations'),
      ]);
      if (capsRes.ok) {
        const caps = await capsRes.json();
        setEmailAvailable(Boolean(caps.email_available));
      }
      if (listRes.ok) {
        const data = await listRes.json();
        setDestinations(Array.isArray(data.destinations) ? data.destinations : []);
        setLoadError('');
      } else {
        setLoadError(await errorDetail(listRes, 'Could not load alert destinations.'));
      }
    } catch {
      setLoadError('Could not load alert destinations.');
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const clusterName = (id) => clusters.find((c) => c.id === id)?.name || id;

  const openCreate = () => {
    soundFx.playClick();
    setFormError('');
    setIssuedSecret(null);
    setForm({ id: null, original: null, values: emptyForm() });
  };

  const openEdit = (dest) => {
    soundFx.playClick();
    setFormError('');
    setIssuedSecret(null);
    setForm({
      id: dest.id,
      original: dest,
      values: {
        name: dest.name,
        channel: dest.channel,
        target: '',
        min_severity: dest.min_severity,
        all_clusters: dest.all_clusters,
        cluster_ids: dest.cluster_ids || [],
        events: dest.events || [],
        persona: dest.persona,
        enabled: dest.enabled,
      },
    });
  };

  const setField = (key, value) => setForm((f) => ({ ...f, values: { ...f.values, [key]: value } }));

  const toggleInList = (key, item) => setForm((f) => {
    const list = f.values[key];
    const next = list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
    return { ...f, values: { ...f.values, [key]: next } };
  });

  const handleSave = async (e) => {
    e.preventDefault();
    if (!form) return;
    const v = form.values;
    const isEdit = Boolean(form.id);
    const channelChanged = isEdit && form.original.channel !== v.channel;
    if (!v.name.trim()) return setFormError('Give the destination a name.');
    if ((!isEdit || channelChanged) && !v.target.trim()) {
      return setFormError(channelChanged ? 'Changing the channel needs a new target.' : 'A target is required.');
    }
    if (v.events.length === 0) return setFormError('Choose at least one event.');
    if (!v.all_clusters && v.cluster_ids.length === 0) return setFormError('Choose at least one cluster, or send alerts for all clusters.');

    const body = {
      name: v.name.trim(),
      channel: v.channel,
      min_severity: v.min_severity,
      all_clusters: v.all_clusters,
      cluster_ids: v.all_clusters ? [] : v.cluster_ids,
      events: v.events,
      persona: v.persona,
      enabled: v.enabled,
    };
    if (v.target.trim()) body.target = v.target.trim();

    setSaving(true);
    setFormError('');
    try {
      const res = await apiFetch(isEdit ? `/api/v1/alerts/destinations/${encodeURIComponent(form.id)}` : '/api/v1/alerts/destinations', {
        method: isEdit ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        setFormError(await errorDetail(res, 'Could not save the alert destination.'));
        return;
      }
      const data = await res.json().catch(() => ({}));
      if (data.signing_secret) setIssuedSecret({ name: body.name, secret: data.signing_secret });
      setForm(null);
      toast(isEdit ? `Alert destination "${body.name}" updated.` : `Alert destination "${body.name}" added.`, 'success');
      load();
    } catch {
      setFormError('Could not save the alert destination.');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (dest) => {
    soundFx.playClick();
    setConfirmDeleteId(null);
    try {
      const res = await apiFetch(`/api/v1/alerts/destinations/${encodeURIComponent(dest.id)}`, { method: 'DELETE' });
      if (res.ok) {
        toast(`Alert destination "${dest.name}" deleted.`, 'info');
        load();
      } else {
        toast(await errorDetail(res, 'Could not delete the alert destination.'), 'error');
      }
    } catch {
      toast('Could not delete the alert destination.', 'error');
    }
  };

  const handleTest = async (dest) => {
    soundFx.playClick();
    setTestingId(dest.id);
    try {
      const res = await apiFetch(`/api/v1/alerts/destinations/${encodeURIComponent(dest.id)}/test`, { method: 'POST' });
      if (!res.ok) {
        toast(await errorDetail(res, 'Could not send the test message.'), 'error');
      } else {
        const data = await res.json().catch(() => ({}));
        if (data.delivered) toast(`Test message delivered to "${dest.name}".`, 'success');
        else toast(`Test message to "${dest.name}" failed: ${data.error || 'unknown error'}`, 'error');
      }
      load();
    } catch {
      toast('Could not send the test message.', 'error');
    } finally {
      setTestingId(null);
    }
  };

  const copySecret = () => {
    if (navigator?.clipboard?.writeText) navigator.clipboard.writeText(issuedSecret.secret).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const describeScope = (dest) => {
    if (dest.all_clusters) return 'All clusters';
    if (!dest.cluster_ids?.length) return 'No clusters';
    return dest.cluster_ids.map(clusterName).join(', ');
  };

  const renderDeliveryStatus = (dest) => {
    if (!dest.last_delivery_at) return <span className="zq-alertdest-muted">Nothing sent yet</span>;
    if (dest.last_delivery_ok) {
      return <span className="zq-alertdest-ok">Delivered {formatTime(dest.last_delivery_at)}</span>;
    }
    return (
      <span className="zq-alertdest-bad" title={dest.last_delivery_error || ''}>
        Failed {formatTime(dest.last_delivery_at)}
        {dest.last_delivery_error ? `: ${dest.last_delivery_error}` : ''}
      </span>
    );
  };

  const v = form?.values;
  const editingChannelChanged = Boolean(form?.id && form.original.channel !== v?.channel);

  return (
    <section className="zq-alertdest" aria-labelledby="zq-alertdest-title">
      <div className="zq-alertdest-head">
        <div>
          <h4 id="zq-alertdest-title" className="zq-alertdest-title">
            <Send size={18} aria-hidden="true" />
            2. Alert destinations
          </h4>
          <p className="zq-alertdest-sub">
            Where this organization's incidents and agent-offline alerts are sent: Slack, Teams, Discord, a signed webhook or email.
            Each destination has its own minimum severity, events and clusters. Targets are stored encrypted and never shown again.
          </p>
        </div>
        {canEdit && !form && (
          <button type="button" className="btn btn-primary" onClick={openCreate}>
            <Plus size={15} />
            <span>Add destination</span>
          </button>
        )}
      </div>

      {!canEdit && (
        <p className="zq-alertdest-muted">Only an organization admin can add, change or delete alert destinations.</p>
      )}

      {issuedSecret && (
        <div className="zq-alertdest-secret" role="status">
          <div className="zq-alertdest-secret-title">
            Signing secret for {issuedSecret.name}. Copy it now: it won't be shown again.
          </div>
          <div className="zq-code-row">
            <code data-testid="alert-signing-secret">{issuedSecret.secret}</code>
            <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={copySecret}>
              {copied ? <Check size={12} /> : <Copy size={12} />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
          </div>
          <p className="zq-alertdest-muted">
            Each request carries <code>X-Zelqora-Timestamp</code> and <code>X-Zelqora-Signature: sha256=…</code>, an HMAC-SHA256 of
            {' '}<code>&lt;timestamp&gt;.&lt;body&gt;</code> with this secret.
          </p>
          <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => setIssuedSecret(null)}>
            <X size={12} />
            <span>Done</span>
          </button>
        </div>
      )}

      {form && (
        <form className="zq-alertdest-form" onSubmit={handleSave} aria-label={form.id ? 'Edit alert destination' : 'New alert destination'}>
          <div className="zq-alertdest-grid">
            <div>
              <label className="form-label" htmlFor="alertdest-name">Name</label>
              <input
                id="alertdest-name"
                type="text"
                className="form-input"
                maxLength={80}
                placeholder="e.g. On-call Slack"
                value={v.name}
                onChange={(e) => setField('name', e.target.value)}
              />
            </div>
            <div>
              <label className="form-label" htmlFor="alertdest-channel">Channel</label>
              <select
                id="alertdest-channel"
                className="form-input"
                value={v.channel}
                onChange={(e) => setField('channel', e.target.value)}
              >
                {Object.entries(CHANNEL_LABELS).map(([key, label]) => (
                  <option key={key} value={key} disabled={key === 'email' && !emailAvailable && form.original?.channel !== 'email'}>
                    {key === 'email' && !emailAvailable ? `${label} (no SMTP server configured)` : label}
                  </option>
                ))}
              </select>
            </div>
            <div className="zq-alertdest-wide">
              <label className="form-label" htmlFor="alertdest-target">
                {v.channel === 'email' ? 'Recipients' : 'Webhook URL'}
              </label>
              <input
                id="alertdest-target"
                type={v.channel === 'email' ? 'text' : 'password'}
                autoComplete="off"
                className="form-input"
                placeholder={
                  form.id && !editingChannelChanged
                    ? `Leave blank to keep the current target (${form.original.target_hint || 'hidden'})`
                    : TARGET_PLACEHOLDERS[v.channel]
                }
                value={v.target}
                onChange={(e) => setField('target', e.target.value)}
              />
            </div>
            <div>
              <label className="form-label" htmlFor="alertdest-severity">Minimum severity</label>
              <select
                id="alertdest-severity"
                className="form-input"
                value={v.min_severity}
                onChange={(e) => setField('min_severity', e.target.value)}
              >
                {SEVERITIES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </div>
            <div>
              <label className="form-label" htmlFor="alertdest-persona">Message style</label>
              <select
                id="alertdest-persona"
                className="form-input"
                value={v.persona}
                onChange={(e) => setField('persona', e.target.value)}
              >
                {Object.entries(MESSAGE_STYLES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </div>
          </div>

          <fieldset className="zq-alertdest-fieldset">
            <legend className="form-label">Events</legend>
            {Object.entries(EVENT_LABELS).map(([key, label]) => (
              <label key={key} className="zq-alertdest-check">
                <input type="checkbox" checked={v.events.includes(key)} onChange={() => toggleInList('events', key)} />
                {label}
              </label>
            ))}
          </fieldset>

          <fieldset className="zq-alertdest-fieldset">
            <legend className="form-label">Clusters</legend>
            <label className="zq-alertdest-check">
              <input type="checkbox" checked={v.all_clusters} onChange={(e) => setField('all_clusters', e.target.checked)} />
              All clusters, including ones added later
            </label>
            {!v.all_clusters && (
              clusters.length === 0 ? (
                <p className="zq-alertdest-muted">No clusters are connected yet.</p>
              ) : (
                clusters.map((c) => (
                  <label key={c.id} className="zq-alertdest-check">
                    <input type="checkbox" checked={v.cluster_ids.includes(c.id)} onChange={() => toggleInList('cluster_ids', c.id)} />
                    {c.name || c.id}
                  </label>
                ))
              )
            )}
          </fieldset>

          <label className="zq-alertdest-check">
            <input type="checkbox" checked={v.enabled} onChange={(e) => setField('enabled', e.target.checked)} />
            Enabled
          </label>

          {formError && <p className="zq-alertdest-bad" role="alert">{formError}</p>}

          <div className="zq-alertdest-actions">
            <button type="submit" className="btn btn-primary" disabled={saving}>
              <span>{saving ? 'Saving…' : (form.id ? 'Save changes' : 'Add destination')}</span>
            </button>
            <button type="button" className="btn btn-secondary" onClick={() => { setForm(null); setFormError(''); }} disabled={saving}>
              <span>Cancel</span>
            </button>
          </div>
        </form>
      )}

      {loadError && <p className="zq-alertdest-bad" role="alert">{loadError}</p>}

      {!loadError && destinations.length === 0 && !form && (
        <p className="zq-alertdest-muted">No alert destinations yet. Alerts are only shown in the app until one is added.</p>
      )}

      {destinations.length > 0 && (
        <div className="zq-table-shell">
          <table className="data-table zq-alertdest-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Channel</th>
                <th>Sends</th>
                <th>Clusters</th>
                <th>Last delivery</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {destinations.map((dest) => (
                <tr key={dest.id} data-testid={`alert-destination-${dest.id}`}>
                  <td>
                    <strong>{dest.name}</strong>
                    {!dest.enabled && <span className="badge badge-offline zq-alertdest-badge">Paused</span>}
                  </td>
                  <td>
                    {CHANNEL_LABELS[dest.channel] || dest.channel}
                    {dest.target_hint && <div className="zq-alertdest-muted">{dest.target_hint}</div>}
                  </td>
                  <td>
                    {(dest.events || []).map((ev) => EVENT_LABELS[ev] || ev).join(', ')}
                    <div className="zq-alertdest-muted">{dest.min_severity} and above</div>
                  </td>
                  <td>{describeScope(dest)}</td>
                  <td>{renderDeliveryStatus(dest)}</td>
                  <td>
                    <div className="zq-alertdest-actions">
                      {canTest && (
                        <button
                          type="button"
                          className="btn btn-secondary zq-alertdest-btn-sm"
                          onClick={() => handleTest(dest)}
                          disabled={testingId === dest.id}
                        >
                          <Send size={12} />
                          <span>{testingId === dest.id ? 'Sending…' : 'Test'}</span>
                        </button>
                      )}
                      {canEdit && (
                        <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => openEdit(dest)}>
                          <Pencil size={12} />
                          <span>Edit</span>
                        </button>
                      )}
                      {canEdit && (confirmDeleteId === dest.id ? (
                        <>
                          <button type="button" className="btn btn-secondary zq-alertdest-btn-sm zq-alertdest-danger" onClick={() => handleDelete(dest)}>
                            <span>Confirm delete</span>
                          </button>
                          <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => setConfirmDeleteId(null)}>
                            <span>Keep</span>
                          </button>
                        </>
                      ) : (
                        <button type="button" className="btn btn-secondary zq-alertdest-btn-sm zq-alertdest-danger" onClick={() => setConfirmDeleteId(dest.id)}>
                          <Trash2 size={12} />
                          <span>Delete</span>
                        </button>
                      ))}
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
