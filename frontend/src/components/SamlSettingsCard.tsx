import { useCallback, useEffect, useId, useState } from 'react';
import type { FormEvent } from 'react';
import { Download } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { OrgSamlConfig } from '../types/api';
import { ROLE_NAMES } from '../utils/roles';
import CopyValue from './CopyValue';
import PagePanel, { LoadProblem, WHO } from './PagePanel';
import Placeholder, { ButtonShape } from './Placeholder';
import SetupPanel from './SetupPanel';

type Notify = (message: string, kind: 'success' | 'error' | 'info' | 'warning') => void;

interface Form {
  enabled: boolean;
  providerName: string;
  idpEntityId: string;
  idpSsoUrl: string;
  certificates: string;
  domains: string;
  defaultRole: OrgSamlConfig['default_role'];
  autoProvision: boolean;
}

function formFrom(config: OrgSamlConfig): Form {
  return {
    enabled: config.enabled,
    providerName: config.provider_name,
    idpEntityId: config.idp_entity_id,
    idpSsoUrl: config.idp_sso_url,
    certificates: config.idp_certificates,
    domains: config.allowed_domains.join(', '),
    defaultRole: config.default_role,
    autoProvision: config.auto_provision,
  };
}

/** SAML single sign-on for the organization (admins only): what to give the identity provider, and its settings. */
export default function SamlSettingsCard({ orgId, notify }: { orgId: string; notify: Notify }) {
  const ids = useId();
  const [config, setConfig] = useState<OrgSamlConfig | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState('');

  const load = useCallback(async () => {
    try {
      const res = await apiFetch('/api/v1/org/sso/saml');
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      setConfig(data as OrgSamlConfig);
      setForm(formFrom(data as OrgSamlConfig));
      setLoadError('');
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((prev) => (prev ? { ...prev, [key]: value } : prev));

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!form) return;
    setSaving(true);
    try {
      const res = await apiFetch('/api/v1/org/sso/saml', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          enabled: form.enabled,
          provider_name: form.providerName.trim() || 'SAML SSO',
          idp_entity_id: form.idpEntityId.trim(),
          idp_sso_url: form.idpSsoUrl.trim(),
          idp_certificates: form.certificates,
          allowed_domains: form.domains.split(',').map((d) => d.trim()).filter(Boolean),
          default_role: form.defaultRole,
          auto_provision: form.autoProvision,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        notify(data.detail || 'Failed to save the SAML settings.', 'error');
        return;
      }
      setConfig(data as OrgSamlConfig);
      setForm(formFrom(data as OrgSamlConfig));
      notify('SAML settings saved.', 'success');
    } catch (err) {
      notify(`Error saving the SAML settings: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      setSaving(false);
    }
  };

  const downloadMetadata = async () => {
    try {
      const res = await apiFetch('/api/v1/org/sso/saml/metadata');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const url = URL.createObjectURL(await res.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = 'zelqora-saml-metadata.xml';
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      notify(`Couldn't download the metadata: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  };

  const about = { title: 'Single sign-on with SAML', note: 'Lets the people in your organization sign in through a SAML 2.0 identity provider, such as Okta, Microsoft Entra ID or Google Workspace.' };
  if (!config || !form) {
    return (
      <PagePanel {...about} who={WHO.admins}>
        {loadError ? <LoadProblem what="the SAML settings" error={loadError} onRetry={load} /> : <Placeholder text="Loading the SAML settings…"><ButtonShape /></Placeholder>}
      </PagePanel>
    );
  }
  const on = config.enabled;
  const saved = Boolean(config.idp_entity_id || config.idp_sso_url);
  const ready = Boolean(config.entity_id && config.acs_url);
  const ends = config.certificates.map((cert) => cert.not_valid_after).sort();
  const expired = ends.length > 0 && config.certificates.every((cert) => cert.expired);
  return (
    <SetupPanel
      {...about} name="SAML" on={on} saved={on || saved}
      state={on ? `Members can sign in with ${config.provider_name || 'SAML SSO'}.` : saved ? 'The details are saved, but nobody can sign in with them until it is on.' : 'Nobody signs in with it.'}
      notices={on && (
        <>
          {!ready && config.sp_problem && <p className="zq-form-warning">{config.sp_problem}</p>}
          {expired && <p className="zq-form-warning">Its signing certificate expired on {new Date(ends[ends.length - 1]).toLocaleDateString()}. Get the new one from your identity provider and add it here.</p>}
          <CopyValue label="Organization ID, asked for when signing in with SSO" value={orgId} />
        </>
      )}
    >
      <p>
        Create an app at your identity provider with the values below, then paste its details into the form. Its answers must be signed with SHA-256 or stronger;
        encrypted assertions aren’t supported yet.
      </p>
      {(ready || !on) && (
        <div className="zq-give">
          {config.entity_id && config.acs_url ? (
            <>
              <CopyValue label="Entity ID (Audience URI)" value={config.entity_id} />
              <CopyValue label="Assertion consumer service (ACS / Reply URL)" value={config.acs_url} />
              <div className="zq-between">
                <span className="zq-section-note">NameID: email address or persistent. Send the user&apos;s email in an &quot;email&quot; attribute if the NameID isn&apos;t one.</span>
                <button type="button" className="btn btn-secondary zq-btn-sm" onClick={downloadMetadata}>
                  <Download size={12} aria-hidden="true" /> Download metadata
                </button>
              </div>
            </>
          ) : (
            <p className="zq-form-warning">{config.sp_problem}</p>
          )}
        </div>
      )}

      <form onSubmit={save} className="zq-saml-form" aria-label="SAML settings">
        <label className="zq-check zq-saml-wide">
          <input type="checkbox" checked={form.enabled} onChange={(e) => set('enabled', e.target.checked)} />
          <span>Let members sign in with SAML</span>
        </label>
        <div>
          <label htmlFor={`${ids}-name`} className="form-label">Name shown at sign-in</label>
          <input id={`${ids}-name`} type="text" className="form-input" placeholder="Okta / Microsoft Entra ID"
            value={form.providerName} onChange={(e) => set('providerName', e.target.value)} />
        </div>
        <div>
          <label htmlFor={`${ids}-entity`} className="form-label">Identity provider’s entity ID (issuer)</label>
          <input id={`${ids}-entity`} type="text" className="form-input" placeholder="http://www.okta.com/exk..."
            value={form.idpEntityId} onChange={(e) => set('idpEntityId', e.target.value)} />
        </div>
        <div className="zq-saml-wide">
          <label htmlFor={`${ids}-sso`} className="form-label">Identity provider’s sign-in address (SSO URL, HTTP-Redirect)</label>
          <input id={`${ids}-sso`} type="url" className="form-input" placeholder="https://acme.okta.com/app/.../sso/saml"
            value={form.idpSsoUrl} onChange={(e) => set('idpSsoUrl', e.target.value)} />
        </div>
        <div className="zq-saml-wide">
          <label htmlFor={`${ids}-cert`} className="form-label">Signing certificate (PEM; add a second one while you replace it)</label>
          <textarea id={`${ids}-cert`} className="form-input zq-saml-cert" spellCheck={false}
            placeholder={'-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----'}
            value={form.certificates} onChange={(e) => set('certificates', e.target.value)} />
          {config.certificates.length > 0 && (
            <ul className="zq-saml-certs">
              {config.certificates.map((cert) => (
                <li key={cert.sha256_fingerprint} className={cert.expired ? 'zq-saml-cert-expired' : undefined}>
                  <strong>{cert.subject}</strong>
                  <span>SHA-256 {cert.sha256_fingerprint}</span>
                  <span>
                    {cert.expired ? 'Expired' : 'Valid until'} {new Date(cert.not_valid_after).toLocaleDateString()}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <label htmlFor={`${ids}-domains`} className="form-label">Allowed domains (use commas)</label>
          <input id={`${ids}-domains`} type="text" className="form-input" placeholder="acme.com"
            value={form.domains} onChange={(e) => set('domains', e.target.value)} />
        </div>
        <div>
          <label htmlFor={`${ids}-role`} className="form-label">Role of new members</label>
          <select id={`${ids}-role`} className="form-input" value={form.defaultRole}
            onChange={(e) => set('defaultRole', e.target.value as Form['defaultRole'])}>
            {Object.entries(ROLE_NAMES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </div>
        <label className="zq-check zq-saml-wide">
          <input type="checkbox" checked={form.autoProvision} onChange={(e) => set('autoProvision', e.target.checked)} />
          <span>Create an account at somebody’s first sign-in</span>
        </label>
        <div className="zq-saml-wide">
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? 'Saving…' : 'Save SAML settings'}
          </button>
        </div>
      </form>
    </SetupPanel>
  );
}
