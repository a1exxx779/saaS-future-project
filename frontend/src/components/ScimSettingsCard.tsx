import { useCallback, useEffect, useState } from 'react';
import { Plus } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { NewScimToken, OrgScimSettings, ScimToken } from '../types/api';
import { ROLE_NAMES } from '../utils/roles';
import ConfirmButton from './ConfirmButton';
import CopyValue from './CopyValue';
import OneTimeSecret from './OneTimeSecret';
import PagePanel, { LoadProblem, WHO } from './PagePanel';
import Placeholder, { ButtonShape } from './Placeholder';
import SetupPanel from './SetupPanel';

type Notify = (message: string, kind: 'success' | 'error' | 'info' | 'warning') => void;

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

async function request<T>(url: string, options?: { method: string }): Promise<T> {
  const res = await apiFetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data as T;
}

/** SCIM user provisioning (admins only): the address and tokens the organization's identity provider needs. */
export default function ScimSettingsCard({ notify, onLoaded }: {
  notify: Notify;
  /** Whether an identity provider has a token, each time that is known. */
  onLoaded?: (on: boolean) => void;
}) {
  const [settings, setSettings] = useState<OrgScimSettings | null>(null);
  const [created, setCreated] = useState<NewScimToken | null>(null);
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState('');

  const load = useCallback(async () => {
    try {
      const data = await request<OrgScimSettings>('/api/v1/org/scim');
      if (!Array.isArray(data.tokens)) throw new Error('unexpected answer from the server');
      setSettings(data);
      onLoaded?.(data.tokens.length > 0);
      setLoadError('');
    } catch (err) {
      setLoadError(message(err));
    }
  }, [onLoaded]);

  useEffect(() => {
    load();
  }, [load]);

  const create = async () => {
    setBusy(true);
    try {
      setCreated(await request<NewScimToken>('/api/v1/org/scim/tokens', { method: 'POST' }));
      notify('SCIM token created. Copy it now: it is shown only once.', 'success');
      await load();
    } catch (err) {
      notify(`Couldn't create the SCIM token: ${message(err)}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const revoke = async (token: ScimToken) => {
    setBusy(true);
    try {
      await request(`/api/v1/org/scim/tokens/${encodeURIComponent(token.id)}`, { method: 'DELETE' });
      setCreated((prev) => (prev?.id === token.id ? null : prev));
      notify('SCIM token revoked.', 'success');
      await load();
    } catch (err) {
      notify(`Couldn't revoke the SCIM token: ${message(err)}`, 'error');
    } finally {
      setBusy(false);
    }
  };

  const about = { title: 'Automatic accounts (SCIM)', note: 'Lets your identity provider add your users here, send their groups, and suspend them when they leave.' };
  if (!settings) {
    return (
      <PagePanel {...about} who={WHO.admins}>
        {loadError ? <LoadProblem what="the SCIM settings" error={loadError} onRetry={load} /> : <Placeholder text="Loading the SCIM settings…"><ButtonShape /></Placeholder>}
      </PagePanel>
    );
  }
  const { tokens } = settings;
  const on = tokens.length > 0;
  const used = tokens.map((token) => token.last_used_at || '').sort()[tokens.length - 1];
  const noSso = <p className="zq-form-warning">Turn on SAML or OIDC above too: the users it adds have no password, so they can sign in only through single sign-on.</p>;
  return (
    <SetupPanel
      {...about} name="SCIM" on={on}
      state={on ? (used ? `Your identity provider last used it ${new Date(used).toLocaleString()}.` : 'Your identity provider hasn’t used it yet.') : 'You add people yourself, under People.'}
      notices={(
        <>
          {loadError && <LoadProblem what="the SCIM settings" error={loadError} onRetry={load} />}
          {created && (
            <OneTimeSecret title="New SCIM token" value={created.token} testId="scim-token" onDone={() => setCreated(null)}>
              Your identity provider calls it the secret token or API token.
            </OneTimeSecret>
          )}
          {on && !settings.base_url && <p className="zq-form-warning">{settings.problem}</p>}
          {on && !settings.sso_enabled && noSso}
          {on && settings.jit_enabled && (
            <p className="zq-form-warning">
              Once your identity provider adds your users, turn off “Create an account at somebody’s first sign-in” in the
              single sign-on settings above. Otherwise someone whose sign-in email differs from the username sent here gets a second account, which
              your identity provider can&apos;t deactivate.
            </p>
          )}
          {tokens.filter((token) => !token.creator_is_admin).map((token) => (
            <p key={token.id} className="zq-form-warning">The creator of the token ending in {token.hint} is no longer an admin here. Replace this token in case they kept it.</p>
          ))}
        </>
      )}
    >
      <p>Give your identity provider this address and a token. The username it sends must be the email address people sign in with.</p>
      {(settings.base_url || !on) && (
        <div className="zq-give">
          {settings.base_url ? (
            <CopyValue label="SCIM base URL (Tenant URL)" value={settings.base_url} />
          ) : (
            <p className="zq-form-warning">{settings.problem}</p>
          )}
        </div>
      )}
      {settings.sso_enabled ? (
        <p className="zq-section-note">New users get the role <strong>{ROLE_NAMES[settings.default_role]}</strong>, from your single sign-on settings.</p>
      ) : !on && noSso}

      <ul className="zq-scim-tokens" aria-label="SCIM tokens">
        {tokens.map((token) => (
          <li key={token.id}>
            <div>
              <strong>Token ending in {token.hint}</strong>
              <span>
                Created {new Date(token.created_at).toLocaleDateString()}
                {token.created_by ? ` by ${token.created_by}` : ''} ·{' '}
                {token.last_used_at ? `last used ${new Date(token.last_used_at).toLocaleString()}` : 'not used yet'}
              </span>
            </div>
            <div className="zq-row-actions">
              <ConfirmButton action="Revoke" name={`the token ending in ${token.hint}`} what="Your identity provider can’t create, change or suspend accounts with this token any more. The accounts stay as they are." onConfirm={() => revoke(token)} disabled={busy} />
            </div>
          </li>
        ))}
        {tokens.length === 0 && <li>No SCIM tokens yet.</li>}
      </ul>

      <button type="button" className="btn btn-primary" onClick={create} disabled={busy || tokens.length >= settings.max_tokens}>
        <Plus size={15} aria-hidden="true" /> Create a SCIM token
      </button>
      {tokens.length >= settings.max_tokens && (
        <p className="zq-section-note">At most {settings.max_tokens} tokens: revoke one to create another.</p>
      )}
      {tokens.length > 0 && <p className="zq-section-note">An identity provider whose token is revoked can no longer add or suspend users, or change who is in a group. Roles that came from groups stay as they are.</p>}
    </SetupPanel>
  );
}
