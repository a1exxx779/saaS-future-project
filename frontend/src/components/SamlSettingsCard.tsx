import { useCallback, useEffect, useId, useState } from 'react';
import type { FormEvent } from 'react';
import { Check, Copy, Download, KeyRound, ShieldCheck } from 'lucide-react';
import { apiFetch } from '../api/client';
import type { OrgSamlConfig } from '../types/api';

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

function CopyValue({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="zq-saml-sp-row">
      <div>
        <div className="zq-saml-sp-label">{label}</div>
        <code className="zq-saml-sp-value">{value}</code>
      </div>
      <button type="button" className="btn btn-secondary zq-saml-copy" onClick={copy} aria-label={`Copy ${label}`}>
        {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />} {copied ? 'Copied' : 'Copy'}
      </button>
    </div>
  );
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

  return (
    <section className="zq-saml" aria-labelledby={`${ids}-title`}>
      <div className="zq-saml-head">
        <div className="zq-row">
          <ShieldCheck size={18} color="var(--color-violet-500)" aria-hidden="true" />
          <h3 id={`${ids}-title`}>SAML Single Sign-On</h3>
        </div>
        {form && (
          <label className="zq-saml-check">
            <input type="checkbox" checked={form.enabled} onChange={(e) => set('enabled', e.target.checked)} />
            <span>Enable SAML SSO for {orgId}</span>
          </label>
        )}
      </div>
      <p className="zq-saml-intro">
        For Okta, Microsoft Entra ID, Google Workspace or any SAML 2.0 identity provider. Create an app there with the
        values below, then paste the identity provider&apos;s details into the form. Answers must be signed with SHA-256
        or stronger; encrypted assertions aren&apos;t supported yet.
      </p>

      {loadError && <p className="zq-saml-problem" role="alert">Couldn&apos;t load the SAML settings: {loadError}</p>}

      {config && (
        <div className="zq-saml-sp">
          {config.entity_id && config.acs_url ? (
            <>
              <CopyValue label="Entity ID (Audience URI)" value={config.entity_id} />
              <CopyValue label="Assertion consumer service (ACS / Reply URL)" value={config.acs_url} />
              <div className="zq-saml-sp-foot">
                <span>NameID: email address or persistent. Send the user&apos;s email in an &quot;email&quot; attribute if the NameID isn&apos;t one.</span>
                <button type="button" className="btn btn-secondary zq-saml-copy" onClick={downloadMetadata}>
                  <Download size={12} aria-hidden="true" /> Download metadata
                </button>
              </div>
            </>
          ) : (
            <p className="zq-saml-problem">{config.sp_problem}</p>
          )}
        </div>
      )}

      {form && (
        <form onSubmit={save} className="zq-saml-form">
          <div>
            <label htmlFor={`${ids}-name`} className="form-label">Provider Display Name</label>
            <input id={`${ids}-name`} type="text" className="form-input" placeholder="Okta / Microsoft Entra ID"
              value={form.providerName} onChange={(e) => set('providerName', e.target.value)} />
          </div>
          <div>
            <label htmlFor={`${ids}-entity`} className="form-label">Identity Provider Entity ID (Issuer)</label>
            <input id={`${ids}-entity`} type="text" className="form-input" placeholder="http://www.okta.com/exk..."
              value={form.idpEntityId} onChange={(e) => set('idpEntityId', e.target.value)} />
          </div>
          <div className="zq-saml-wide">
            <label htmlFor={`${ids}-sso`} className="form-label">Identity Provider Sign-In URL (SSO URL, HTTP-Redirect)</label>
            <input id={`${ids}-sso`} type="url" className="form-input" placeholder="https://acme.okta.com/app/.../sso/saml"
              value={form.idpSsoUrl} onChange={(e) => set('idpSsoUrl', e.target.value)} />
          </div>
          <div className="zq-saml-wide">
            <label htmlFor={`${ids}-cert`} className="form-label">Signing Certificate (PEM; add a second one while rotating)</label>
            <textarea id={`${ids}-cert`} className="form-input zq-saml-cert" spellCheck={false}
              placeholder={'-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----'}
              value={form.certificates} onChange={(e) => set('certificates', e.target.value)} />
            {config && config.certificates.length > 0 && (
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
            <label htmlFor={`${ids}-domains`} className="form-label">Allowed Email Domains (comma-separated)</label>
            <input id={`${ids}-domains`} type="text" className="form-input" placeholder="acme.com"
              value={form.domains} onChange={(e) => set('domains', e.target.value)} />
          </div>
          <div>
            <label htmlFor={`${ids}-role`} className="form-label">Default Role for New SSO Users</label>
            <select id={`${ids}-role`} className="form-input" value={form.defaultRole}
              onChange={(e) => set('defaultRole', e.target.value as Form['defaultRole'])}>
              <option value="viewer">viewer</option>
              <option value="operator">operator</option>
              <option value="admin">admin</option>
            </select>
          </div>
          <label className="zq-saml-check zq-saml-wide">
            <input type="checkbox" checked={form.autoProvision} onChange={(e) => set('autoProvision', e.target.checked)} />
            <span>Auto-provision (JIT) new members on first SSO login</span>
          </label>
          <div className="zq-saml-wide">
            <button type="submit" className="btn btn-primary" disabled={saving}>
              <KeyRound size={15} aria-hidden="true" /> {saving ? 'Saving...' : 'Save SAML Configuration'}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
