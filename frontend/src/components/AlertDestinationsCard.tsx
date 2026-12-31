import { useCallback, useEffect, useState } from 'react';
import { Pencil, Plus, Send } from 'lucide-react';
import { getJson } from '../api/fleetLists';
import { request } from '../api/request';
import type { FleetCluster } from '../hooks/useClusters';
import { useLocalTable } from '../hooks/useLocalTable';
import type { TriggerToast } from '../hooks/useToast';
import { soundFx } from '../utils/audioFx';
import { formatTime, messageOf } from '../utils/incidents';
import { hasRole } from '../utils/roles';
import type { SortValue } from '../utils/sortRows';
import ConfirmButton from './ConfirmButton';
import DestinationForm, { CHANNELS, DESTINATIONS, EVENTS, SEVERITIES } from './DestinationForm';
import type { AlertDestination } from './DestinationForm';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import OneTimeSecret from './OneTimeSecret';
import { WHO } from './PagePanel';
import StateBadge from './StateBadge';

export interface AlertDestinationsCardProps {
  clusters?: FleetCluster[];
  user?: { role?: string } | null;
  triggerToast?: TriggerToast;
}

const NO_CLUSTERS: FleetCluster[] = [];
const SORT_BY: Record<string, (dest: AlertDestination) => SortValue> = {
  name: (d) => d.name, channel: (d) => CHANNELS[d.channel] || d.channel, last: (d) => d.last_delivery_at || null,
};

function LastMessage({ dest }: { dest: AlertDestination }) {
  const failed = Boolean(dest.last_delivery_at) && !dest.last_delivery_ok;
  return (
    <div>
      {!dest.enabled ? <StateBadge health="offline">Paused</StateBadge>
        : !dest.last_delivery_at ? <span className="zq-inc-muted">Nothing sent yet</span>
          : <StateBadge health={failed ? 'critical' : 'healthy'}>{failed ? 'Failed' : 'Delivered'}</StateBadge>}
      {dest.last_delivery_at && <div className="zq-inc-muted">{formatTime(dest.last_delivery_at)}</div>}
      {failed && dest.last_delivery_error && <div>{dest.last_delivery_error}</div>}
    </div>
  );
}

