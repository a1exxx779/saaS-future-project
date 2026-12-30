import { useCallback, useEffect, useState } from 'react';
import { Plus } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { NewScimToken, OrgScimSettings, ScimToken } from '../types/api';
import { ROLE_NAMES } from '../utils/roles';
import ConfirmButton from './ConfirmButton';
import CopyValue from './CopyValue';
import OneTimeSecret from './OneTimeSecret';
import PagePanel, { LoadProblem } from './PagePanel';
import Placeholder, { FormShape } from './Placeholder';

type Notify = (message: string, kind: 'success' | 'error' | 'info' | 'warning') => void;

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

async function request<T>(url: string, options?: { method: string }): Promise<T> {
  const res = await apiFetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data as T;
}

/** SCIM user provisioning (admins only): the address and tokens the organization's identity provider needs. */
export default function ScimSettingsCard({ notify }: { notify: Notify }) {
  const [settings, setSettings] = useState<OrgScimSettings | null>(null);
  const [created, setCreated] = useState<NewScimToken | null>(null);
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState('');

  const load = useCallback(async () => {
    try {
      const data = await request<OrgScimSettings>('/api/v1/org/scim');
      if (!Array.isArray(data.tokens)) throw new Error('unexpected answer from the server');
      setSettings(data);
      setLoadError('');
    } catch (err) {
      setLoadError(message(err));
    }
  }, []);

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

  return (
    <PagePanel
      title="Automatic accounts (SCIM)"
      note="Okta, Microsoft Entra ID or another identity provider can add your users here and suspend them when they leave. Give it the address below and a token. The username it sends must be the email address people sign in with. It can send its groups too: you choose under Groups and roles what each one lets its members do."
    >
      {loadError ? <LoadProblem what="the SCIM settings" error={loadError} onRetry={load} /> : !settings && <Placeholder text="Loading the SCIM settings…"><FormShape fields={1} /></Placeholder>}

      {settings && (
        <>
          <div className="zq-give">
            {settings.base_url ? (
              <CopyValue label="SCIM base URL (Tenant URL)" value={settings.base_url} />
            ) : (
              <p className="zq-form-warning">{settings.problem}</p>
            )}
          </div>
          {created && (
            <OneTimeSecret title="New SCIM token" value={created.token} testId="scim-token" onDone={() => setCreated(null)}>
              Your identity provider calls it the secret token or API token.
            </OneTimeSecret>
          )}

          {settings.sso_enabled ? (
            <p className="zq-section-note">New users get the role <strong>{ROLE_NAMES[settings.default_role]}</strong>, from your single sign-on settings.</p>
          ) : (
            <p className="zq-form-warning">Turn on SAML or OIDC above too: provisioned users have no password, so they can sign in only through single sign-on.</p>
          )}

          {settings.jit_enabled && settings.tokens.length > 0 && (
            <p className="zq-form-warning">
              Once your identity provider adds your users, turn off “Create an account at somebody’s first sign-in” in the
              single sign-on settings above. Otherwise someone whose sign-in email differs from the username sent here gets a second account, which
              your identity provider can&apos;t deactivate.
            </p>
          )}

          <ul className="zq-scim-tokens" aria-label="SCIM tokens">
            {settings.tokens.map((token) => (
              <li key={token.id}>
                <div>
                  <strong>Token ending in {token.hint}</strong>
                  <span>
                    Created {new Date(token.created_at).toLocaleDateString()}
                    {token.created_by ? ` by ${token.created_by}` : ''} ·{' '}
                    {token.last_used_at ? `last used ${new Date(token.last_used_at).toLocaleString()}` : 'not used yet'}
                  </span>
                  {!token.creator_is_admin && (
                    <span className="zq-scim-warning">Its creator is no longer an admin here. Replace this token in case they kept it.</span>
                  )}
                </div>
                <div className="zq-row-actions">
                  <ConfirmButton action="Revoke" name={`the token ending in ${token.hint}`} onConfirm={() => revoke(token)} disabled={busy} />
                </div>
              </li>
            ))}
            {settings.tokens.length === 0 && <li>No SCIM tokens yet.</li>}
          </ul>

          <button type="button" className="btn btn-primary" onClick={create} disabled={busy || settings.tokens.length >= settings.max_tokens}>
            <Plus size={15} aria-hidden="true" /> Create a SCIM token
          </button>
          {settings.tokens.length >= settings.max_tokens && (
            <p className="zq-section-note">At most {settings.max_tokens} tokens: revoke one to create another.</p>
          )}
          {settings.tokens.length > 0 && <p className="zq-section-note">An identity provider whose token is revoked can no longer add or suspend users, or change who is in a group. Roles that came from groups stay as they are.</p>}
        </>
      )}
    </PagePanel>
  );
}
