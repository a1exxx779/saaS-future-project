// UI item 7, part 2: the Approvals page: the fixes that wait and the recent ones. The rules have their own page (rulesPage.test.jsx).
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
const CLUSTERS = [{ cluster_id: 'c1', name: 'prod-eu' }, { cluster_id: 'c2', name: 'staging' }];

let fixes;
const toast = vi.fn();
const show = (role = 'admin', clusters = CLUSTERS) =>
  render(<MemoryRouter><ApprovalsPage clusters={clusters} user={{ role }} triggerToast={toast} /></MemoryRouter>);
const waiting = () => within(screen.getByRole('region', { name: /^Waiting for approval/ }));

beforeEach(() => {
  fixes = [];
  toast.mockReset();
  apiFetch.mockReset();
  apiFetch.mockImplementation(async (url) => {
    if (url.endsWith('/remediations/approvals')) return answer({ approvals: fixes });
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
    expect(item.getByRole('button', { name: 'Approve' })).toHaveAccessibleDescription('Raise the memory limit shop/web-0 on prod-eu Nothing has run yet. Approve runs it in prod-eu. Reject runs nothing.');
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

describe('before the decision', () => {
  const preview = { action: 'scale_memory', change: 'Raises the limit to 512Mi.', cluster_wide: true, impact: { level: 'interruption_possible', summary: 'Some requests may fail.' }, pods_replaced: 2 };
  const inHours = (h) => new Date(Date.now() + h * 3600_000 + 30_000).toISOString();

  it('what it changes and what users notice are in view, and the rest is one press away', async () => {
    fixes = [fix({ preview, dry_run: { state: 'FAILED', details: 'The agent may not patch it.' }, rollback_plan: { reversible: 'yes', on_failure: 'x', watch: 'y', undo: 'z', undo_commands: [], caveats: [] } })];
    show();
    const details = (await screen.findByText('Show the details: command, dry run, how to undo it')).closest('details');
    expect(details.open).toBe(false);
    for (const text of ['Raises the limit to 512Mi.', 'Affects the whole cluster.', 'Some requests may fail.', 'OOMKilled 4 times']) {
      expect(details).not.toContainElement(screen.getByText(text)); // each is there once
    }
    expect(screen.getAllByText('The agent may not patch it.').some((el) => !details.contains(el))).toBe(true);
    expect(within(details).getByText('kubectl set resources deployment/web')).toBeInTheDocument();
  });

  it.each([
    ['operator', 'Nothing has run yet. Approve runs it in prod-eu. Reject runs nothing. If nobody decides, it expires in 22 h and nothing runs.'],
    ['viewer', 'An operator or an admin can approve or reject it. If nobody decides, it expires in 22 h and nothing runs.'],
  ])('says to an %s what happens if nobody decides', async (role, text) => {
    fixes = [fix({ expires_at: inHours(22) })];
    show(role);
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it('says when it waited too long, and nothing about it with a server that doesn’t say', async () => {
    fixes = [fix({ expires_at: ago(3) }), fix({ action_id: 'old-server', cluster_name: 'staging' })];
    show();
    expect(await screen.findByText(/prod-eu\. Reject runs nothing\. It waited too long and can’t run any more\.$/)).toBeInTheDocument();
    expect(screen.getByText(/staging\. Reject runs nothing\.$/)).toBeInTheDocument();
  });

  it('says that approving on a demo cluster only simulates it', async () => {
    fixes = [fix()];
    show('admin', [{ ...CLUSTERS[0], is_mock: true }]);
    expect(await screen.findByText('Approve only simulates it, because this is a demo cluster. Reject runs nothing.')).toBeInTheDocument();
  });
});

it('leads to the rules, which it doesn’t show itself', async () => {
  show();
  await screen.findByText('Nothing waits for approval.');
  expect(screen.getByRole('link', { name: 'See the rules' })).toHaveAttribute('href', '/rules');
  expect(screen.queryByRole('radio')).toBeNull();
  expect(apiFetch.mock.calls.map(([url]) => url)).toEqual(['/api/v1/remediations/approvals']);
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
