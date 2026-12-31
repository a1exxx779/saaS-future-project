// UX item 6: the filters fold away (on every screen since Simple item 3) without hiding what they do, and on a phone the open fix stays within reach.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import IncidentFixBar, { openFix } from '../components/IncidentFixBar';
import FleetTable from '../components/FleetTable';
import ClustersPage from '../pages/ClustersPage';
import IncidentsPage from '../pages/IncidentsPage';

const ago = (minutes) => new Date(Date.now() - minutes * 60_000).toISOString();
const USER = { id: 'u1', email: 'ana@example.com', role: 'admin', org_id: 'o1' };
const incident = (over = {}) => ({
  id: 'inc-1', cluster_id: 'c-1', cluster_name: 'prod-eu', issue_type: 'OOMKilled', namespace: 'shop', pod_name: 'cart-0', severity: 'CRITICAL',
  message: 'Out of memory', status: 'ACTIVE', assigned_to: 'unassigned', created_at: ago(30), resolved_at: null, ...over,
});
const PLAN = { action: 'scale_memory', automatic: true, problem: 'Too little memory.', fix: 'Raise the limit.', command: 'kubectl set resources', needs_approval: true };
const report = (plan, over = {}) => ({
  reported_at: ago(1), is_demo: false, out_of_date: false, issue: { pod_name: 'cart-0', namespace: 'shop', status: 'OOMKilled', restart_count: 3, fix_plan: plan }, ...over,
});
const fix = (status, over = {}) => ({ action_id: 'a1', cluster_id: 'c-1', action_type: 'scale_memory', status, pod_name: 'cart-0', namespace: 'shop', proposed_command: 'kubectl x', ...over });
const detail = (over = {}) => ({ ...incident(), timeline: [], changes_before: [], fixes: [], pod_report: null, postmortem_markdown: '', ...over });
const answer = (body, status = 200) => ({ ok: status < 400, status, json: () => Promise.resolve(body) });

let server;
beforeEach(() => {
  server = {
    list: () => answer([incident()]),
    summary: () => answer({ open: 1, resolved: 0, namespaces: ['shop'], clusters: [{ id: 'c-1', name: 'prod-eu' }], owners: ['bo@example.com'] }),
    detail: () => answer(detail()),
  };
  apiFetch.mockReset();
  apiFetch.mockImplementation(async (url) => {
    if (!url.startsWith('/api/v1/incidents')) return answer({});
    const path = url.replace('/api/v1/incidents', '');
    return path.startsWith('/summary') ? server.summary() : path.startsWith('/') ? server.detail() : server.list();
  });
});

const mount = (entry = '/incidents', over = {}) => render(
  <MemoryRouter initialEntries={[entry]}>
    <IncidentsPage user={USER} clusters={[]} searchQuery="" setSearchQuery={vi.fn()} setSelectedCluster={vi.fn()} {...over} />
  </MemoryRouter>,
);

