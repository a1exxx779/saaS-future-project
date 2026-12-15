import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import SettingsPage from '../pages/SettingsPage';
import { ClusterIssuesTab } from '../components/cluster-detail/ClusterIssuesTab';

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, apiFetch: vi.fn() };
});

import { apiFetch } from '../api/client';

const json = (body) => Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
const SAVED = {
  enabled: true, provider: 'groq', base_url: 'https://api.groq.com/openai/v1', api_key_configured: true,
  masked_api_key: 'gsk_abc...wxyz', model_name: 'openai/gpt-oss-120b', auto_heal: true, ready: true,
};

// Issue #75, item 21 part A: the AI may look evidence up before it diagnoses, when an admin turns that on.
describe('Settings: look things up before diagnosing', () => {
  beforeEach(() => vi.clearAllMocks());

  const open = async (config) => {
    const saves = [];
    apiFetch.mockImplementation((url, init = {}) => {
      if (url !== '/api/v1/settings/ai-config') return json({});
      if (init.method === 'POST') saves.push(JSON.parse(init.body));
      return json(config);
    });
    render(<SettingsPage triggerToast={vi.fn()} retentionDays={7} setRetentionDays={vi.fn()} handlePurgeMetrics={vi.fn()} />);
    await waitFor(() => expect(screen.getByLabelText('AI provider')).toHaveValue('groq'));
    return saves;
  };

  it('is off unless the server says it is on, says what it costs, and is saved', async () => {
    const saves = await open(SAVED);
    const toggle = screen.getByRole('checkbox', { name: 'Look things up before diagnosing' });
    expect(toggle).not.toBeChecked();
    expect(toggle).toHaveAccessibleDescription(/only read.*up to 7 AI requests.*billed by\s+your AI provider/i);
    fireEvent.click(toggle);
    expect(toggle).toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: /save ai/i }));
    await waitFor(() => expect(saves).toHaveLength(1));
    expect(saves[0]).toMatchObject({ investigate: true, auto_heal: true });
  });

  it('shows a saved choice', async () => {
    await open({ ...SAVED, investigate: true });
    await waitFor(() => expect(screen.getByRole('checkbox', { name: 'Look things up before diagnosing' })).toBeChecked());
  });
});

describe('Issue card: what the AI checked', () => {
  const card = (extra) => {
    const issue = {
      pod_name: 'checkout-6d8f9b7c5-k2x9p', namespace: 'shop', status: 'CrashLoopBackOff', restart_count: 3,
      root_cause: 'orders-db is OOMKilled', ai_provider: 'Groq (m)', ...extra,
    };
    render(
      <ClusterIssuesTab
        cluster={{ cluster_id: 'c1', issues: [issue] }} workloadView="failing" setWorkloadView={vi.fn()} workloadSearch=""
        setWorkloadSearch={vi.fn()} copiedCmd={null} handleCopyCmd={vi.fn()} handleSelfHeal={vi.fn()}
      />
    );
  };

  it('lists the lookups, also when one of them contains markup', () => {
    card({ ai_checks: ['Other failing pods in the cluster: 2 found', 'Report of shop/<b>x</b>: OOMKilled'] });
    const summary = screen.getByText('What the AI checked (2)');
    const items = [...summary.closest('details').querySelectorAll('li')].map((li) => li.textContent);
    expect(items).toEqual(['Other failing pods in the cluster: 2 found', 'Report of shop/<b>x</b>: OOMKilled']);
  });

  it.each([[null], [undefined], [[]]])('is left out when nothing was looked up (%s)', (ai_checks) => {
    card({ ai_checks });
    expect(screen.getByText(/orders-db is OOMKilled/)).toBeInTheDocument();
    expect(screen.queryByText(/What the AI checked/)).toBeNull();
  });
});
