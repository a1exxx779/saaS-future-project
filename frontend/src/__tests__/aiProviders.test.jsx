import React from 'react';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import process from 'node:process';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import SettingsPage from '../pages/SettingsPage';
import AiChatWindow from '../components/AiChatWindow';
import { AI_PROVIDERS, formatAiProviderLabel, getAiProvider } from '../utils/aiProviders';

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, apiFetch: vi.fn() };
});

import { apiFetch } from '../api/client';

const json = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));

const SAVED_GROQ = {
  enabled: true,
  provider: 'groq',
  base_url: 'https://api.groq.com/openai/v1',
  api_key_configured: true,
  masked_api_key: 'gsk_abc...wxyz',
  model_name: 'openai/gpt-oss-120b',
  auto_heal: true,
  ready: true,
};

function server({ aiConfig = SAVED_GROQ, save = null } = {}) {
  const posts = [];
  apiFetch.mockImplementation((input, init = {}) => {
    const url = String(input);
    if (init.method === 'POST') posts.push({ url, body: JSON.parse(init.body || '{}') });
    if (url === '/api/v1/settings/ai-config' && init.method === 'POST') {
      return save ? save(JSON.parse(init.body)) : json({ ...aiConfig, ...JSON.parse(init.body), masked_api_key: 'sk-ant-...9999' });
    }
    if (url === '/api/v1/settings/ai-config') return json(aiConfig);
    if (url.endsWith('/ai-config/verify')) return json({ success: true, latency_ms: 812, model: 'claude-opus-5-5', message: 'ok' });
    if (url === '/api/v1/system/status') return json({ version: '2.1.0', ready: true });
    return json({});
  });
  return posts;
}

async function renderSettings() {
  const triggerToast = vi.fn();
  render(<SettingsPage triggerToast={triggerToast} user={{ email: 'admin@acme.test', role: 'admin', org_id: 'org-acme' }} />);
  expect(await screen.findByLabelText('AI provider')).toHaveValue('groq');
  return triggerToast;
}

// Issue #75, item 29 part B: the Settings page offers the providers the server supports (part A, #130).
describe('AI providers', () => {
  it('match the server list: ids, endpoints and default models', () => {
    const backend = readFileSync(resolve(process.cwd(), '../backend/app/services/ai_providers.py'), 'utf8');
    const serverIds = [...backend.matchAll(/^\s+id="([a-z_]+)",/gm)].map((m) => m[1]);
    expect(AI_PROVIDERS.map((p) => p.id).sort()).toEqual(serverIds.sort());
    for (const preset of AI_PROVIDERS) {
      const anthropicUrl = backend.match(/^ANTHROPIC_BASE_URL = "(.+)"/m)[1];
      const block = backend.split(`id="${preset.id}",`)[1].split('ProviderSpec(')[0]
        .replace('base_url=ANTHROPIC_BASE_URL', `base_url="${anthropicUrl}"`);
      expect(block).toContain(`default_model="${preset.defaultModel}"`);
      expect(block).toContain(`base_url=${preset.baseUrl ? `"${preset.baseUrl}"` : '""'}`);
    }
  });

  it('name the model that answers in the copilot chat', () => {
    expect(formatAiProviderLabel('anthropic', 'claude-sonnet-5-5')).toBe('Claude (claude-sonnet-5-5)');
    expect(formatAiProviderLabel('anthropic', '')).toBe('Claude (claude-opus-5-5)');
    expect(formatAiProviderLabel('groq', 'openai/gpt-oss-120b')).toBe('Groq (openai/gpt-oss-120b)');
    expect(getAiProvider('something-old').id).toBe('openai_compatible');
  });
});