describe('the filters', () => {
  const button = () => screen.getByRole('button', { name: /^Filters/ });

  it('fold behind a button that says whether they are open', async () => {
    mount();
    await screen.findByRole('link', { name: 'Ran out of memory' });
    const filters = document.getElementById(button().getAttribute('aria-controls'));
    expect(within(filters).getAllByRole('combobox')).toHaveLength(5);
    expect(button()).toHaveAttribute('aria-expanded', 'false');
    expect(filters).not.toHaveClass('is-unfolded');
    fireEvent.click(button());
    expect(button()).toHaveAttribute('aria-expanded', 'true');
    expect(filters).toHaveClass('is-unfolded');
    fireEvent.click(button());
    expect(filters).not.toHaveClass('is-unfolded');
  });

  it('are named while folded, so none of them works unseen', async () => {
    mount();
    await screen.findByRole('link', { name: 'Ran out of memory' });
    expect(button()).toHaveTextContent(/^ ?Filters$/);
    expect(document.querySelector('.zq-inc-chosen')).toBeNull();
    fireEvent.change(screen.getByLabelText('Cluster'), { target: { value: 'c-1' } });
    fireEvent.change(screen.getByLabelText('Owner'), { target: { value: 'unassigned' } });
    expect(button()).toHaveTextContent('Filters (2)');
    expect(screen.getByText('Cluster: prod-eu, Owner: Nobody yet.')).toBeInTheDocument();
    fireEvent.click(button()); // unfolded, they say it themselves
    expect(screen.queryByText('Cluster: prod-eu, Owner: Nobody yet.')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
    expect(button()).toHaveTextContent(/^ ?Filters$/);
    await waitFor(() => expect(screen.queryByText(/Owner: /)).toBeNull());
  });

  it('are named also when the list is empty or could not be loaded', async () => {
    server.list = () => answer([]);
    const view = mount();
    await screen.findByText(/No incidents/);
    fireEvent.change(screen.getByLabelText('Severity'), { target: { value: 'WARNING' } });
    expect(await screen.findByText('No incidents match these filters.')).toBeInTheDocument();
    expect(screen.getByText('Severity: Warning.')).toBeInTheDocument();
    view.unmount();

    server.list = () => answer({ detail: 'Busy' }, 503);
    mount();
    expect(await screen.findByRole('alert')).toHaveTextContent('Busy');
    fireEvent.change(screen.getByLabelText('Severity'), { target: { value: 'CRITICAL' } });
    expect(screen.getByText('Severity: Critical.')).toBeInTheDocument();
  });

  it('keep the refresh button’s name, which a phone shows as an icon', () => {
    mount();
    expect(screen.getByRole('button', { name: 'Refresh' })).toHaveClass('zq-inc-refresh');
  });
});

describe('the open fix', () => {
  const measuring = { ...PLAN, automatic: false, action: null, measuring: true };
  const byHand = { ...PLAN, automatic: false, action: null };

  it.each([
    ['waits for approval', { fixes: [fix('PENDING_APPROVAL')] }, { name: 'Raise the memory limit', state: 'Waiting for approval' }],
    ['waits in Git', { fixes: [fix('PULL_REQUEST')] }, { name: 'Raise the memory limit', state: 'Waiting in Git' }],
    ['is proposed', { pod_report: report(PLAN) }, { name: 'Raise the memory limit', state: 'Proposed fix' }],
    ['is proposed again after one that failed', { fixes: [fix('FAILED')], pod_report: report(PLAN) }, { name: 'Raise the memory limit', state: 'Proposed fix' }],
    ['is for somebody to do', { pod_report: report(byHand) }, { name: 'What to do', state: 'No safe automatic fix' }],
    ['comes from a report that is out of date', { pod_report: report(PLAN, { out_of_date: true }) }, { name: 'Raise the memory limit', state: 'Proposed fix, from the last report' }],
    ['is still being measured', { pod_report: report(measuring) }, null],
    ['is running', { fixes: [fix('DISPATCHED')], pod_report: report(PLAN) }, null],
    ['is done', { status: 'RESOLVED', fixes: [fix('COMPLETED')], pod_report: report(PLAN) }, null],
    ['is unknown', {}, null],
  ])('%s', (_, over, expected) => expect(openFix(detail(over))).toEqual(expected));
});

describe('the bar that leads to the fix', () => {
  let observers;
  const see = (isIntersecting) => act(() => observers.at(-1).callback([{ isIntersecting }]));
  beforeEach(() => {
    observers = [];
    vi.stubGlobal('IntersectionObserver', class {
      constructor(callback) { this.callback = callback; observers.push(this); }

      observe(target) { this.target = target; }

      disconnect() { this.gone = true; }
    });
  });
  afterEach(() => vi.unstubAllGlobals());
  const bar = () => document.querySelector('.zq-inc-fixbar');

  it('shows only while the fix is out of sight, and takes the reader and the keyboard there', async () => {
    server.detail = () => answer(detail({ fixes: [fix('PENDING_APPROVAL')] }));
    const view = mount('/incidents?incident=inc-1');
    const step = await screen.findByRole('region', { name: 'The fix' });
    expect(observers.at(-1).target).toBe(step);
    expect(bar()).not.toBeVisible();
    see(false);
    expect(bar()).toBeVisible();
    expect(bar()).toHaveTextContent('Raise the memory limitWaiting for approval');
    fireEvent.click(screen.getByRole('button', { name: 'See the fix' }));
    expect(within(step).getByRole('heading', { name: /The fix/ })).toHaveFocus();
    see(true);
    expect(screen.queryByRole('button', { name: 'See the fix' })).toBeNull();
    view.unmount();
    expect(observers.every((o) => o.gone)).toBe(true);
  });

  it('never decides: approving stays with the fix, and a viewer only reads', async () => {
    server.detail = () => answer(detail({ fixes: [fix('PENDING_APPROVAL')] }));
    mount('/incidents?incident=inc-1', { user: { ...USER, role: 'viewer' } });
    await screen.findByRole('region', { name: 'The fix' });
    see(false);
    expect(within(bar()).getAllByRole('button').map((b) => b.textContent)).toEqual(['See the fix']);
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'See the fix' }));
    expect(apiFetch.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET')).toEqual([]);
  });

  it('comes with a fix that is proposed while the page is open, and goes with it', () => {
    const story = (over) => <><section><h3 id="incident-step-3">The fix</h3></section><IncidentFixBar incident={detail(over)} /></>;
    const view = render(story({}));
    expect(bar()).toBeNull();
    view.rerender(story({ pod_report: report(PLAN) }));
    see(false);
    expect(bar()).toBeVisible();
    view.rerender(story({ fixes: [fix('PENDING')], pod_report: report(PLAN) }));
    expect(bar()).toBeNull();
  });

  it('stays away in a browser that can’t tell what is in sight', async () => {
    vi.stubGlobal('IntersectionObserver', undefined);
    server.detail = () => answer(detail({ fixes: [fix('PENDING_APPROVAL')] }));
    mount('/incidents?incident=inc-1');
    await screen.findByRole('region', { name: 'The fix' });
    expect(bar()).not.toBeVisible();
  });
});

