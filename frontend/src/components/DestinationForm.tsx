import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { request } from '../api/request';
import type { FleetCluster } from '../hooks/useClusters';
import { messageOf } from '../utils/incidents';

export interface AlertDestination {
  id: string;
  name: string;
  channel: string;
  /** Part of the target: the server never sends the whole. */
  target_hint?: string;
  min_severity: string;
  all_clusters: boolean;
  cluster_ids?: string[];
  events?: string[];
  persona: string;
  enabled: boolean;
  last_delivery_at?: string | null;
  last_delivery_ok?: boolean | null;
  last_delivery_error?: string | null;
}

export const DESTINATIONS = '/api/v1/alerts/destinations';
export const CHANNELS: Record<string, string> = { slack: 'Slack', teams: 'Microsoft Teams', discord: 'Discord', webhook: 'Signed webhook', email: 'Email' };
export const EVENTS: Record<string, string> = { incident: 'Incidents', agent_offline: 'Agent offline' };
export const SEVERITIES: Record<string, string> = { INFO: 'Info', WARNING: 'Warning', HIGH: 'High', CRITICAL: 'Critical' };
const STYLES: Record<string, string> = { standard: 'Plain', executive: 'Executive', devops_witty: 'Casual' };
const TARGETS: Record<string, string> = {
  slack: 'https://hooks.slack.com/services/…',
  teams: 'https://…webhook.office.com/…',
  discord: 'https://discord.com/api/webhooks/…',
  webhook: 'https://alerts.example.com/zelqora',
  email: 'oncall@example.com, sre@example.com',
};
const NEW = {
  name: '', channel: 'slack', target: '', min_severity: 'WARNING', all_clusters: true, cluster_ids: [] as string[], events: Object.keys(EVENTS),
  persona: 'standard', enabled: true,
};
type Values = typeof NEW;

const options = (names: Record<string, string>) => Object.entries(names).map(([value, label]) => <option key={value} value={value}>{label}</option>);
const toggled = (list: string[], item: string) => (list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);

function problemWith(v: Values, original: AlertDestination | null): string {
  if (!v.name.trim()) return 'Give the destination a name.';
  if (!v.target.trim() && original?.channel !== v.channel) return original ? 'Changing the channel needs a new target.' : 'A target is required.';
  if (v.events.length === 0) return 'Choose at least one event.';
  if (!v.all_clusters && v.cluster_ids.length === 0) return 'Choose at least one cluster, or send alerts for all clusters.';
  return '';
}

export interface DestinationFormProps {
  /** The one to change; null to add one. */
  original: AlertDestination | null;
  clusters: FleetCluster[];
  emailAvailable: boolean;
  /** `secret`: a new signed webhook's, which the server shows once. */
  onSaved: (name: string, secret?: string) => void;
  onCancel: () => void;
}

/** Adds a place alerts are sent to, or changes one. */
export default function DestinationForm({ original, clusters, emailAvailable, onSaved, onCancel }: DestinationFormProps) {
  const [v, setV] = useState<Values>(() => (original
    ? {
      name: original.name, channel: original.channel, target: '', min_severity: original.min_severity, all_clusters: original.all_clusters,
      cluster_ids: original.cluster_ids || [], events: original.events || [], persona: original.persona, enabled: original.enabled,
    }
    : NEW));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => first.current?.focus(), []);
  const set = (changes: Partial<Values>) => setV((prev) => ({ ...prev, ...changes }));

  const save = async (e: FormEvent) => {
    e.preventDefault();
    const problem = problemWith(v, original);
    setError(problem);
    if (problem) return;
    const { target, ...rest } = v;
    const name = v.name.trim();
    setSaving(true);
    try {
      const saved = await request<{ signing_secret?: string }>(
        original ? `${DESTINATIONS}/${encodeURIComponent(original.id)}` : DESTINATIONS, 'Could not save the alert destination.', original ? 'PUT' : 'POST',
        { ...rest, name, cluster_ids: v.all_clusters ? [] : v.cluster_ids, ...(target.trim() && { target: target.trim() }) }
      );
      onSaved(name, saved.signing_secret);
    } catch (err) {
      setError(messageOf(err));
      setSaving(false);
    }
  };

  const channels = Object.entries(CHANNELS).map(([value, label]) => {
    const missing = value === 'email' && !emailAvailable;
    return <option key={value} value={value} disabled={missing && original?.channel !== 'email'}>{missing ? `${label} (no SMTP server configured)` : label}</option>;
  });

  return (
    <form className="zq-inline-form" onSubmit={save} aria-label={original ? 'Edit alert destination' : 'New alert destination'}>
      <div className="zq-tiles zq-tiles--fields">
        <label className="zq-field">
          <span>Name</span>
          <input ref={first} className="form-input" maxLength={80} placeholder="e.g. On-call Slack" value={v.name} onChange={(e) => set({ name: e.target.value })} />
        </label>
        <label className="zq-field">
          <span>Channel</span>
          <select className="form-input" value={v.channel} onChange={(e) => set({ channel: e.target.value })}>{channels}</select>
        </label>
        <label className="zq-field">
          <span>{v.channel === 'email' ? 'Recipients' : 'Webhook URL'}</span>
          <input
            className="form-input" type={v.channel === 'email' ? 'text' : 'password'} autoComplete="off" value={v.target}
            placeholder={original?.channel === v.channel ? `Leave empty to keep ${original.target_hint || 'the current one'}` : TARGETS[v.channel]}
            onChange={(e) => set({ target: e.target.value })}
          />
        </label>
        <label className="zq-field">
          <span>Minimum severity</span>
          <select className="form-input" value={v.min_severity} onChange={(e) => set({ min_severity: e.target.value })}>{options(SEVERITIES)}</select>
        </label>
        <label className="zq-field">
          <span>Message style</span>
          <select className="form-input" value={v.persona} onChange={(e) => set({ persona: e.target.value })}>{options(STYLES)}</select>
        </label>
      </div>
      <div className="zq-tiles zq-tiles--fields">
        <fieldset className="zq-fieldset">
          <legend>Events</legend>
          {Object.entries(EVENTS).map(([value, label]) => (
            <label key={value} className="zq-check">
              <input type="checkbox" checked={v.events.includes(value)} onChange={() => set({ events: toggled(v.events, value) })} />
              <span>{label}</span>
            </label>
          ))}
        </fieldset>
        <fieldset className="zq-fieldset">
          <legend>Clusters</legend>
          <label className="zq-check">
            <input type="checkbox" checked={v.all_clusters} onChange={(e) => set({ all_clusters: e.target.checked })} />
            <span>All clusters, including ones added later</span>
          </label>
          {!v.all_clusters && clusters.length === 0 && <p className="zq-section-note">No clusters are connected yet.</p>}
          {!v.all_clusters && clusters.map(({ id = '', name }) => (
            <label key={id} className="zq-check">
              <input type="checkbox" checked={v.cluster_ids.includes(id)} onChange={() => set({ cluster_ids: toggled(v.cluster_ids, id) })} />
              <span>{name || id}</span>
            </label>
          ))}
        </fieldset>
        <fieldset className="zq-fieldset">
          <legend>State</legend>
          <label className="zq-check">
            <input type="checkbox" checked={v.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
            <span>Enabled</span>
          </label>
        </fieldset>
      </div>
      {error && <p className="zq-form-error" role="alert">{error}</p>}
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? 'Saving…' : original ? 'Save changes' : 'Add destination'}</button>
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={saving}>Cancel</button>
      </div>
    </form>
  );
}
