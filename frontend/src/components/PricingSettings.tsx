import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { apiFetch } from '../api/client';
import Placeholder, { FormShape } from './Placeholder';

const EMPTY = {
  live: false,
  azure: false, azureRegion: 'eastus',
  aws: false, awsRegion: 'us-east-1', awsKeyId: '', awsSecret: '',
  gcp: false, gcpRegion: 'us-central1', gcpKey: '',
  opencost: false, opencostUrl: '', opencostToken: '',
};
type Form = typeof EMPTY;

/** Saved secrets come back masked ("abc...xyz"): sent back as null, which keeps the saved one. */
const secretToSave = (value: string) => (value.includes('...') || value.includes('••') ? null : value);

/** Where ZELQORA gets the prices for the idle-cost estimate: list prices, or an organization's own provider. */
export default function PricingSettings({ onSaved }: { onSaved: () => void }) {
  const [form, setForm] = useState<Form>(EMPTY);
  // Until the saved settings are shown, saving would write the empty form over them.
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    let current = true;
    apiFetch('/api/v1/cost-radar/pricing/config')
      .then((res) => (res.ok ? res.json() : null))
      .then((cfg) => {
        if (!current) return;
        if (!cfg) {
          setState('failed');
          return;
        }
        setForm({
          live: Boolean(cfg.live_pricing_enabled),
          azure: Boolean(cfg.azure_live_enabled), azureRegion: cfg.azure_region || EMPTY.azureRegion,
          aws: Boolean(cfg.aws_live_enabled), awsRegion: cfg.aws_region || EMPTY.awsRegion,
          awsKeyId: cfg.aws_access_key_id || '', awsSecret: cfg.masked_aws_secret_key || '',
          gcp: Boolean(cfg.gcp_live_enabled), gcpRegion: cfg.gcp_region || EMPTY.gcpRegion, gcpKey: cfg.masked_gcp_billing_api_key || '',
          opencost: Boolean(cfg.opencost_enabled), opencostUrl: cfg.opencost_url || '', opencostToken: cfg.masked_opencost_token || '',
        });
        setState('ready');
      })
      .catch(() => { if (current) setState('failed'); });
    return () => { current = false; };
  }, []);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setMessage(null);
    try {
      const res = await apiFetch('/api/v1/cost-radar/pricing/config', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          live_pricing_enabled: form.live,
          azure_live_enabled: form.azure,
          azure_region: form.azureRegion.trim() || EMPTY.azureRegion,
          aws_live_enabled: form.aws,
          aws_region: form.awsRegion.trim() || EMPTY.awsRegion,
          aws_access_key_id: form.awsKeyId.trim(),
          aws_secret_access_key: secretToSave(form.awsSecret),
          gcp_live_enabled: form.gcp,
          gcp_region: form.gcpRegion.trim() || EMPTY.gcpRegion,
          gcp_billing_api_key: secretToSave(form.gcpKey),
          opencost_enabled: form.opencost,
          opencost_url: form.opencostUrl.trim(),
          opencost_token: secretToSave(form.opencostToken),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setMessage({ ok: false, text: typeof data.detail === 'string' ? data.detail : 'The price settings couldn’t be saved.' });
        return;
      }
      setForm((prev) => ({
        ...prev,
        awsSecret: data.masked_aws_secret_key || prev.awsSecret,
        gcpKey: data.masked_gcp_billing_api_key || prev.gcpKey,
        opencostToken: data.masked_opencost_token || prev.opencostToken,
      }));
      setMessage({ ok: true, text: 'Price settings saved.' });
      onSaved();
    } catch {
      setMessage({ ok: false, text: 'The price settings couldn’t be saved. Check your connection and try again.' });
    } finally {
      setSaving(false);
    }
  };

  const toggle = (key: 'live' | 'azure' | 'aws' | 'gcp' | 'opencost', label: string) => (
    <label className="zq-check">
      <input type="checkbox" checked={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.checked })} />
      <span>{label}</span>
    </label>
  );
  const field = (key: Exclude<keyof Form, 'live' | 'azure' | 'aws' | 'gcp' | 'opencost'>, label: string, type = 'text', placeholder = '') => (
    <label className="zq-field">
      <span>{label}</span>
      <input
        type={type}
        className="form-input"
        autoComplete="off"
        placeholder={placeholder}
        value={form[key]}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
      />
    </label>
  );

  if (state === 'loading') return <Placeholder text="Loading the price settings…"><FormShape fields={4} /></Placeholder>;
  if (state === 'failed') {
    return <div className="zq-approvals-error" role="alert"><span>Couldn’t load the price settings. Close and open them to try again.</span></div>;
  }

  return (
    <form onSubmit={save} className="zq-inline-form" aria-label="Price settings">
      {toggle('live', 'Use current prices from the providers below (kept for 6 hours). Off: typical list prices.')}
      <div className="zq-tiles zq-tiles--wide">
        <fieldset className="zq-fieldset">
          <legend>Azure</legend>
          {toggle('azure', 'Use Azure prices (no key needed)')}
          {field('azureRegion', 'Azure region')}
        </fieldset>
        <fieldset className="zq-fieldset">
          <legend>AWS</legend>
          {toggle('aws', 'Use AWS prices')}
          {field('awsRegion', 'AWS region')}
          {field('awsKeyId', 'AWS access key ID')}
          {field('awsSecret', 'AWS secret access key', 'password')}
        </fieldset>
        <fieldset className="zq-fieldset">
          <legend>Google Cloud</legend>
          {toggle('gcp', 'Use Google Cloud prices')}
          {field('gcpRegion', 'Google Cloud region')}
          {field('gcpKey', 'Google Cloud Billing API key', 'password')}
        </fieldset>
        <fieldset className="zq-fieldset">
          <legend>OpenCost</legend>
          {toggle('opencost', 'Use your own OpenCost server')}
          {field('opencostUrl', 'OpenCost address', 'url', 'https://opencost.example.com/model/nodePricing')}
          {field('opencostToken', 'OpenCost token (optional)', 'password')}
        </fieldset>
      </div>
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? 'Saving…' : 'Save price settings'}</button>
        {message && <span role={message.ok ? 'status' : 'alert'} className={message.ok ? 'zq-form-ok' : 'zq-form-error'}>{message.text}</span>}
      </div>
    </form>
  );
}
