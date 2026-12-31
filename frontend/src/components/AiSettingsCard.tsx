import { useEffect, useId, useState } from 'react';
import type { FormEvent } from 'react';
import { Eye, EyeOff, RefreshCw } from 'lucide-react';
import { request } from '../api/request';
import { useAnswer } from '../hooks/useAnswer';
import type { TriggerToast } from '../hooks/useToast';
import { AI_PROVIDERS, getAiProvider } from '../utils/aiProviders';
import { soundFx } from '../utils/audioFx';
import { messageOf } from '../utils/incidents';
import { isMasked, secretToSave } from '../utils/secrets';
import AiInvestigationToggle from './AiInvestigationToggle';
import PagePanel, { LoadProblem, WHO } from './PagePanel';
import Placeholder, { ButtonShape } from './Placeholder';

/** GET and POST /api/v1/settings/ai-config */
interface AiConfig {
  enabled?: boolean;
  auto_heal?: boolean;
  investigate?: boolean;
  provider?: string;
  base_url?: string;
  /** The saved key, shown in part. */
  masked_api_key?: string;
  model_name?: string;
}

interface VerifyAnswer {
  success?: boolean;
  message?: string;
  latency_ms?: number;
  model?: string;
  auto_switched?: boolean;
  available_models?: string[];
}

const URL = '/api/v1/settings/ai-config';

const formFrom = (c: AiConfig) => {
  const preset = getAiProvider(c.provider || 'groq');
  return {
    enabled: c.enabled ?? false, autoHeal: c.auto_heal ?? true, investigate: c.investigate ?? false, provider: preset.id,
    baseUrl: c.base_url || preset.baseUrl, key: c.masked_api_key || '', model: c.model_name || preset.defaultModel,
  };
};
type Form = ReturnType<typeof formFrom>;

