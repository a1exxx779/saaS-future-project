// QA round 4: the Approvals and Runbooks pages when the API fails, is slow, or is clicked twice
// (QA-020, QA-022, QA-023, QA-024).
import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ApprovalsPage from '../pages/ApprovalsPage';
import RulesPage from '../pages/RulesPage';
import RunbooksPage from '../pages/RunbooksPage';

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, apiFetch: vi.fn() };
});

vi.mock('../utils/audioFx', () => ({
  soundFx: { playSuccess: vi.fn(), playOrbitPing: vi.fn() },
}));

import { apiFetch } from '../api/client';

const reply = (status, body) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });
const later = () => {
  let resolve;
  const promise = new Promise((r) => { resolve = r; });
  return { promise, resolve };
};
const callsTo = (method, url) => apiFetch.mock.calls.filter(([u, init]) => u === url && (init?.method || 'GET') === method);

const PENDING = {
  action_id: 'act-1',
  cluster_id: 'c1',
  namespace: 'shop',
  pod_name: 'web-7d9f8b6c5d-abcde',
  action_type: 'restart',
  status: 'PENDING_APPROVAL',
};
const CLUSTERS = [{ cluster_id: 'c1', name: 'prod-eu' }, { cluster_id: 'c2', name: 'staging' }];
const policyOf = (mode) => ({ mode, allowed_actions: ['restart'], allowed_namespaces: ['*'], max_actions_per_hour: 6 });

describe('Approvals page under failure', () => {
  beforeEach(() => {
    apiFetch.mockReset();
  });

  it('says the list could not be loaded instead of showing an empty queue (QA-022)', async () => {
    apiFetch.mockImplementation((url) =>
      url === '/api/v1/remediations/approvals' ? reply(500, { detail: 'Internal Server Error' }) : reply(200, {}));
    render(<ApprovalsPage clusters={[]} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });

    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't load the approvals: Internal Server Error.");
    expect(screen.queryByText(/Nothing waits for approval/)).not.toBeInTheDocument();
  });

  it('keeps the list it showed when a reload fails, and loads it again on Try again (QA-022)', async () => {
    let fail = false;
    apiFetch.mockImplementation((url) => {
      if (url !== '/api/v1/remediations/approvals') return reply(200, {});
      return fail ? Promise.reject(new TypeError('Failed to fetch')) : reply(200, { approvals: [PENDING] });
    });
    render(<ApprovalsPage clusters={[]} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    expect(await screen.findByRole('button', { name: /approve/i })).toBeInTheDocument();

    fail = true;
    fireEvent.click(screen.getByRole('button', { name: /refresh/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent("the server can't be reached");
    expect(screen.getByRole('button', { name: /approve/i })).toBeInTheDocument();

    fail = false;
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  });

  it('sends one decision when Approve is clicked twice, and blocks Reject meanwhile (QA-023)', async () => {
    const decision = later();
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/remediations/approvals') return reply(200, { approvals: [PENDING] });
      if (url === '/api/v1/remediations/act-1/approve') return decision.promise;
      return reply(200, {});
    });
    render(<ApprovalsPage clusters={[]} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    const approve = await screen.findByRole('button', { name: /approve/i });

    fireEvent.click(approve);
    fireEvent.click(approve);
    fireEvent.click(screen.getByRole('button', { name: /reject/i }));

    expect(callsTo('POST', '/api/v1/remediations/act-1/approve')).toHaveLength(1);
    expect(callsTo('POST', '/api/v1/remediations/act-1/reject')).toHaveLength(0);
    expect(approve).toBeDisabled();
    expect(screen.getByRole('button', { name: /reject/i })).toBeDisabled();

    await act(async () => {
      decision.resolve({ ok: false, status: 409, json: () => Promise.resolve({ detail: 'Already decided.' }) });
    });
    await waitFor(() => expect(screen.getByRole('button', { name: /approve/i })).not.toBeDisabled());
  });

  it("can't save a cluster's policy that failed to load (QA-024)", async () => {
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/clusters/c1/policy') return reply(503, { detail: 'Database unavailable' });
      if (url === '/api/v1/remediations/approvals') return reply(200, { approvals: [] });
      return reply(200, {});
    });
    render(<RulesPage clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });

    expect(await screen.findByText(/Couldn't load this cluster's rules: Database unavailable/)).toBeInTheDocument();
    expect(screen.queryByRole('radio')).toBeNull(); // the defaults would read as this cluster's rules
    const save = screen.getByRole('button', { name: 'Save the rules' });
    expect(save).toBeDisabled();
    fireEvent.submit(save.closest('form'));
    expect(callsTo('PUT', '/api/v1/clusters/c1/policy')).toHaveLength(0);
  });

  it("ignores a slow answer for the cluster chosen before, so Save can't write it to another cluster (QA-024)", async () => {
    const c1Policy = later();
    apiFetch.mockImplementation((url, init) => {
      if (url === '/api/v1/clusters/c1/policy' && !init?.method) return c1Policy.promise;
      if (url === '/api/v1/clusters/c2/policy' && !init?.method) return reply(200, policyOf('off'));
      if (url === '/api/v1/clusters/c2/policy') return reply(200, JSON.parse(init.body));
      if (url === '/api/v1/remediations/approvals') return reply(200, { approvals: [] });
      return reply(200, {});
    });
    render(<RulesPage clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    const save = await screen.findByRole('button', { name: 'Save the rules' });
    expect(save).toBeDisabled(); // c1's policy hasn't come back yet

    fireEvent.change(screen.getByLabelText('Cluster'), { target: { value: 'c2' } });
    expect(await screen.findByRole('radio', { name: 'No fixes' })).toBeChecked();
    await act(async () => {
      c1Policy.resolve({ ok: true, status: 200, json: () => Promise.resolve(policyOf('auto')) });
    });
    expect(screen.getByRole('radio', { name: 'No fixes' })).toBeChecked();

    await waitFor(() => expect(save).not.toBeDisabled());
    fireEvent.click(save);
    await waitFor(() => expect(callsTo('PUT', '/api/v1/clusters/c2/policy')).toHaveLength(1));
    expect(JSON.parse(callsTo('PUT', '/api/v1/clusters/c2/policy')[0][1].body).mode).toBe('off');
  });
});