describe('the Clusters page', () => {
  const cluster = {
    cluster_id: 'c-1', name: 'prod-eu', provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 3, ready_nodes: 3, total_pods: 9,
    problematic_pods_count: 0, last_checked_at: `${new Date().toISOString().slice(0, 19).replace('T', ' ')} UTC`, connection_mode: 'agent-push',
  };
  const show = (over = {}) => render(
    <ClustersPage
      user={USER} clusters={[cluster]} filteredClusters={[cluster]} searchQuery="" setSearchQuery={vi.fn()} setSelectedCluster={vi.fn()}
      setShowAddModal={vi.fn()} handleDeleteCluster={vi.fn()} handleDeleteAllClusters={vi.fn()} triggerToast={vi.fn()} {...over}
    />,
  );

  it('has "Remove all" after the list, and "Connect a cluster" first', () => {
    show();
    const names = screen.getAllByRole('button').map((b) => b.textContent);
    expect(names[0]).toBe('Connect a cluster');
    expect(names.at(-1)).toBe('Remove all (1)');
    const table = screen.getByRole('table', { name: 'Clusters' });
    expect(table.compareDocumentPosition(screen.getByRole('button', { name: 'Remove all (1)' })) & window.Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('keeps it when a search hides every cluster, and has none without clusters', () => {
    const view = show({ filteredClusters: [], searchQuery: 'x' });
    expect(screen.getByRole('button', { name: 'Remove all (1)' })).toBeInTheDocument();
    view.unmount();
    show({ clusters: [], filteredClusters: [] });
    expect(screen.queryByRole('button', { name: /Remove all/ })).toBeNull();
  });
});

it('a table has short rows on a phone only where its page asks for them', () => {
  const props = {
    title: 'Things', name: 'things', clusters: [], columns: [{ key: 'a', title: 'A', cell: (r) => r }], rowKey: (r) => r, sort: { key: 'a', desc: false },
    onSort: vi.fn(), empty: 'None', list: { items: ['one'], total: 1, page: 0, setPage: vi.fn(), pageSize: 50, error: '', reload: vi.fn() },
  };
  const view = render(<FleetTable {...props} />);
  expect(screen.getByRole('table')).not.toHaveClass('zq-table--short');
  view.rerender(<FleetTable {...props} short />);
  expect(screen.getByRole('table')).toHaveClass('zq-table--short');
});