/** The AI an organization uses with its own key (admins only). */
export default function AiSettingsCard({ triggerToast }: { triggerToast?: TriggerToast }) {
  const ids = useId();
  const { data, error, reload } = useAnswer<AiConfig>(URL);
  const [form, setForm] = useState<Form | null>(null);
  const [showKey, setShowKey] = useState(false);
  const [busy, setBusy] = useState<'' | 'models' | 'test' | 'save'>('');
  const [test, setTest] = useState<{ ok: boolean; text: string } | null>(null);
  const [models, setModels] = useState<string[]>([]);
  useEffect(() => { if (data) setForm(formFrom(data)); }, [data]);

  const set = (patch: Partial<Form>) => setForm((prev) => prev && { ...prev, ...patch });
  const about = { title: 'Your own AI', note: 'Uses an AI service, with your own key, for diagnoses and the copilot. Without one, the built-in rules answer.', who: WHO.admins };
  if (!form) {
    return (
      <PagePanel {...about}>
        {error ? <LoadProblem what="the AI settings" error={error} onRetry={reload} /> : <Placeholder text="Loading the AI settings…"><ButtonShape /></Placeholder>}
      </PagePanel>
    );
  }

  const preset = getAiProvider(form.provider);
  // The saved key comes back in part: it can be kept on save, but not used to test a connection.
  const savedKeyShown = isMasked(form.key);
  const needsKey = !preset.keyless && (!form.key || savedKeyShown);

  const changeProvider = (id: string) => {
    const next = getAiProvider(id);
    // The server drops a saved key when the provider's address changes, so a masked one would only mislead.
    set({ provider: next.id, baseUrl: next.baseUrl, model: next.defaultModel, ...(savedKeyShown && { key: '' }) });
    setModels([]);
    setTest(null);
  };

  /** One request at a time; a key that isn't there or is only the saved one's mask is asked for first. */
  const withKey = async (kind: 'models' | 'test', purpose: string, run: () => Promise<void>) => {
    if (needsKey) {
      triggerToast?.(savedKeyShown ? `Enter the API key again to ${purpose}: the saved key isn't shown.` : `Enter an API key first to ${purpose}.`, 'warning');
      return;
    }
    soundFx.playClick();
    setBusy(kind);
    try {
      await run();
    } finally {
      setBusy('');
    }
  };

  const lookUp = () => withKey('models', 'look up the models', async () => {
    try {
      const found = await request<{ models?: string[]; message?: string }>(`${URL}/models`, 'The provider could not be reached.', 'POST', { api_key: form.key, base_url: form.baseUrl, provider: form.provider });
      setModels(found.models || []);
      if (found.models?.length) triggerToast?.(`Found ${found.models.length} models. Choose one in the Model field.`, 'success');
      else triggerToast?.(`No models found: ${found.message || 'check the key and the address'}`, 'warning');
    } catch (err) {
      triggerToast?.(messageOf(err), 'error');
    }
  });

  const verify = () => withKey('test', 'test it', async () => {
    setTest(null);
    try {
      const answer = await request<VerifyAnswer>(`${URL}/verify`, 'The provider could not be reached.', 'POST', { api_key: form.key, base_url: form.baseUrl, model_name: form.model, provider: form.provider });
      if (answer.model && answer.auto_switched) set({ model: answer.model });
      if (answer.available_models) setModels(answer.available_models);
      setTest({ ok: Boolean(answer.success), text: `${answer.message || ''}${answer.success && answer.latency_ms ? ` (${answer.latency_ms} ms)` : ''}` });
    } catch (err) {
      setTest({ ok: false, text: messageOf(err) });
    }
  });

  const save = async (e: FormEvent) => {
    e.preventDefault();
    soundFx.playClick();
    setBusy('save');
    try {
      setForm(formFrom(await request<AiConfig>(URL, 'the server could not be reached', 'POST', {
        enabled: form.enabled, auto_heal: form.autoHeal, investigate: form.investigate, provider: form.provider, base_url: form.baseUrl,
        api_key: secretToSave(form.key), model_name: form.model,
      })));
      triggerToast?.('AI settings saved.', 'success');
    } catch (err) {
      triggerToast?.(`AI settings not saved: ${messageOf(err)}`, 'error');
    } finally {
      setBusy('');
    }
  };

  return (
    <PagePanel {...about}>
      <form className="zq-settings-form" onSubmit={save} aria-label="AI settings">
        <label className={`zq-option${form.enabled ? ' zq-option--on' : ''}`}>
          <span>
            <span className="zq-option-title">Use your own AI</span>
            <span className="zq-option-note" id={`${ids}-enabled`}>When this is off, nothing is sent to an AI provider, and ZELQORA prepares no fixes by itself.</span>
          </span>
          <input type="checkbox" aria-label="Use your own AI" aria-describedby={`${ids}-enabled`} checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
        </label>
        {form.enabled && (
          <>
            <div className="zq-tiles zq-tiles--fields">
              <label className="zq-field"><span>Provider</span>
                <select className="form-input" aria-label="AI provider" value={form.provider} onChange={(e) => changeProvider(e.target.value)}>
                  {AI_PROVIDERS.map((p) => <option key={p.id} value={p.id}>{p.option}</option>)}
                </select></label>
              <div className="zq-field">
                <label htmlFor={`${ids}-key`}>API key (stored encrypted)</label>
                <div className="zq-with-button">
                  <input
                    id={`${ids}-key`} className="form-input" type={showKey ? 'text' : 'password'} aria-label="API key" autoComplete="off" spellCheck={false}
                    placeholder={preset.keyPlaceholder} value={form.key} onChange={(e) => { set({ key: e.target.value }); setTest(null); }}
                  />
                  <button type="button" className="btn btn-secondary" onClick={() => setShowKey(!showKey)} aria-label={showKey ? 'Hide the API key' : 'Show the API key'}>
                    {showKey ? <EyeOff size={15} aria-hidden="true" /> : <Eye size={15} aria-hidden="true" />}
                  </button>
                </div>
              </div>
            </div>
            <div className="zq-settings-form">
              <div className="zq-field">
                <label htmlFor={`${ids}-url`}>Address</label>
                <input
                  id={`${ids}-url`} className="form-input" aria-label="API address" readOnly={preset.fixedBaseUrl} placeholder={preset.baseUrlPlaceholder}
                  value={form.baseUrl} onChange={(e) => { set({ baseUrl: e.target.value }); setTest(null); }}
                />
                {preset.fixedBaseUrl && <p className="zq-field-hint">Claude is only called at Anthropic&apos;s own address.</p>}
                {form.provider === 'azure_openai' && <p className="zq-field-hint">Your resource&apos;s v1 address, ending in /openai/v1. The model is your deployment name.</p>}
              </div>
              <div className="zq-field">
                <label htmlFor={`${ids}-model`}>Model</label>
                <div className="zq-with-button">
                  <input
                    id={`${ids}-model`} className="form-input" list={`${ids}-models`} aria-label="Model" spellCheck={false}
                    placeholder={form.provider === 'azure_openai' ? 'Your deployment name' : preset.defaultModel || 'Model id'}
                    value={form.model} onChange={(e) => { set({ model: e.target.value }); setTest(null); }}
                  />
                  <button type="button" className="btn btn-secondary" onClick={lookUp} disabled={busy !== '' || needsKey} title="Look up the models this service offers">
                    <RefreshCw size={14} aria-hidden="true" /> {busy === 'models' ? 'Looking up…' : 'Look up'}
                  </button>
                </div>
                <datalist id={`${ids}-models`}>{models.map((m) => <option key={m} value={m} />)}</datalist>
                {preset.models.length > 0 && (
                  <div className="zq-row-actions" role="group" aria-label="Common models">
                    {preset.models.map((m) => (
                      <button key={m} type="button" className="btn btn-secondary zq-btn-sm zq-model" aria-pressed={form.model === m} onClick={() => { set({ model: m }); setTest(null); }}>{m}</button>
                    ))}
                  </div>
                )}
              </div>
            </div>
            <div>
              <label className={`zq-option${form.autoHeal ? ' zq-option--on' : ''}`}>
                <span>
                  <span className="zq-option-title">Prepare fixes automatically</span>
                  <span className="zq-option-note" id={`${ids}-heal`}>
                    When a pod fails, ZELQORA prepares the fix by itself. It waits for your approval on the Approvals page, unless the cluster&apos;s rules let fixes run without asking.
                  </span>
                </span>
                <input type="checkbox" aria-label="Prepare fixes automatically" aria-describedby={`${ids}-heal`} checked={form.autoHeal} onChange={(e) => set({ autoHeal: e.target.checked })} />
              </label>
              <AiInvestigationToggle checked={form.investigate} onChange={(investigate) => set({ investigate })} />
            </div>
          </>
        )}
        {form.enabled && test && <p className={test.ok ? 'zq-form-ok' : 'zq-form-error'} role={test.ok ? 'status' : 'alert'}>{test.ok ? 'The key works. ' : 'The test failed. '}{test.text}</p>}
        <div className="zq-row-wrap">
          <button type="submit" className="btn btn-primary" disabled={busy !== ''}>{busy === 'save' ? 'Saving…' : 'Save AI settings'}</button>
          {form.enabled && <button type="button" className="btn btn-secondary" onClick={verify} disabled={busy !== ''}>{busy === 'test' ? 'Testing…' : 'Test the key'}</button>}
        </div>
      </form>
    </PagePanel>
  );
}