describe('Settings: your own AI', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('offers Claude with Anthropic’s endpoint, which cannot be edited, and its models', async () => {
    server();
    await renderSettings();
    const options = [...screen.getByLabelText('AI provider').querySelectorAll('option')].map((o) => o.value);
    expect(options).toEqual(['groq', 'openai', 'anthropic', 'azure_openai', 'ollama', 'openai_compatible']);

    fireEvent.change(screen.getByLabelText('AI provider'), { target: { value: 'anthropic' } });
    const baseUrl = screen.getByLabelText('API address');
    expect(baseUrl).toHaveValue('https://api.anthropic.com');
    expect(baseUrl).toHaveAttribute('readonly');
    expect(screen.getByLabelText('Model')).toHaveValue('claude-opus-5-5');
    for (const model of ['claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5']) {
      expect(screen.getByRole('button', { name: model })).toBeInTheDocument();
    }
    expect(screen.getByLabelText('API key')).toHaveAttribute('placeholder', 'sk-ant-...');
    expect(screen.getByText(/only called at Anthropic/)).toBeInTheDocument();
  });

  it('clears the saved key when the provider changes, so it is entered for the new one', async () => {
    server();
    await renderSettings();
    expect(screen.getByLabelText('API key')).toHaveValue('gsk_abc...wxyz');
    fireEvent.change(screen.getByLabelText('AI provider'), { target: { value: 'anthropic' } });
    expect(screen.getByLabelText('API key')).toHaveValue('');
  });

  it('does not test a connection with the masked saved key', async () => {
    const posts = server();
    const toast = await renderSettings();
    fireEvent.click(screen.getByRole('button', { name: /Test the key/i }));
    expect(toast).toHaveBeenCalledWith(expect.stringMatching(/Enter the API key again/), 'warning');
    expect(posts.filter((p) => p.url.endsWith('/verify'))).toEqual([]);
  });

  it('tests Claude with the provider named, and saves it', async () => {
    const posts = server();
    const toast = await renderSettings();
    fireEvent.change(screen.getByLabelText('AI provider'), { target: { value: 'anthropic' } });
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-ant-new-key' } });

    fireEvent.click(screen.getByRole('button', { name: /Test the key/i }));
    expect(await screen.findByText('The key works. ok (812 ms)')).toBeInTheDocument();
    await waitFor(() => expect(posts.some((p) => p.url.endsWith('/verify'))).toBe(true));
    expect(posts.find((p) => p.url.endsWith('/verify')).body).toEqual({
      api_key: 'sk-ant-new-key',
      base_url: 'https://api.anthropic.com',
      model_name: 'claude-opus-5-5',
      provider: 'anthropic',
    });

    fireEvent.click(screen.getByRole('button', { name: /Save AI Settings/i }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('AI settings saved.', 'success'));
    const saved = posts.find((p) => p.url === '/api/v1/settings/ai-config').body;
    expect(saved).toMatchObject({ provider: 'anthropic', base_url: 'https://api.anthropic.com', api_key: 'sk-ant-new-key' });
    // The key field shows the masked key the server returned, not the key itself.
    await waitFor(() => expect(screen.getByLabelText('API key')).toHaveValue('sk-ant-...9999'));
  });

  it('shows no form when the saved settings cannot be loaded, so defaults are not saved over them', async () => {
    let up = false;
    apiFetch.mockImplementation((url) => (url === '/api/v1/settings/ai-config' && !up ? json({ detail: 'busy' }, 503) : json(SAVED_GROQ)));
    render(<SettingsPage user={{ email: 'admin@acme.test', role: 'admin' }} triggerToast={vi.fn()} />);
    const problem = await screen.findByText('Couldn\'t load the AI settings: busy');
    expect(screen.queryByRole('button', { name: 'Save AI settings' })).toBeNull();
    up = true;
    fireEvent.click(within(problem.parentElement).getByRole('button', { name: 'Try again' }));
    expect(await screen.findByLabelText('Model')).toHaveValue('openai/gpt-oss-120b');
  });

  it('takes a model by its name, and offers the ones the provider lists', async () => {
    server({ aiConfig: { ...SAVED_GROQ, masked_api_key: '' } });
    await renderSettings();
    expect(screen.getByRole('button', { name: 'Look up' })).toBeDisabled(); // no key yet
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'gsk_new' } });
    apiFetch.mockImplementation(() => json({ models: ['a/one', 'b/two'] }));
    fireEvent.click(screen.getByRole('button', { name: 'Look up' }));
    await waitFor(() => expect([...document.querySelectorAll('datalist option')].map((o) => o.value)).toEqual(['a/one', 'b/two']));
    // Looking them up doesn't change the one in use.
    expect(screen.getByLabelText('Model')).toHaveValue('openai/gpt-oss-120b');
    fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'my/own-model' } });
    expect(screen.getByLabelText('Model')).toHaveValue('my/own-model');
  });

  it('is not offered to, or asked for, somebody who is no admin', async () => {
    server();
    render(<SettingsPage user={{ email: 'op@acme.test', role: 'operator' }} triggerToast={vi.fn()} />);
    expect(screen.getByText(/Only an organization admin can see and change these settings/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Delete now/ })).toBeNull();
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith('/api/v1/auth/mfa/status'));
    expect(apiFetch.mock.calls.filter(([url]) => String(url).startsWith('/api/v1/settings/'))).toEqual([]);
  });

  it('says why the server refused the settings', async () => {
    server({ save: () => json({ detail: 'Azure OpenAI needs the v1 endpoint of your resource' }, 400) });
    const toast = await renderSettings();
    fireEvent.change(screen.getByLabelText('AI provider'), { target: { value: 'azure_openai' } });
    expect(screen.getByLabelText('API address')).toHaveAttribute('placeholder', 'https://<resource>.openai.azure.com/openai/v1');
    fireEvent.click(screen.getByRole('button', { name: /Save AI Settings/i }));
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith('AI settings not saved: Azure OpenAI needs the v1 endpoint of your resource', 'error'),
    );
  });
});

describe('Copilot chat', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.HTMLElement.prototype.scrollIntoView = vi.fn();
  });

  it('names the provider and model that answer', async () => {
    server({ aiConfig: { ...SAVED_GROQ, provider: 'anthropic', model_name: 'claude-sonnet-5-5', masked_api_key: 'sk-ant-...1234' } });
    render(<AiChatWindow clusters={[]} triggerToast={vi.fn()} view="open" onViewChange={vi.fn()} />);
    expect(await screen.findByText('Claude (claude-sonnet-5-5)')).toBeInTheDocument();
  });
});
