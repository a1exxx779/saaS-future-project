// UI item 7, part 2: the Approvals page: the fixes that wait, the recent ones, and each cluster's rules.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import ApprovalsPage from '../pages/ApprovalsPage';

const answer = (body, status = 200) => ({ ok: status < 400, status, json: () => Promise.resolve(body) });
const ago = (min) => new Date(Date.now() - min * 60_000).toISOString();
const fix = (over = {}) => ({
  action_id: 'act-1', cluster_id: 'c1', cluster_name: 'prod-eu', namespace: 'shop', pod_name: 'web-0', action_type: 'scale_memory',
  status: 'PENDING_APPROVAL', reason: 'OOMKilled 4 times', proposed_command: 'kubectl set resources deployment/web', queued_at: ago(12), ...over,
});
const RULES = { mode: 'approve', allowed_actions: ['restart', 'rollback'], allowed_namespaces: ['shop', 'pay'], max_actions_per_hour: 6, configured: true, updated_at: ago(60) };
const CLUSTERS = [{ cluster_id: 'c1', name: 'prod-eu' }, { cluster_id: 'c2', name: 'staging' }];

let fixes;
let rules;
let saved;
const toast = vi.fn();
const puts = () => apiFetch.mock.calls.filter(([, init]) => init?.method === 'PUT');
const show = (role = 'admin', clusters = CLUSTERS) =>
  render(<MemoryRouter><ApprovalsPage clusters={clusters} user={{ role }} triggerToast={toast} /></MemoryRouter>);
const waiting = () => within(screen.getByRole('region', { name: /^Waiting for approval/ }));
const form = () => within(screen.getByRole('region', { name: 'What ZELQORA may do' }));

beforeEach(() => {
  fixes = [];
  rules = RULES;
  saved = (init) => answer({ ...JSON.parse(init.body), configured: true, updated_at: ago(0) });
  toast.mockReset();
  apiFetch.mockReset();
  apiFetch.mockImplementation(async (url, init) => {
    if (url.endsWith('/remediations/approvals')) return answer({ approvals: fixes });
    if (url.endsWith('/policy')) return init?.method === 'PUT' ? saved(init) : answer(rules);
    return answer({});
  });
});
afterEach(() => vi.useRealTimers());

