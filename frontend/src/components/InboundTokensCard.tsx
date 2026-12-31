import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Plus } from 'lucide-react';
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
import CopyValue from './CopyValue';
import FleetTable from './FleetTable';
import type { Column } from './FleetTable';
import OneTimeSecret from './OneTimeSecret';
import { WHO } from './PagePanel';
import StateBadge from './StateBadge';

interface InboundToken {
  id: string;
  provider: string;
  name: string;
  has_signing_secret: boolean;
  is_active: boolean;
  last_used_at?: string | null;
}

const CONFIGS = '/api/v1/integrations/configs';
const TOOLS: Record<string, string> = { pagerduty: 'PagerDuty', alertmanager: 'Alertmanager', opsgenie: 'Opsgenie', slack: 'Slack' };
const NONE: FleetCluster[] = [];
const NOTHING: InboundToken[] = [];

/** Where a tool sends to. Slack can't add a header, so its addresses say which token's signing secret checks them. */
export function addressesOf({ id, provider }: Pick<InboundToken, 'id' | 'provider'>): [string, string][] {
  const base = `${window.location.origin}/api/v1/integrations/${provider}`;
  return provider === 'slack'
    ? [['Interactivity request address', `${base}/actions?integration_id=${id}`], ['Slash command request address', `${base}/commands?integration_id=${id}`]]
    : [['Webhook address', `${base}/webhook`]];
}

const SORT_BY: Record<string, (token: InboundToken) => SortValue> = {
  name: (t) => t.name, tool: (t) => TOOLS[t.provider] || t.provider, state: (t) => (t.is_active ? 0 : 1), used: (t) => t.last_used_at || null,
};