/** Where the organization's alerts are sent. Everybody sees them, an operator can test them and an admin changes them. */
export default function AlertDestinationsCard({ clusters = NO_CLUSTERS, user = null, triggerToast }: AlertDestinationsCardProps) {
  const canEdit = hasRole(user, 'admin');
  const canTest = hasRole(user, 'operator');
  const [destinations, setDestinations] = useState<AlertDestination[] | null>(null);
  const [emailAvailable, setEmailAvailable] = useState(false);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState<AlertDestination | 'new' | null>(null);
  const [secret, setSecret] = useState<{ name: string; value: string } | null>(null);
  const [busy, setBusy] = useState('');

  const load = useCallback(async () => {
    try {
      const data = await getJson<{ destinations?: AlertDestination[] }>(DESTINATIONS);
      setDestinations(data.destinations || []);
      setError('');
    } catch (err) {
      setError(messageOf(err));
    }
  }, []);
  useEffect(() => {
    load();
    // Without an answer email stays off, as when the server can't send any.
    getJson<{ email_available?: boolean }>('/api/v1/alerts/capabilities').then((caps) => setEmailAvailable(Boolean(caps.email_available))).catch(() => {});
  }, [load]);

  const { sort, onSort, page } = useLocalTable(destinations, SORT_BY, { key: 'name', desc: false }, 20);

  const open = (dest: AlertDestination | 'new') => {
    soundFx.playClick();
    setSecret(null);
    setEditing(dest);
  };
  const saved = (name: string, value?: string) => {
    triggerToast?.(`Alert destination "${name}" ${editing === 'new' ? 'added' : 'updated'}.`, 'success');
    if (value) setSecret({ name, value });
    setEditing(null);
    load();
  };
  const test = async (dest: AlertDestination) => {
    soundFx.playClick();
    setBusy(dest.id);
    try {
      const answer = await request<{ delivered?: boolean; error?: string }>(`${DESTINATIONS}/${encodeURIComponent(dest.id)}/test`, 'Could not send the test message.', 'POST');
      if (answer.delivered) triggerToast?.(`Test message delivered to "${dest.name}".`, 'success');
      else triggerToast?.(`Test message to "${dest.name}" failed: ${answer.error || 'unknown error'}`, 'error');
      load();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setBusy('');
    }
  };
  const remove = async (dest: AlertDestination) => {
    soundFx.playClick();
    setBusy(dest.id);
    try {
      await request(`${DESTINATIONS}/${encodeURIComponent(dest.id)}`, 'Could not delete the alert destination.', 'DELETE');
      triggerToast?.(`Alert destination "${dest.name}" deleted.`, 'info');
      setEditing((e) => (e !== 'new' && e?.id === dest.id ? null : e));
      load();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setBusy('');
    }
  };

  const clusterName = (id: string) => clusters.find((c) => c.cluster_id === id)?.name || id;
  const columns: Column<AlertDestination>[] = [
    { key: 'name', title: 'Name', sort: 'asc', cell: (d) => d.name },
    { key: 'channel', title: 'Channel', sort: 'asc', cell: (d) => <div>{CHANNELS[d.channel] || d.channel}{d.target_hint && <div className="zq-inc-muted">{d.target_hint}</div>}</div> },
    {
      key: 'sends', title: 'Sends', cell: (d) => (
        <div>
          {(d.events || []).map((e) => EVENTS[e] || e).join(', ')}
          <div className="zq-inc-muted">{SEVERITIES[d.min_severity] || d.min_severity}{d.min_severity !== 'CRITICAL' && ' and above'}</div>
        </div>
      ),
    },
    { key: 'clusters', title: 'Clusters', cell: (d) => (d.all_clusters ? 'All clusters' : (d.cluster_ids || []).map(clusterName).join(', ') || 'No clusters') },
    { key: 'last', title: 'Last message', sort: 'desc', className: 'zq-table-short', cell: (d) => <LastMessage dest={d} /> },
  ];
  if (canTest) {
    columns.push({
      key: 'actions', title: 'Actions', cell: (d) => (
        <div className="zq-row-actions">
          <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => test(d)} disabled={busy === d.id} aria-label={`${busy === d.id ? 'Sending a test' : 'Send a test'} to ${d.name}`}>
            <Send size={12} aria-hidden="true" /> {busy === d.id ? 'Sending…' : 'Send a test'}
          </button>
          {canEdit && (
            <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => open(d)} aria-label={`Edit ${d.name}`}>
              <Pencil size={12} aria-hidden="true" /> Edit
            </button>
          )}
          {canEdit && <ConfirmButton action="Delete" name={d.name} what={`ZELQORA stops sending alerts to ${d.name}. To get them back, you add it again.`} onConfirm={() => remove(d)} disabled={busy === d.id} />}
        </div>
      ),
    });
  }

  return (
    <FleetTable expected={2}
      title="Alert destinations" name="alert destinations" clusters={NO_CLUSTERS} list={{ ...page, error, reload: load }} columns={columns} rowKey={(d) => d.id} sort={sort} onSort={onSort}
      note="Sends incidents, and agents that stop reporting, to email, Slack, Teams or another channel. Addresses are stored encrypted and never shown again." who={WHO.admins}
      empty="No alert destinations yet. Alerts are only shown in the app until one is added."
      above={(
        <>
          {secret && (
            <OneTimeSecret title={`Signing secret for ${secret.name}`} value={secret.value} testId="alert-signing-secret" onDone={() => setSecret(null)}>
              Each request carries <code>X-Zelqora-Timestamp</code> and <code>X-Zelqora-Signature: sha256=…</code>, an HMAC-SHA256
              of <code>&lt;timestamp&gt;.&lt;body&gt;</code> with this secret.
            </OneTimeSecret>
          )}
          {editing && (
            <DestinationForm
              key={editing === 'new' ? 'new' : editing.id} original={editing === 'new' ? null : editing} clusters={clusters} emailAvailable={emailAvailable}
              onSaved={saved} onCancel={() => setEditing(null)}
            />
          )}
        </>
      )}
    >
      {canEdit && !editing && <button type="button" className="btn btn-primary" onClick={() => open('new')}><Plus size={15} aria-hidden="true" /> Add destination</button>}
    </FleetTable>
  );
}