describe('the fixes that wait', () => {
  it('say what, where, for how long and why, and lead to their incident', async () => {
    fixes = [fix({ incident_id: 'inc 1' })];
    show();
    const item = within(await screen.findByRole('article', { name: 'Raise the memory limit shop/web-0 on prod-eu' }));
    expect(item.getByText('Waiting for 12 min')).toBeInTheDocument();
    expect(item.getByText('OOMKilled 4 times')).toBeInTheDocument();
    expect(item.getByRole('link', { name: /See the incident/ })).toHaveAttribute('href', '/incidents?incident=inc%201');
    expect(item.getByRole('button', { name: 'Approve' })).toHaveAccessibleDescription('Raise the memory limit shop/web-0 on prod-eu');
    expect(waiting().getByRole('heading', { level: 2 })).toHaveTextContent('Waiting for approval1');
  });

  it('can only be read by a viewer', async () => {
    fixes = [fix()];
    show('viewer');
    expect(await screen.findByText('An operator or an admin can approve or reject it.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    expect(screen.queryByRole('link', { name: /See the incident/ })).toBeNull();
  });

  it('are counted as "50+" when the server’s list is full of them', async () => {
    fixes = Array.from({ length: 50 }, (_, i) => fix({ action_id: `act-${i}` }));
    show();
    await waitFor(() => expect(waiting().getByRole('heading', { level: 2 })).toHaveTextContent('50+'));
  });

  it('are looked for again every 30 seconds', async () => {
    vi.useFakeTimers();
    show();
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByText(/Nothing waits for approval/)).toBeInTheDocument();
    fixes = [fix()];
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
  });
});

describe('the recent fixes', () => {
  it('say what became of them and who decided', async () => {
    fixes = [
      fix({ action_id: 'a', status: 'COMPLETED', approved_by: 'ana@example.com', verification_details: 'All pods are ready.' }),
      fix({ action_id: 'b', status: 'FAILED', rolled_back: true }),
      fix({ action_id: 'c', status: 'EXPIRED' }),
      fix({ action_id: 'd', status: 'DISPATCHED' }),
      fix({ action_id: 'e', status: 'REJECTED', approved_by: 'ana@example.com' }),
    ];
    show();
    const rows = within(await screen.findByRole('region', { name: 'Recent fixes' })).getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent(/Fixed and verified.*All pods are ready.*ana@example.com/);
    expect(rows[1]).toHaveTextContent(/Fix failed.*undone automatically.*No approval needed/);
    expect(rows[2]).toHaveTextContent(/Expired, not run.*Nobody/);
    expect(within(rows[3]).getByText('Agent is running the fix')).toHaveClass('badge-decision');
    expect(within(rows[4]).getByText('Rejected')).toHaveClass('badge-offline'); // a decision, not a failure
  });

  it('are shown ten at first', async () => {
    fixes = Array.from({ length: 13 }, (_, i) => fix({ action_id: `act-${i}`, status: 'COMPLETED' }));
    show();
    const region = within(await screen.findByRole('region', { name: 'Recent fixes' }));
    expect(region.getAllByRole('row')).toHaveLength(11);
    fireEvent.click(region.getByRole('button', { name: 'Show 3 more' }));
    expect(region.getAllByRole('row')).toHaveLength(14);
  });
});

describe('a cluster’s rules', () => {
  it('are shown once loaded, and saved as typed', async () => {
    show();
    expect(form().getByText('Loading the rules…')).toBeInTheDocument();
    expect(await form().findByRole('radio', { name: 'Ask first' })).toBeChecked();
    expect(form().getByRole('checkbox', { name: 'Restart' })).toBeChecked();
    expect(form().getByRole('checkbox', { name: 'Delete the pod' })).not.toBeChecked();
    fireEvent.click(form().getByRole('radio', { name: 'Run without asking' }));
    fireEvent.click(form().getByRole('checkbox', { name: 'Delete the pod' }));
    fireEvent.click(form().getByRole('checkbox', { name: 'Restart' }));
    fireEvent.change(form().getByLabelText('Namespaces'), { target: { value: ' shop , , api ' } });
    fireEvent.change(form().getByLabelText('Most fixes in an hour'), { target: { value: '9' } });
    fireEvent.click(form().getByRole('button', { name: 'Save the rules' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('The rules were saved.', 'success'));
    expect(puts()[0][0]).toBe('/api/v1/clusters/c1/policy');
    expect(JSON.parse(puts()[0][1].body)).toEqual({ mode: 'auto', allowed_actions: ['rollback', 'delete'], allowed_namespaces: ['shop', 'api'], max_actions_per_hour: 9 });
    expect(form().getByLabelText('Namespaces')).toHaveValue('shop, api');
  });

  it('are never widened because a field is empty', async () => {
    show();
    const save = form().getByRole('button', { name: 'Save the rules' });
    const namespaces = await form().findByLabelText('Namespaces');
    fireEvent.change(namespaces, { target: { value: ' , ' } });
    fireEvent.click(save);
    expect(form().getByRole('alert')).toHaveTextContent('Name at least one namespace');
    fireEvent.change(namespaces, { target: { value: 'shop' } });
    expect(form().queryByRole('alert')).toBeNull();
    for (const bad of ['', '0', '101', '2.5']) {
      fireEvent.change(form().getByLabelText('Most fixes in an hour'), { target: { value: bad } });
      fireEvent.click(save);
      expect(form().getByRole('alert')).toHaveTextContent('between 1 and 100');
    }
    fireEvent.click(form().getByRole('checkbox', { name: 'Restart' }));
    fireEvent.click(form().getByRole('checkbox', { name: 'Roll back to the previous version' }));
    fireEvent.click(save);
    expect(form().getByRole('alert')).toHaveTextContent('Choose at least one kind of fix');
    expect(puts()).toHaveLength(0);
  });

  it('that were never saved are called a suggestion, and * means every fix', async () => {
    rules = { ...RULES, configured: false, updated_at: null, allowed_actions: ['*'], allowed_namespaces: ['*'] };
    show();
    expect(await form().findByText(/No rules were saved for this cluster yet/)).toBeInTheDocument();
    for (const box of form().getAllByRole('checkbox')) expect(box).toBeChecked();
  });

  it('are only read by those who are not admins', async () => {
    show('operator');
    expect(await form().findByRole('radio', { name: 'Ask first' })).toBeDisabled();
    expect(form().getByText('Only an admin can change these rules.')).toBeInTheDocument();
    expect(form().queryByRole('button', { name: 'Save the rules' })).toBeNull();
  });

  it('that were refused or didn’t arrive say so, and stay as typed', async () => {
    show();
    fireEvent.click(await form().findByRole('radio', { name: 'No fixes' }));
    saved = () => answer({ detail: 'Policy mode is wrong.' }, 400);
    fireEvent.click(form().getByRole('button', { name: 'Save the rules' }));
    expect(await form().findByRole('alert')).toHaveTextContent('The rules were not saved: Policy mode is wrong.');
    expect(form().getByRole('radio', { name: 'No fixes' })).toBeChecked();
    saved = () => { throw new TypeError('network'); };
    fireEvent.click(form().getByRole('button', { name: 'Save the rules' }));
    await waitFor(() => expect(form().getByRole('alert')).toHaveTextContent("the server can't be reached"));
  });

  it('need a cluster', async () => {
    show('admin', []);
    expect(form().getByText('Connect a cluster to set its rules.')).toBeInTheDocument();
    await screen.findByText(/Nothing waits for approval/);
  });
});
