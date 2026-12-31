import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { request } from '../api/request';
import { useAnswer } from '../hooks/useAnswer';
import type { TriggerToast } from '../hooks/useToast';
import { soundFx } from '../utils/audioFx';
import { messageOf } from '../utils/incidents';
import { secretToSave } from '../utils/secrets';
import PagePanel, { LoadProblem, WHO } from './PagePanel';
import Placeholder, { ButtonShape } from './Placeholder';

/** GET and POST /api/v1/settings/observability-context */
interface ContextConfig {
  prometheus_enabled?: boolean;
  prometheus_url?: string;
  /** The saved token, shown in part. */
  masked_prometheus_token?: string;
  loki_enabled?: boolean;
  loki_url?: string;
  masked_loki_token?: string;
  query_window_minutes?: number;
  max_log_lines?: number;
}

/** What one service answered; null when it has no address. */
type Probe = { reachable?: boolean; message?: string } | null;

const URL = '/api/v1/settings/observability-context';

const formFrom = (c: ContextConfig) => ({
  promOn: Boolean(c.prometheus_enabled), promUrl: c.prometheus_url || '', promToken: c.masked_prometheus_token || '',
  lokiOn: Boolean(c.loki_enabled), lokiUrl: c.loki_url || '', lokiToken: c.masked_loki_token || '',
  minutes: String(c.query_window_minutes || 15), lines: String(c.max_log_lines || 30),
});
type Form = ReturnType<typeof formFrom>;

const SERVICES = [
  { name: 'Prometheus', on: 'promOn', url: 'promUrl', token: 'promToken', example: 'https://prometheus.example.com' },
  { name: 'Loki', on: 'lokiOn', url: 'lokiUrl', token: 'lokiToken', example: 'https://loki.example.com' },
] as const;

/** Where diagnoses look up a failing pod's metrics and earlier logs (admins only). */
export default function ObservabilityCard({ triggerToast }: { triggerToast?: TriggerToast }) {
  const { data, error, reload } = useAnswer<ContextConfig>(URL);
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState<'' | 'save' | 'test'>('');
  const [results, setResults] = useState<{ ok: boolean; text: string }[]>([]);
  useEffect(() => { if (data) setForm(formFrom(data)); }, [data]);

  const set = (patch: Partial<Form>) => {
    setForm((prev) => prev && { ...prev, ...patch });
    setResults([]);
  };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!form) return;
    soundFx.playClick();
    setBusy('save');
    try {
      // As saved: the server forgets a token when its address moves to another host and no new one is given.
      setForm(formFrom(await request<ContextConfig>(URL, 'Could not save the settings.', 'POST', {
        prometheus_enabled: form.promOn, prometheus_url: form.promUrl.trim(), prometheus_auth_token: secretToSave(form.promToken),
        loki_enabled: form.lokiOn, loki_url: form.lokiUrl.trim(), loki_auth_token: secretToSave(form.lokiToken),
        query_window_minutes: Number(form.minutes) || 15, max_log_lines: Number(form.lines) || 30,
      })));
      triggerToast?.('Prometheus and Loki settings saved.', 'success');
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    } finally {
      setBusy('');
    }
  };

  const verify = async () => {
    if (!form) return;
    soundFx.playClick();
    setBusy('test');
    setResults([]);
    try {
      const answer = await request<{ prometheus?: Probe; loki?: Probe }>(`${URL}/verify`, 'The server could not be reached.', 'POST', {
        prometheus_url: form.promOn ? form.promUrl.trim() : '', prometheus_auth_token: form.promOn ? form.promToken : '',
        loki_url: form.lokiOn ? form.lokiUrl.trim() : '', loki_auth_token: form.lokiOn ? form.lokiToken : '',
      });
      setResults(([['Prometheus', answer.prometheus], ['Loki', answer.loki]] as const).flatMap(([name, probe]) => (
        probe ? [{ ok: Boolean(probe.reachable), text: probe.reachable ? `${name} answers.` : `${name} doesn’t answer: ${probe.message || 'no reason given'}` }] : []
      )));
    } catch (err) {
      setResults([{ ok: false, text: messageOf(err) }]);
    } finally {
      setBusy('');
    }
  };

  return (
    <PagePanel title="Prometheus and Loki" note="Gives diagnoses a failing pod’s CPU, memory and restarts from Prometheus, and its earlier logs from Loki." who={WHO.admins}>
      {!form ? (error ? <LoadProblem what="the Prometheus and Loki settings" error={error} onRetry={reload} /> : <Placeholder text="Loading the Prometheus and Loki settings…"><ButtonShape /></Placeholder>) : (
        <form className="zq-settings-form" onSubmit={save} aria-label="Prometheus and Loki settings">
          {SERVICES.map(({ name, on, url, token, example }) => (
            <fieldset key={name} className="zq-fieldset">
              <legend>{name}</legend>
              <label className="zq-check">
                <input type="checkbox" checked={form[on]} onChange={(e) => set({ [on]: e.target.checked })} />
                <span>Use {name}</span>
              </label>
              {form[on] && <div className="zq-tiles zq-tiles--fields">
                <label className="zq-field"><span>{name} address</span>
                  <input type="url" className="form-input" placeholder={example} required value={form[url]} onChange={(e) => set({ [url]: e.target.value })} /></label>
                <label className="zq-field"><span>{name} token (optional)</span>
                  <input type="password" className="form-input" autoComplete="off" value={form[token]} onChange={(e) => set({ [token]: e.target.value })} /></label>
              </div>}
            </fieldset>
          ))}
          {(form.promOn || form.lokiOn) && <div className="zq-tiles zq-tiles--fields">
            <label className="zq-field"><span>Minutes to look back</span>
              <input type="number" min={1} max={1440} required className="form-input" value={form.minutes} onChange={(e) => set({ minutes: e.target.value })} /></label>
            <label className="zq-field"><span>Log lines at most</span>
              <input type="number" min={5} max={200} required className="form-input" value={form.lines} onChange={(e) => set({ lines: e.target.value })} /></label>
          </div>}
          {results.map(({ ok, text }) => <p key={text} className={ok ? 'zq-form-ok' : 'zq-form-error'} role={ok ? 'status' : 'alert'}>{text}</p>)}
          <div className="zq-row-wrap">
            <button type="submit" className="btn btn-secondary" disabled={busy !== ''}>{busy === 'save' ? 'Saving…' : 'Save these settings'}</button>
            {(form.promOn || form.lokiOn) && (
              <button type="button" className="btn btn-secondary" onClick={verify} disabled={busy !== '' || !((form.promOn && form.promUrl.trim()) || (form.lokiOn && form.lokiUrl.trim()))}>{busy === 'test' ? 'Testing…' : 'Test the connection'}</button>
            )}
          </div>
        </form>
      )}
    </PagePanel>
  );
}
