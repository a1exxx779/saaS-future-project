import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { apiFetch } from '../api/client';
import Placeholder, { FormShape } from './Placeholder';

const EMPTY = { argocd: false, argocdUrl: '', argocdToken: '', flux: false, fluxUrl: '', fluxToken: '', fluxNamespace: 'flux-system' };
type Form = typeof EMPTY;

/** Saved tokens come back masked ("abc...xyz"): sent back as null, which keeps the saved one. */
const tokenToSave = (value: string) => (value.includes('...') || value.includes('••') ? null : value);
const CONFIG = '/api/v1/gitops/controllers/config';
const send = (url: string, method: string, body: object) =>
  apiFetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
const reason = (data: { detail?: unknown }, otherwise: string) => (typeof data.detail === 'string' ? data.detail : otherwise);

/** Where ZELQORA reads the state of Argo CD and Flux. Only an admin can see and change it. */
export default function ControllerForm({ onSaved }: { onSaved: () => void }) {
  const [form, setForm] = useState<Form>(EMPTY);
  // Until the saved settings are shown, saving would write the empty form over them.
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [busy, setBusy] = useState<'' | 'saving' | 'testing'>('');
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    let current = true;
    apiFetch(CONFIG)
      .then((res) => (res.ok ? res.json() : null))
      .then((cfg) => {
        if (!current) return;
        if (!cfg) {
          setState('failed');
          return;
        }
        setForm({
          argocd: Boolean(cfg.argocd_enabled), argocdUrl: cfg.argocd_url || '', argocdToken: cfg.masked_argocd_token || '',
          flux: Boolean(cfg.flux_enabled), fluxUrl: cfg.flux_url || '', fluxToken: cfg.masked_flux_token || '',
          fluxNamespace: cfg.flux_namespace || EMPTY.fluxNamespace,
        });
        setState('ready');
      })
      .catch(() => { if (current) setState('failed'); });
    return () => { current = false; };
  }, []);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy('saving');
    setMessage(null);
    try {
      const res = await send(CONFIG, 'PUT', {
        argocd_enabled: form.argocd,
        argocd_url: form.argocdUrl.trim(),
        argocd_token: tokenToSave(form.argocdToken),
        flux_enabled: form.flux,
        flux_url: form.fluxUrl.trim(),
        flux_token: tokenToSave(form.fluxToken),
        flux_namespace: form.fluxNamespace.trim() || EMPTY.fluxNamespace,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setMessage({ ok: false, text: reason(data, 'The settings couldn’t be saved.') });
        return;
      }
      setForm((prev) => ({
        ...prev, argocdToken: data.masked_argocd_token || prev.argocdToken, fluxToken: data.masked_flux_token || prev.fluxToken,
      }));
      setMessage({ ok: true, text: 'Argo CD and Flux settings saved.' });
      onSaved();
    } catch {
      setMessage({ ok: false, text: 'The settings couldn’t be saved. Check your connection and try again.' });
    } finally {
      setBusy('');
    }
  };

  const test = async () => {
    setBusy('testing');
    setMessage(null);
    try {
      const res = await send('/api/v1/gitops/controllers/verify', 'POST', {
        argocd_url: form.argocdUrl.trim() || null,
        argocd_token: form.argocdToken || null,
        flux_url: form.fluxUrl.trim() || null,
        flux_token: form.fluxToken || null,
        flux_namespace: form.fluxNamespace.trim() || EMPTY.fluxNamespace,
      });
      const data = await res.json().catch(() => ({}));
      setMessage(res.ok && data.success
        ? { ok: true, text: 'The connection works.' }
        : { ok: false, text: data.argocd?.error || data.flux?.error || reason(data, 'The connection doesn’t work.') });
    } catch {
      setMessage({ ok: false, text: 'The connection couldn’t be tested. Check your connection and try again.' });
    } finally {
      setBusy('');
    }
  };

  const toggle = (key: 'argocd' | 'flux', label: string) => (
    <label className="zq-check">
      <input type="checkbox" checked={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.checked })} />
      <span>{label}</span>
    </label>
  );
  const field = (key: Exclude<keyof Form, 'argocd' | 'flux'>, label: string, type: string, placeholder: string) => (
    <label className="zq-field">
      <span>{label}</span>
      <input
        type={type} className="form-input" autoComplete="off" placeholder={placeholder} value={form[key]}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
      />
    </label>
  );

  if (state === 'loading') return <Placeholder text="Loading the Argo CD and Flux settings…"><FormShape fields={4} /></Placeholder>;
  if (state === 'failed') {
    return <div className="zq-approvals-error" role="alert"><span>Couldn’t load the Argo CD and Flux settings. Close and open them to try again.</span></div>;
  }

  return (
    <form onSubmit={save} className="zq-inline-form" aria-label="Argo CD and Flux settings">
      <div className="zq-tiles zq-tiles--fields">
        <fieldset className="zq-fieldset">
          <legend>Argo CD</legend>
          {toggle('argocd', 'Read from Argo CD')}
          {field('argocdUrl', 'Argo CD address', 'url', 'https://argocd.example.com')}
          {field('argocdToken', 'Argo CD token', 'password', '')}
        </fieldset>
        <fieldset className="zq-fieldset">
          <legend>Flux</legend>
          {toggle('flux', 'Read from Flux')}
          {field('fluxUrl', 'Flux address', 'url', 'https://flux-api.example.com')}
          {field('fluxToken', 'Flux token', 'password', '')}
          {field('fluxNamespace', 'Flux namespace', 'text', 'flux-system')}
        </fieldset>
      </div>
      <p className="zq-section-note">Tokens are stored encrypted.</p>
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={busy !== ''}>{busy === 'saving' ? 'Saving…' : 'Save these settings'}</button>
        <button type="button" className="btn btn-secondary" disabled={busy !== ''} onClick={test}>{busy === 'testing' ? 'Testing…' : 'Test the connection'}</button>
        {message && <span role={message.ok ? 'status' : 'alert'} className={message.ok ? 'zq-form-ok' : 'zq-form-error'}>{message.text}</span>}
      </div>
    </form>
  );
}