const RUNBOOK = {
  id: 'rb-1',
  name: 'Restart and check',
  description: '',
  version: 2,
  steps: [{ type: 'restart' }, { type: 'check_healthy' }],
  step_texts: ["Restart the workload's pods", 'Check that every pod is ready and none fails; stop if not'],
  policy_actions: ['restart'],
  triggers: [],
};
const RUNBOOK_LIST = {
  runbooks: [RUNBOOK],
  min_agent_version: '1.11.0',
  step_types: ['restart', 'check_healthy', 'wait'].map((type) => ({ type, params: [] })),
  trigger_kinds: [],
  limits: { max_steps: 10, replicas: [1, 50], wait_seconds: [5, 600], max_total_wait_seconds: 1800 },
};

describe('Runbook editor and an edit saved by someone else meanwhile (QA-020)', () => {
  beforeEach(() => {
    apiFetch.mockReset();
  });

  it('sends the version it opened, and shows the conflict instead of overwriting', async () => {
    const conflict = "Runbook 'Restart and check' was changed by someone else since you opened it (it is now version 3): reload it and edit again.";
    apiFetch.mockImplementation((url, init) => {
      if (url === '/api/v1/runbooks' && !init?.method) return reply(200, RUNBOOK_LIST);
      if (url === '/api/v1/runbooks/rb-1' && init?.method === 'PUT') return reply(409, { detail: conflict });
      return reply(200, {});
    });
    render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });

    fireEvent.click(await screen.findByRole('button', { name: /edit/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Save as a new version' }));

    await waitFor(() => expect(callsTo('PUT', '/api/v1/runbooks/rb-1')).toHaveLength(1));
    expect(JSON.parse(callsTo('PUT', '/api/v1/runbooks/rb-1')[0][1].body).version).toBe(2);
    expect(await screen.findByText(conflict)).toBeInTheDocument();
  });

  it('sends no version when creating a runbook', async () => {
    apiFetch.mockImplementation((url, init) => {
      if (url === '/api/v1/runbooks' && !init?.method) return reply(200, RUNBOOK_LIST);
      if (url === '/api/v1/runbooks' && init?.method === 'POST') return reply(200, { ...RUNBOOK, id: 'rb-2', version: 1 });
      return reply(200, {});
    });
    render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });

    fireEvent.click(await screen.findByRole('button', { name: /new runbook/i }));
    fireEvent.change(screen.getByLabelText(/^name/i), { target: { value: 'Another one' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create runbook' }));

    await waitFor(() => expect(callsTo('POST', '/api/v1/runbooks')).toHaveLength(1));
    expect(JSON.parse(callsTo('POST', '/api/v1/runbooks')[0][1].body)).not.toHaveProperty('version');
  });
});
