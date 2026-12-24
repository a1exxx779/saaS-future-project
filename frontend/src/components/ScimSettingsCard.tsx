import { useCallback, useEffect, useId, useState } from 'react';
import { KeyRound, Users } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { NewScimToken, OrgScimSettings, ScimToken } from '../types/api';
import CopyValue from './CopyValue';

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
  const ids = useId();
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
    if (!window.confirm(`Revoke the SCIM token ending in ${token.hint}? The identity provider using it can no longer add or deactivate users.`)) return;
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
    <section className="zq-saml" aria-labelledby={`${ids}-title`}>
      <div className="zq-row">
        <Users size={18} color="var(--color-violet-500)" aria-hidden="true" />
        <h3 id={`${ids}-title`}>User Provisioning (SCIM)</h3>
      </div>
      <p className="zq-saml-intro">
        Let Okta, Microsoft Entra ID or another identity provider add your users here and deactivate them when they leave.
        Give it the address below and a token. The username it sends must be the email address people sign in with. Groups
        and roles aren&apos;t provisioned: turn group provisioning off there.
      </p>

      {loadError && <p className="zq-saml-problem" role="alert">Couldn&apos;t load the provisioning settings: {loadError}</p>}

      {settings && (
        <>
          <div className="zq-saml-sp">
            {settings.base_url ? (
              <CopyValue label="SCIM base URL (Tenant URL)" value={settings.base_url} />
            ) : (
              <p className="zq-saml-problem">{settings.problem}</p>
            )}
            {created && <CopyValue label="New SCIM token (Secret Token), shown only once" value={created.token} />}
          </div>

          {settings.sso_enabled ? (
            <p className="zq-saml-intro">New users get the role <strong>{settings.default_role}</strong>, from your single sign-on settings.</p>
          ) : (
            <p className="zq-saml-problem">Turn on SAML or OIDC above too: provisioned users have no password, so they can sign in only through single sign-on.</p>
          )}

          {settings.jit_enabled && settings.tokens.length > 0 && (
            <p className="zq-saml-problem">
              Once your identity provider adds your users, turn off Auto-provision (JIT) in the single sign-on settings
              above. Otherwise someone whose sign-in email differs from the username sent here gets a second account, which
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
                <button type="button" className="btn btn-secondary zq-saml-copy" disabled={busy} onClick={() => revoke(token)}
                  aria-label={`Revoke the token ending in ${token.hint}`}>
                  Revoke
                </button>
              </li>
            ))}
            {settings.tokens.length === 0 && <li>No SCIM tokens yet.</li>}
          </ul>

          <button type="button" className="btn btn-primary" onClick={create} disabled={busy || settings.tokens.length >= settings.max_tokens}>
            <KeyRound size={15} aria-hidden="true" /> Create SCIM Token
          </button>
          {settings.tokens.length >= settings.max_tokens && (
            <p className="zq-saml-intro">At most {settings.max_tokens} tokens: revoke one to create another.</p>
          )}
        </>
      )}
    </section>
  );
}
