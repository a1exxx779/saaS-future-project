import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import RunbooksPage from '../pages/RunbooksPage';
import { buildSteps } from '../utils/runbooks';
import FixPlanNote, { proposalText } from '../components/FixPlanNote';
import { NAV_ITEMS } from '../navigation';
import { VALID_TABS } from '../hooks/useUrlRouter';

vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, apiFetch: vi.fn() };
});

import { apiFetch } from '../api/client';

const mockedApiFetch = vi.mocked(apiFetch);

const json = (body, status = 200) => Promise.resolve({ ok: status >= 200 && status < 300, status, json: () => Promise.resolve(body) });

const RESTART_CHECK = {
  id: 'rb-1',
  name: 'Restart and check',
  description: 'For memory leaks',
  version: 2,
  steps: [{ type: 'restart' }, { type: 'wait', seconds: 30 }, { type: 'check_healthy' }],
  step_texts: ["Restart the workload's pods", 'Wait 30 s', 'Check that every pod is ready and none fails; stop if not'],
  policy_actions: ['restart'],
  triggers: ['oom_killed'],
};

const LIST = {
  runbooks: [RESTART_CHECK],
  min_agent_version: '1.11.0',
  step_types: ['restart', 'rollback', 'scale_memory', 'scale_replicas', 'delete_pod', 'wait', 'check_healthy']
    .map((type) => ({ type, params: [] })),
  trigger_kinds: [
    { kind: 'oom_killed', label: 'Out of memory (OOMKilled)' },
    { kind: 'crash_loop', label: 'Crash loop' },
  ],
  limits: { max_steps: 10, replicas: [1, 50], wait_seconds: [5, 600], max_total_wait_seconds: 1800 },
};

const CLUSTERS = [{ cluster_id: 'c1', name: 'prod-eu' }, { cluster_id: 'c2', name: 'staging' }];

function mockApi(handlers = {}, list = LIST) {
  mockedApiFetch.mockImplementation((input, init = {}) => {
    const key = `${(init.method || 'GET').toUpperCase()} ${String(input)}`;
    if (handlers[key]) return handlers[key](init);
    if (key === 'GET /api/v1/runbooks') return json(list);
    return json({});
  });
}

const calls = (method, url) => mockedApiFetch.mock.calls.filter(([u, init]) => String(u) === url && ((init?.method || 'GET').toUpperCase() === method));
const sent = (method, url) => JSON.parse(calls(method, url)[0][1].body);