function TokenForm({ onCreated, onCancel }: { onCreated: (token: InboundToken & { webhook_token: string }) => void; onCancel: () => void }) {
  const [provider, setProvider] = useState('pagerduty');
  const [name, setName] = useState('');
  const [secret, setSecret] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const first = useRef<HTMLSelectElement>(null);
  useEffect(() => first.current?.focus(), []);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    soundFx.playClick();
    setBusy(true);
    setError('');
    try {
      onCreated(await request(CONFIGS, 'Could not create the token.', 'POST', { provider, name: name.trim(), signing_secret: secret.trim() || undefined }));
    } catch (err) {
      setError(messageOf(err));
      setBusy(false);
    }
  };

  return (
    <form className="zq-inline-form" onSubmit={create} aria-label="New token for a tool">
      <div className="zq-tiles zq-tiles--fields">
        <label className="zq-field">
          <span>Tool</span>
          <select ref={first} className="form-input" value={provider} onChange={(e) => setProvider(e.target.value)}>
            {Object.entries(TOOLS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="zq-field">
          <span>Name</span>
          <input className="form-input" required placeholder="e.g. Prod PagerDuty" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="zq-field">
          <span>Signing secret{provider === 'slack' ? '' : ' (optional)'}</span>
          <input className="form-input" type="password" autoComplete="off" required={provider === 'slack'} value={secret} onChange={(e) => setSecret(e.target.value)} />
        </label>
      </div>
      <p className="zq-section-note">
        {provider === 'slack'
          ? 'Slack signs its requests instead of sending the token. Copy the signing secret from your Slack app, under Basic Information.'
          : 'With the tool’s signing secret, ZELQORA also refuses requests that aren’t signed with it.'}
      </p>
      {error && <p className="zq-form-error" role="alert">{error}</p>}
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>{busy ? 'Creating…' : 'Create token'}</button>
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </form>
  );
}

/** The tokens other tools use to send alerts to ZELQORA. Admins only: the server refuses everybody else. */
export default function InboundTokensCard({ user = null, triggerToast }: { user?: { role?: string } | null; triggerToast?: TriggerToast }) {
  const isAdmin = hasRole(user, 'admin');
  const [tokens, setTokens] = useState<InboundToken[] | null>(null);
  const [error, setError] = useState('');
  const [adding, setAdding] = useState(false);
  const [issued, setIssued] = useState<(InboundToken & { webhook_token: string }) | null>(null);

  const load = useCallback(async () => {
    try {
      setTokens((await getJson<{ configs?: InboundToken[] }>(CONFIGS)).configs || []);
      setError('');
    } catch (err) {
      setError(messageOf(err));
    }
  }, []);
  useEffect(() => { if (isAdmin) load(); }, [isAdmin, load]);

  const { sort, onSort, page } = useLocalTable(isAdmin ? tokens : NOTHING, SORT_BY, { key: 'state', desc: false }, 20);

  const revoke = async (token: InboundToken) => {
    soundFx.playClick();
    try {
      await request(`${CONFIGS}/${encodeURIComponent(token.id)}`, 'Could not revoke the token.', 'DELETE');
      triggerToast?.(`The token "${token.name}" was revoked.`, 'info');
      setIssued((i) => (i?.id === token.id ? null : i));
      load();
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    }
  };

  const columns: Column<InboundToken>[] = [
    { key: 'name', title: 'Name', sort: 'asc', cell: (t) => t.name },
    { key: 'tool', title: 'Tool', sort: 'asc', className: 'zq-table-mid', cell: (t) => TOOLS[t.provider] || t.provider },
    {
      key: 'address', title: 'Sends to', className: 'zq-table-wide',
      cell: (t) => (t.is_active ? <div>{addressesOf(t).map(([, address]) => <code key={address} className="zq-token-address">{address}</code>)}</div> : 'Nowhere'),
    },
    { key: 'signature', title: 'Signature', cell: (t) => (t.has_signing_secret ? 'Checked' : 'Not checked') },
    { key: 'used', title: 'Last used', sort: 'desc', className: 'zq-table-short', cell: (t) => (t.last_used_at ? formatTime(t.last_used_at) : 'Never') },
    { key: 'state', title: 'State', sort: 'asc', cell: (t) => <StateBadge health={t.is_active ? 'healthy' : 'offline'}>{t.is_active ? 'Active' : 'Revoked'}</StateBadge> },
    {
      key: 'actions', title: 'Actions',
      cell: (t) => (t.is_active ? <div className="zq-row-actions"><ConfirmButton action="Revoke" name={t.name} what="The tool that uses this token can’t reach ZELQORA any more, from now on. To connect it again, you create a new token." onConfirm={() => revoke(t)} /></div> : <span className="zq-inc-muted">None</span>),
    },
  ];

  return (
    <FleetTable expected={2}
      title="Alerts from other tools" name="tokens" clusters={NONE} list={{ ...page, error: isAdmin ? error : '', reload: load }} columns={columns} rowKey={(t) => t.id} sort={sort} onSort={onSort}
      note="Lets PagerDuty, Alertmanager and Opsgenie send their alerts to ZELQORA, and Slack send back approvals. Each tool gets its own token." who={isAdmin ? WHO.admins : undefined}
      empty={isAdmin ? 'No tool sends alerts to ZELQORA yet.' : 'Only an organization admin can see, create and revoke these tokens.'}
      above={(
        <>
          {issued && (
            <OneTimeSecret title={`Token for ${issued.name}`} value={issued.webhook_token} testId="issued-integration-token" onDone={() => setIssued(null)}>
              {issued.provider === 'slack'
                ? <p>Slack doesn’t need the token. In your Slack app, set these addresses; ZELQORA checks each request with the signing secret.</p>
                : <p>In {TOOLS[issued.provider] || issued.provider}, send alerts to this address with the token in the header <code>X-Zelqora-Integration-Token</code>.</p>}
              {addressesOf(issued).map(([label, address]) => <CopyValue key={address} label={label} value={address} />)}
            </OneTimeSecret>
          )}
          {adding && (
            <TokenForm
              onCreated={(token) => { setIssued(token); setAdding(false); triggerToast?.(`The token "${token.name}" was created.`, 'success'); load(); }}
              onCancel={() => setAdding(false)}
            />
          )}
        </>
      )}
    >
      {isAdmin && !adding && (
        <button type="button" className="btn btn-secondary" onClick={() => { setIssued(null); setAdding(true); }}><Plus size={15} aria-hidden="true" /> Add a tool</button>
      )}
    </FleetTable>
  );
}
