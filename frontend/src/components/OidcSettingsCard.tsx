import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { RefreshCw } from 'lucide-react';
import { request } from '../api/request';
import { useAnswer } from '../hooks/useAnswer';
import type { TriggerToast } from '../hooks/useToast';
import { messageOf } from '../utils/incidents';
import { ROLE_NAMES } from '../utils/roles';
import type { Role } from '../utils/roles';
import { secretToSave } from '../utils/secrets';
import CopyValue from './CopyValue';
import PagePanel, { LoadProblem, WHO } from './PagePanel';
import Placeholder, { ButtonShape } from './Placeholder';
import SetupPanel from './SetupPanel';

/** GET /api/v1/org/sso/oidc */
interface OidcConfig {
  enabled?: boolean;
  provider_name?: string;
  issuer_url?: string;
  client_id?: string;
  masked_client_secret?: string;
  scopes?: string;
  allowed_domains?: string[];
  default_role?: Role;
  auto_provision?: boolean;
}

const URL = '/api/v1/org/sso/oidc';
const SCOPES = 'openid email profile';

const formFrom = (c: OidcConfig) => ({
  enabled: Boolean(c.enabled), name: c.provider_name || 'OIDC SSO', issuer: c.issuer_url || '', clientId: c.client_id || '',
  secret: c.masked_client_secret || '', scopes: c.scopes || SCOPES, domains: (c.allowed_domains || []).join(', '),
  role: c.default_role || ('viewer' as Role), provision: c.auto_provision ?? true,
});
type Form = ReturnType<typeof formFrom>;

/** OpenID Connect single sign-on for the organization (admins only). */
export default function OidcSettingsCard({ orgId, triggerToast }: { orgId: string; triggerToast?: TriggerToast }) {
  const { data, setData, error, reload } = useAnswer<OidcConfig>(URL);
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState<'' | 'save' | 'test'>('');
  const [test, setTest] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => { if (data) setForm(formFrom(data)); }, [data]);

  const set = (patch: Partial<Form>) => setForm((prev) => prev && { ...prev, ...patch });

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!form) return;
    setBusy('save');
    try {
      const saved = await request<OidcConfig>(URL, 'Could not save the OIDC settings.', 'PUT', {
        enabled: form.enabled, provider_name: form.name.trim() || 'OIDC SSO', issuer_url: form.issuer.trim(), client_id: form.clientId.trim(),
        client_secret: secretToSave(form.secret), scopes: form.scopes.trim() || SCOPES,
        allowed_domains: form.domains.split(',').map((d) => d.trim()).filter(Boolean), default_role: form.role, auto_provision: form.provision,
      });
      // As saved: the server forgets the secret when the issuer's address changes and no new one is given.
      setData(saved);
      triggerToast?.('OIDC settings saved.', 'success');
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setBusy('');
    }
  };

  const verify = async () => {
    if (!form) return;
    setBusy('test');
    setTest(null);
    try {
      const found = await request<{ valid?: boolean; issuer?: string; jwks_uri?: string }>(`${URL}/verify`, 'The provider could not be reached.', 'POST', { issuer_url: form.issuer.trim() });
      setTest(found.valid ? { ok: true, text: `Found ${found.issuer}. Its signing keys are at ${found.jwks_uri}.` } : { ok: false, text: 'The provider’s answer couldn’t be read.' });
    } catch (err) {
      setTest({ ok: false, text: messageOf(err) });
    } finally {
      setBusy('');
    }
  };

  const about = { title: 'Single sign-on with OIDC', note: 'Lets the people in your organization sign in with Okta, Microsoft Entra ID, Google or another OpenID Connect provider.' };
  if (!data || !form) {
    return (
      <PagePanel {...about} who={WHO.admins}>
        {error ? <LoadProblem what="the OIDC settings" error={error} onRetry={reload} /> : <Placeholder text="Loading the OIDC settings…"><ButtonShape /></Placeholder>}
      </PagePanel>
    );
  }
  const on = Boolean(data.enabled);
  const saved = Boolean(data.issuer_url);
  return (
    <SetupPanel
      {...about} name="OIDC" on={on} saved={on || saved}
      state={on ? `Members can sign in with ${data.provider_name || 'OIDC SSO'}.` : saved ? 'The details are saved, but nobody can sign in with them until it is on.' : 'Nobody signs in with it.'}
      notices={on && <CopyValue label="Organization ID, asked for when signing in with SSO" value={orgId} />}
    >
      <p>Create a web app at your provider with this address, then fill in its details.</p>
      <div className="zq-give"><CopyValue label="Redirect address (callback URI)" value={`${window.location.origin}/auth/oidc/callback`} /></div>
      <form className="zq-settings-form" onSubmit={save} aria-label="OIDC settings">
        <label className="zq-check">
          <input type="checkbox" checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
          <span>Let members sign in with OIDC</span>
        </label>
        <div className="zq-tiles zq-tiles--fields">
          <label className="zq-field"><span>Name shown at sign-in</span>
            <input className="form-input" placeholder="Okta" value={form.name} onChange={(e) => set({ name: e.target.value })} /></label>
          <label className="zq-field"><span>Issuer address</span>
            <input type="url" className="form-input" placeholder="https://login.microsoftonline.com/<tenant>/v2.0" value={form.issuer} onChange={(e) => { set({ issuer: e.target.value }); setTest(null); }} /></label>
          <label className="zq-field"><span>Client ID</span>
            <input className="form-input" value={form.clientId} onChange={(e) => set({ clientId: e.target.value })} /></label>
          <label className="zq-field"><span>Client secret (stored encrypted)</span>
            <input type="password" className="form-input" autoComplete="off" placeholder="Not needed for public apps with PKCE" value={form.secret} onChange={(e) => set({ secret: e.target.value })} /></label>
          <label className="zq-field"><span>Scopes</span>
            <input className="form-input" value={form.scopes} onChange={(e) => set({ scopes: e.target.value })} /></label>
          <label className="zq-field"><span>Allowed domains (use commas)</span>
            <input className="form-input" placeholder="acme.com, eng.acme.com" value={form.domains} onChange={(e) => set({ domains: e.target.value })} /></label>
          <label className="zq-field"><span>Role of new members</span>
            <select className="form-input" value={form.role} onChange={(e) => set({ role: e.target.value as Role })}>
              {Object.entries(ROLE_NAMES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>
        </div>
        <label className="zq-check">
          <input type="checkbox" checked={form.provision} onChange={(e) => set({ provision: e.target.checked })} />
          <span>Create an account at somebody’s first sign-in</span>
        </label>
        {test && <p className={test.ok ? 'zq-form-ok' : 'zq-form-error'} role={test.ok ? 'status' : 'alert'}>{test.ok ? 'The provider answers. ' : 'The test failed. '}{test.text}</p>}
        <div className="zq-row-wrap">
          <button type="submit" className="btn btn-primary" disabled={busy !== ''}>{busy === 'save' ? 'Saving…' : 'Save OIDC settings'}</button>
          <button type="button" className="btn btn-secondary" disabled={busy !== '' || !form.issuer.trim()} onClick={verify}>
            <RefreshCw size={14} aria-hidden="true" /> {busy === 'test' ? 'Testing…' : 'Test the provider'}
          </button>
        </div>
      </form>
    </SetupPanel>
  );
}