describe('Runbooks page (v4 item 20, part B)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('is a page of the app', () => {
    expect(NAV_ITEMS.some((item) => item.id === 'runbooks' && item.title === 'Runbooks')).toBe(true);
    expect(VALID_TABS.has('runbooks')).toBe(true);
  });

  it('lists runbooks with their steps and the errors they are proposed for', async () => {
    mockApi();
    render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'viewer' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    const row = (await screen.findByText('Restart and check')).closest('tr');
    expect(within(row).getByText('Restart and check')).toBeInTheDocument();
    expect(within(row).getByText('Version 2')).toBeInTheDocument();
    expect(within(row).getByText('Wait 30 s')).toBeInTheDocument();
    expect(within(row).getByText('Out of memory (OOMKilled)')).toBeInTheDocument();
    expect(screen.getByText(/Needs agent 1\.11\.0 or later/)).toBeInTheDocument();
  });

  it('shows a viewer the runbooks without run, edit or delete', async () => {
    mockApi();
    render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'viewer' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    const row = (await screen.findByText('Restart and check')).closest('tr');
    expect(within(row).queryByRole('button')).toBeNull();
    expect(screen.queryByRole('button', { name: /New runbook/ })).toBeNull();
    expect(screen.getByText(/Only an organization admin/)).toBeInTheDocument();
  });

  describe('ready-made ones (v5 item 14)', () => {
    const MEMORY = {
      name: 'More memory, then check again', description: 'For an app that runs out of memory.', triggers: ['oom_killed'],
      steps: [{ type: 'scale_memory' }, { type: 'wait', seconds: 180 }, { type: 'check_healthy' }], step_texts: ['Raise the limit', 'Wait 180 s', 'Check'],
    };
    const SCALE = { name: 'Scale to 3 copies', description: 'For more visitors.', triggers: [], steps: [{ type: 'scale_replicas', replicas: 3 }], step_texts: ['Scale'] };
    const admin = (list) => {
      mockApi({ 'POST /api/v1/runbooks': () => json({ ...RESTART_CHECK, id: 'rb-2' }) }, { ...LIST, ready_made: [MEMORY, SCALE], ...list });
      render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    };

    it('fills in the editor with the one chosen, and saves only what the admin sends', async () => {
      admin({ runbooks: [] });
      expect(await screen.findByText(/Start from a ready-made one below/)).toBeInTheDocument();
      expect(within(screen.getByRole('heading', { name: MEMORY.name }).closest('li')).getByText('Wait 180 s')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: `Use this one: ${MEMORY.name}` }));
      const form = screen.getByRole('form', { name: 'New runbook' });
      expect(screen.queryByText(/ready-made one below/)).toBeNull();
      expect(screen.queryByRole('heading', { name: 'Ready-made runbooks' })).toBeNull(); // choosing another would replace what is typed
      expect(calls('POST', '/api/v1/runbooks')).toHaveLength(0);
      expect(within(form).getByLabelText('Name')).toHaveValue(MEMORY.name);
      expect(within(form).getByLabelText('Name')).toHaveFocus();
      expect(within(form).getByRole('checkbox', { name: 'Out of memory (OOMKilled)' })).toBeChecked();
      fireEvent.change(within(form).getByLabelText('Step 2: seconds'), { target: { value: '120' } });
      fireEvent.click(within(form).getByRole('button', { name: 'Create runbook' }));
      await waitFor(() => expect(calls('POST', '/api/v1/runbooks')).toHaveLength(1));
      expect(sent('POST', '/api/v1/runbooks')).toEqual({
        name: MEMORY.name, description: MEMORY.description, triggers: ['oom_killed'],
        steps: [{ type: 'scale_memory' }, { type: 'wait', seconds: 120 }, { type: 'check_healthy' }],
      });
    });

    it('leaves an error with the runbook that has it', async () => {
      admin({}); // RESTART_CHECK is linked to oom_killed
      fireEvent.click(await screen.findByRole('button', { name: 'Show all 2' }));
      fireEvent.click(screen.getByRole('button', { name: `Use this one: ${MEMORY.name}` }));
      expect(screen.getByRole('checkbox', { name: 'Out of memory (OOMKilled) (now: Restart and check)' })).not.toBeChecked();
    });

    it('starts empty again with New runbook, after one was chosen', async () => {
      admin({ runbooks: [] });
      fireEvent.click(await screen.findByRole('button', { name: `Use this one: ${SCALE.name}` }));
      expect(screen.getByLabelText('Step 1: copies')).toHaveValue(3);
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
      fireEvent.click(screen.getByRole('button', { name: /New runbook/ }));
      expect(screen.getByLabelText('Name')).toHaveValue('');
      expect(screen.queryByLabelText('Step 1: copies')).toBeNull();
    });

    it('says which one the organization already has', async () => {
      admin({ runbooks: [{ ...RESTART_CHECK, name: SCALE.name, triggers: [] }] });
      const all = await screen.findByRole('button', { name: 'Show all 2' });
      expect(all).toHaveAttribute('aria-expanded', 'false'); // there is one of their own: these step back
      expect(screen.queryByRole('heading', { name: SCALE.name })).toBeNull();
      fireEvent.click(all);
      expect(screen.getByRole('button', { name: 'Hide them' })).toHaveAttribute('aria-expanded', 'true');
      const card = screen.getByRole('heading', { name: SCALE.name }).closest('li');
      expect(within(card).getByText('Already one of your runbooks.')).toBeInTheDocument();
      expect(within(card).queryByRole('button')).toBeNull();
      expect(screen.getByRole('button', { name: `Use this one: ${MEMORY.name}` })).toBeInTheDocument();
    });

    it.each(['viewer', 'operator'])('are not offered to a %s, who can create none', async (role) => {
      mockApi({}, { ...LIST, runbooks: [], ready_made: [MEMORY] });
      render(<RunbooksPage clusters={CLUSTERS} user={{ role }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
      expect(await screen.findByText('No runbooks yet.')).toBeInTheDocument();
      expect(screen.queryByText('Ready-made runbooks')).toBeNull();
    });

    it('are left out with an older server, which has none', async () => {
      mockApi({}, { ...LIST, runbooks: [] });
      render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
      expect(await screen.findByText('No runbooks yet. Create one to define your own fix.')).toBeInTheDocument();
      expect(screen.queryByText('Ready-made runbooks')).toBeNull();
    });
  });

  it('lets an operator run a runbook but not edit it', async () => {
    const toast = vi.fn();
    mockApi({ 'POST /api/v1/runbooks/rb-1/run': () => json({ status: 'PENDING_APPROVAL', action_id: 'a1' }) });
    render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'operator' }} triggerToast={toast} />, { wrapper: MemoryRouter });
    const row = (await screen.findByText('Restart and check')).closest('tr');
    expect(within(row).queryByRole('button', { name: /Edit/ })).toBeNull();
    fireEvent.click(within(row).getByRole('button', { name: /Run/ }));
    const form = screen.getByRole('form', { name: 'Run Restart and check' });
    fireEvent.change(within(form).getByLabelText('Cluster'), { target: { value: 'c2' } });
    fireEvent.change(within(form).getByLabelText('Namespace'), { target: { value: ' shop ' } });
    fireEvent.change(within(form).getByLabelText('Pod'), { target: { value: 'web-1' } });
    fireEvent.click(within(form).getByRole('button', { name: /^Run$/ }));
    await waitFor(() => expect(calls('POST', '/api/v1/runbooks/rb-1/run')).toHaveLength(1));
    expect(sent('POST', '/api/v1/runbooks/rb-1/run')).toEqual({ cluster_id: 'c2', namespace: 'shop', pod_name: 'web-1' });
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringContaining('waiting for approval'), 'success'));
    expect(screen.queryByRole('form', { name: 'Run Restart and check' })).toBeNull();
  });

  it('runs on the cluster shown when the clusters came after the form', async () => {
    mockApi({ 'POST /api/v1/runbooks/rb-1/run': () => json({ status: 'PENDING_APPROVAL' }) });
    const { rerender } = render(<RunbooksPage clusters={[]} user={{ role: 'operator' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    fireEvent.click(await screen.findByRole('button', { name: 'Run Restart and check' }));
    rerender(<RunbooksPage clusters={CLUSTERS} user={{ role: 'operator' }} triggerToast={vi.fn()} />);
    const form = screen.getByRole('form', { name: 'Run Restart and check' });
    fireEvent.change(within(form).getByLabelText('Pod'), { target: { value: 'web-1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(calls('POST', '/api/v1/runbooks/rb-1/run')).toHaveLength(1));
    expect(sent('POST', '/api/v1/runbooks/rb-1/run')).toMatchObject({ cluster_id: 'c1', pod_name: 'web-1' });
  });

  it('shows why a run was refused', async () => {
    const toast = vi.fn();
    mockApi({ 'POST /api/v1/runbooks/rb-1/run': () => json({ detail: "The cluster's policy doesn't allow: restart" }, 409) });
    render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'operator' }} triggerToast={toast} />, { wrapper: MemoryRouter });
    fireEvent.click(within((await screen.findByText('Restart and check')).closest('tr')).getByRole('button', { name: /Run/ }));
    const form = screen.getByRole('form', { name: 'Run Restart and check' });
    fireEvent.change(within(form).getByLabelText('Pod'), { target: { value: 'web-1' } });
    fireEvent.click(within(form).getByRole('button', { name: /^Run$/ }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith("The cluster's policy doesn't allow: restart", 'error'));
    // Without a pod nothing is sent.
    fireEvent.change(within(form).getByLabelText('Pod'), { target: { value: '  ' } });
    fireEvent.click(within(form).getByRole('button', { name: /^Run$/ }));
    expect(calls('POST', '/api/v1/runbooks/rb-1/run')).toHaveLength(1);
  });

  it('lets an admin build a runbook step by step and link it to error types', async () => {
    const toast = vi.fn();
    mockApi({ 'POST /api/v1/runbooks': () => json({ ...RESTART_CHECK, id: 'rb-2', version: 1 }) });
    render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={toast} />, { wrapper: MemoryRouter });
    await screen.findByText('Restart and check');
    fireEvent.click(screen.getByRole('button', { name: /New runbook/ }));
    const form = screen.getByRole('form', { name: 'New runbook' });
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: ' Scale out ' } });
    // Step 1 starts as a restart: make it a scale to 4 copies, then add a wait and move it first.
    fireEvent.change(within(form).getByLabelText('Step 1: type'), { target: { value: 'scale_replicas' } });
    fireEvent.change(within(form).getByLabelText('Step 1: copies'), { target: { value: '4' } });
    fireEvent.click(within(form).getByRole('button', { name: /Add a step/ }));
    fireEvent.change(within(form).getByLabelText('Step 2: type'), { target: { value: 'wait' } });
    fireEvent.change(within(form).getByLabelText('Step 2: seconds'), { target: { value: '60' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Move step 2 up' }));
    fireEvent.click(within(form).getByRole('button', { name: /Add a step/ }));
    fireEvent.click(within(form).getByRole('button', { name: 'Remove step 3' }));
    // crash_loop is free; oom_killed is already linked to another runbook, and the editor says which.
    expect(within(form).getByText('(now: Restart and check)')).toBeInTheDocument();
    fireEvent.click(within(form).getByLabelText(/Crash loop/));
    fireEvent.click(within(form).getByRole('button', { name: 'Create runbook' }));
    await waitFor(() => expect(calls('POST', '/api/v1/runbooks')).toHaveLength(1));
    expect(sent('POST', '/api/v1/runbooks')).toEqual({
      name: 'Scale out',
      description: null,
      steps: [{ type: 'wait', seconds: 60 }, { type: 'scale_replicas', replicas: 4 }],
      triggers: ['crash_loop'],
    });
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Runbook created.', 'success'));
    expect(calls('GET', '/api/v1/runbooks').length).toBeGreaterThanOrEqual(2);
  });

  it('says what is wrong before saving, and shows the server refusing', async () => {
    mockApi({ 'PUT /api/v1/runbooks/rb-1': () => json({ detail: "'Crash loop' is already linked to 'Other'." }, 409) });
    render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    fireEvent.click(within((await screen.findByText('Restart and check')).closest('tr')).getByRole('button', { name: /Edit/ }));
    const form = screen.getByRole('form', { name: 'Edit runbook' });
    expect(within(form).getByLabelText('Step 2: seconds')).toHaveValue(30);
    fireEvent.change(within(form).getByLabelText('Step 2: seconds'), { target: { value: '2' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save as a new version' }));
    expect(within(form).getByRole('alert')).toHaveTextContent('Step 2: the wait is a whole number of seconds from 5 to 600.');
    expect(calls('PUT', '/api/v1/runbooks/rb-1')).toHaveLength(0);
    fireEvent.change(within(form).getByLabelText('Step 2: seconds'), { target: { value: '30' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save as a new version' }));
    await waitFor(() => expect(within(form).getByRole('alert')).toHaveTextContent('already linked'));
    expect(sent('PUT', '/api/v1/runbooks/rb-1').triggers).toEqual(['oom_killed']);
  });

  it('asks before deleting a runbook', async () => {
    const toast = vi.fn();
    mockApi({ 'DELETE /api/v1/runbooks/rb-1': () => json({ status: 'DELETED', id: 'rb-1' }) });
    render(<RunbooksPage clusters={CLUSTERS} user={{ role: 'admin' }} triggerToast={toast} />, { wrapper: MemoryRouter });
    const row = (await screen.findByText('Restart and check')).closest('tr');
    fireEvent.click(within(row).getByRole('button', { name: 'Delete Restart and check' }));
    fireEvent.click(within(row).getByRole('button', { name: 'Cancel' }));
    expect(calls('DELETE', '/api/v1/runbooks/rb-1')).toHaveLength(0);
    fireEvent.click(within(row).getByRole('button', { name: 'Delete Restart and check' }));
    fireEvent.click(within(row).getByRole('button', { name: 'Confirm delete Restart and check' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Runbook "Restart and check" deleted.', 'success'));
  });

  it('says when there are no runbooks or they cannot be loaded', async () => {
    mockApi({}, { ...LIST, runbooks: [] });
    const { unmount } = render(<RunbooksPage clusters={[]} user={{ role: 'admin' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    expect(await screen.findByText(/No runbooks yet\. Create one/)).toBeInTheDocument();
    unmount();
    mockApi({ 'GET /api/v1/runbooks': () => json({ detail: 'Not authenticated' }, 401) });
    render(<RunbooksPage clusters={[]} user={{ role: 'admin' }} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    expect(await screen.findByRole('alert')).toHaveTextContent('Not authenticated');
  });
});

describe('buildSteps', () => {
  const limits = LIST.limits;
  const draft = (type, extra = {}) => ({ type, replicas: '', seconds: '', memory_limit: '', ...extra });

  it('sends each step in the form the server keeps', () => {
    expect(buildSteps([draft('scale_memory'), draft('scale_memory', { memory_limit: ' 768Mi ' }), draft('check_healthy')], limits))
      .toEqual({ steps: [{ type: 'scale_memory' }, { type: 'scale_memory', memory_limit: '768Mi' }, { type: 'check_healthy' }] });
  });

  it.each([
    [[], 'at least one step'],
    [Array.from({ length: 11 }, () => draft('restart')), 'at most 10 steps'],
    [[draft('scale_replicas', { replicas: '51' })], 'from 1 to 50'],
    [[draft('scale_replicas', { replicas: '2.5' })], 'from 1 to 50'],
    [[draft('scale_memory', { memory_limit: '1Gi' })], 'in Mi'],
    [[draft('restart'), ...Array.from({ length: 4 }, () => draft('wait', { seconds: '600' }))], 'at most 1800 s'],
    [[draft('wait', { seconds: '30' }), draft('check_healthy')], 'changes something'],
  ])('refuses %j', (drafts, message) => {
    expect(buildSteps(drafts, limits).error).toContain(message);
  });
});

describe('A runbook proposed for an issue (v4 item 20, part B)', () => {
  const plan = { kind: 'oom_killed', problem: 'Out of memory', action: 'scale_memory', automatic: true, fix: 'Raises the limit', command: '', needs_approval: false, may_not_help: false };
  const proposal = { id: 'rb-1', name: 'Restart and check', version: 2, status: 'PENDING_APPROVAL', action_id: 'a1', reason: null };

  it('is shown under the fix plan', () => {
    render(<FixPlanNote plan={plan} proposal={proposal} />);
    expect(screen.getByRole('note')).toHaveTextContent('Runbook: Your runbook "Restart and check" (version 2) is proposed instead and waits for approval');
  });

  it('says why it was not proposed', () => {
    expect(proposalText({ ...proposal, action_id: null, status: 'SKIPPED' })).toContain('when AI auto-heal is on');
    expect(proposalText({ ...proposal, action_id: null, status: 'BLOCKED_BY_POLICY', reason: "doesn't allow: scale_replicas" }))
      .toContain("the cluster's rules refused it: doesn't allow: scale_replicas");
    const rejected = proposalText({ ...proposal, action_id: null, status: 'BLOCKED_BY_POLICY', blocked_by: 'earlier_fixes', reason: "Somebody rejected this fix, so it isn't proposed again." });
    expect(rejected).toContain("linked to this error. Somebody rejected this fix, so it isn't proposed again.");
    expect(rejected).not.toContain('rules');
    expect(proposalText({ ...proposal, action_id: null, status: 'DEDUPLICATED', reason: 'A fix is already open' }))
      .toContain('linked to this error: A fix is already open');
    expect(proposalText(null)).toBeNull();
    render(<FixPlanNote plan={plan} />);
    expect(screen.queryByText(/Runbook:/)).toBeNull();
  });
});
