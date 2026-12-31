// The Clusters page (UI item 10): one table that sorts, filters and shows only what the clusters reported.
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));
vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import ClustersPage from '../pages/ClustersPage';

const NOW = new Date('2026-12-26T10:00:00Z');
const cluster = (name, over = {}) => ({
  cluster_id: `c-${name}`, name, provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 3, ready_nodes: 3, total_pods: 20,
  problematic_pods_count: 0, last_checked_at: '2026-12-26 09:55:00 UTC', connection_mode: 'agent-push', ...over,
});
const PLAN = { action: 'restart', automatic: true, problem: 'It keeps crashing.', fix: 'Restart the pods.', needs_approval: false };
const crash = { pod_name: 'api-1', namespace: 'shop', status: 'CrashLoopBackOff', restart_count: 7, fix_plan: PLAN };
const FLEET = [
  cluster('node-10', { total_pods: 5 }),
  cluster('node-2', { total_pods: 40, is_mock: true }),
  cluster('shop', { overall_status: 'Critical', problematic_pods_count: 4, top_issue: crash }),
  cluster('small', { overall_status: 'Warning', problematic_pods_count: 1, top_issue: { ...crash, status: 'Pending', fix_plan: { automatic: false, fix: 'Add a node.' } } }),
  cluster('gone', { overall_status: 'Offline', problematic_pods_count: 2, last_checked_at: '2026-12-26 07:00:00 UTC', top_issue: { pod_name: 'outbound-daemon', namespace: 'zelqora-agent', status: 'Offline' } }),
  cluster('new', { total_nodes: 0, ready_nodes: 0, total_pods: 0, last_checked_at: 'Waiting for the first report' }),
];

const as = (role) => ({ id: 'u1', email: 'a@example.com', role });
const page = (props = {}) => (
  <ClustersPage
    user={as('admin')}
    clusters={FLEET} filteredClusters={props.clusters || FLEET} loaded loadError="" onRetry={vi.fn()} searchQuery="" setSearchQuery={vi.fn()}
    setSelectedCluster={vi.fn()} setShowAddModal={vi.fn()} {...props}
  />
);
const show = (props) => render(page(props));
const showAll = (props) => {
  show(props);
  fireEvent.click(screen.getByRole('button', { name: 'Show all details' }));
};
const titles = () => screen.getAllByRole('columnheader').map((h) => h.textContent);
const rows = () => screen.getAllByRole('row').slice(1);
const names = () => rows().map((r) => within(r).getAllByRole('cell')[0].textContent);
const cells = (name) => within(screen.getByRole('button', { name: `Open ${name}` }).closest('tr')).getAllByRole('cell').map((c) => c.textContent);
const header = (name) => screen.getByRole('columnheader', { name });
const states = () => within(screen.getByRole('group', { name: 'State' }));

beforeEach(() => vi.useFakeTimers({ now: NOW, toFake: ['Date'] }));
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  apiFetch.mockReset();
});

describe('what each row says', () => {
  it('starts with four columns: what, how it is, what is wrong and how old that is, the worst first', () => {
    show();
    expect(titles()).toEqual(['Cluster', 'State', 'Problems', 'Last report']);
    expect(names()).toEqual(['shop', 'gone', 'new', 'small', 'node-2', 'node-10']);
    expect(cells('shop')).toEqual(['shop', 'Critical', 'Keeps crashing CrashLoopBackOffshop/api-1, and 3 more', '5 min ago']);
    expect(cells('node-2')).toEqual(['node-2', 'Healthy', 'None reported', 'Demo data']);
    expect(cells('new')).toEqual(['new', 'No report yet', 'Waits for its first report', 'Never']);
    expect(cells('gone')).toEqual(['gone', 'Offline', 'Stopped reporting', '3 h ago']);
  });

  it('gives the figures, the fix and the single states with all details', () => {
    showAll();
    expect(cells('shop')).toEqual(['shop', 'Critical', 'Keeps crashing CrashLoopBackOffshop/api-1, and 3 moreFix for shop/api-1: Restart the pods.Try a restart', '5 min ago', '4', '20', '3 of 3', 'AWS EKS', 'Not known']);
    expect(cells('node-2').slice(1, 5)).toEqual(['Healthy', 'None reported', 'Demo data', '0']);
    expect(cells('node-2').at(-1)).toBe('None');
    fireEvent.click(screen.getByRole('button', { name: 'Show fewer details' }));
    expect(titles()).toHaveLength(4);
  });

  const mild = { ...crash, status: 'ImagePullBackOff' };
  it.each([
    ['the critical failure, not the milder one that has a fix', { problematic_pods_count: 2, critical_pods_count: 1, top_issue: mild, worst_issue: { pod_name: 'db-0', namespace: 'data', status: 'OOMKilled' } }, 'Ran out of memory OOMKilleddata/db-0, and 1 more'],
    ['nodes that are down', { overall_status: 'Critical', ready_nodes: 1 }, '2 of 3 nodes not ready'],
    ['nodes that are down before a milder failure', { problematic_pods_count: 1, ready_nodes: 2, top_issue: mild }, '1 of 3 nodes not readyAlso 1 failure'],
    ['a critical failure before nodes that are down, and those too', { problematic_pods_count: 1, ready_nodes: 2, top_issue: crash }, 'Keeps crashing CrashLoopBackOffshop/api-1. 1 of 3 nodes not ready'],
    ['a report that is late, and what it said about the nodes', { overall_status: 'Warning', problematic_pods_count: 1, ready_nodes: 2, top_issue: { pod_name: 'outbound-daemon', namespace: 'zelqora-agent', status: 'HeartbeatLost' } }, 'Report overdue1 of 3 nodes not ready'],
    ['failures nobody described', { problematic_pods_count: 2 }, '2 failures'],
    ['a failure we have no words for by its name', { problematic_pods_count: 1, top_issue: { ...crash, status: 'Strange' } }, 'Strangeshop/api-1'],
  ])('names %s', (_, over, text) => {
    show({ clusters: [cluster('one', over)] });
    expect(cells('one')[2]).toBe(text);
  });

  it('never makes a cluster look healthy that did not report, or stopped', () => {
    showAll();
    expect(cells('new').slice(1, 8)).toEqual(['No report yet', 'Waits for its first report', 'Never', 'Not known', 'Not known', 'Not known', 'AWS EKS']);
    expect(cells('gone').slice(1, 5)).toEqual(['Offline', 'Stopped reporting', '3 h ago', 'Not known']);
    expect(states().getByRole('button', { name: 'Healthy 2' })).toBeInTheDocument();
    expect(states().getByRole('button', { name: 'No data 2' })).toBeInTheDocument();
  });

  it('opens the cluster', () => {
    const setSelectedCluster = vi.fn();
    show({ setSelectedCluster });
    fireEvent.click(screen.getByRole('button', { name: 'Open shop' }));
    expect(setSelectedCluster).toHaveBeenCalledWith(FLEET[2]);
  });
});

describe('the agent’s version', () => {
  const update = (current, over) => ({ state: 'outdated', severity: 'warning', current, latest: '1.24.0', missing: [], ...over });
  const AGENTS = [
    cluster('latest', { agent_version: '1.24.0', agent_update: update('1.24.0', { state: 'current', severity: null }) }),
    cluster('older', { agent_version: 'v1.9.0', agent_update: update('1.9.0') }),
    cluster('ancient', { agent_version: '1.1.0', agent_update: update('1.1.0', { severity: 'critical' }) }),
    cluster('kubeconfig', { connection_mode: 'direct', agent_version: '1.24.0' }),
    cluster('new', { total_nodes: 0, ready_nodes: 0, total_pods: 0, last_checked_at: 'Waiting for the first report' }),
  ];

  it('shows, and says which ones need an update', () => {
    showAll({ clusters: AGENTS });
    const agent = Object.fromEntries(AGENTS.map((c) => [c.name, cells(c.name).at(-1)]));
    expect(agent).toEqual({
      latest: 'v1.24.0', older: 'v1.9.0 Update to v1.24.0', ancient: 'v1.1.0 Update needed: can’t run fixes', kubeconfig: 'None', new: 'Not known',
    });
    // An old agent isn't a sick cluster: no health colour for it.
    const old = screen.getByText(/Update needed/);
    expect(old.closest('td').querySelector('.badge, .pulse-dot')).toBeNull();
  });

  it('says without the details too that one can’t run fixes, but not that a newer one exists', () => {
    show({ clusters: AGENTS });
    expect(cells('ancient')[2]).toBe('None reportedIts agent can’t run fixes until it is updated');
    expect(cells('older')[2]).toBe('None reported');
  });

  it('sorts, the oldest first and those without one last', () => {
    showAll({ clusters: AGENTS });
    fireEvent.click(within(header(/^Agent/)).getByRole('button'));
    expect(names()).toEqual(['ancient', 'older', 'latest', 'kubeconfig', 'new']);
    fireEvent.click(within(header(/^Agent/)).getByRole('button'));
    expect(names()).toEqual(['latest', 'older', 'ancient', 'kubeconfig', 'new']);
  });
});

describe('sorting', () => {
  it('shows the column it is sorted by, also one that is only there with all details', () => {
    show();
    const list = screen.getByRole('combobox', { name: 'Sort by' });
    fireEvent.change(list, { target: { value: 'pods' } });
    expect(titles()).toEqual(['Cluster', 'State', 'Problems', 'Last report', 'Pods']);
    fireEvent.change(list, { target: { value: 'state' } });
    expect(titles()).toHaveLength(4);
  });

  it('sorts by a column, and the other way at the second press, what is not known last', () => {
    showAll();
    expect(header('State')).toHaveAttribute('aria-sort', 'ascending');
    fireEvent.click(screen.getByRole('button', { name: 'Pods' }));
    expect(names()).toEqual(['node-2', 'shop', 'small', 'gone', 'node-10', 'new']);
    expect(header('Pods')).toHaveAttribute('aria-sort', 'descending');
    expect(header('State')).not.toHaveAttribute('aria-sort');
    fireEvent.click(screen.getByRole('button', { name: 'Pods' }));
    expect(names()[0]).toBe('node-10');
    expect(names().at(-1)).toBe('new');
  });

  it.each([
    ['Cluster', 'big', 'small'], ['State', 'big', 'shop'], ['Problems', 'shop', 'node-10'], ['Failing', 'shop', 'new'],
    ['Nodes ready', 'big', 'new'], ['Provider', 'big', 'node-10'], ['Last report', 'gone', 'node-2'],
  ])('sorts by %s', (title, first, last) => {
    showAll({ clusters: [...FLEET, cluster('big', { total_nodes: 9, ready_nodes: 9, provider: 'AKS' })] });
    fireEvent.click(screen.getByRole('button', { name: title }));
    expect([names()[0], names().at(-1)]).toEqual([first, last]);
  });

  it('puts node-2 before node-10', () => {
    show();
    fireEvent.click(screen.getByRole('button', { name: 'Cluster' }));
    expect(names()).toEqual(['gone', 'new', 'node-2', 'node-10', 'shop', 'small']);
  });

  it('has a list for it where the rows are blocks without column titles', () => {
    show();
    fireEvent.change(screen.getByRole('combobox', { name: 'Sort by' }), { target: { value: 'report' } });
    expect(names()[0]).toBe('gone'); // the oldest report
    fireEvent.click(screen.getByRole('button', { name: 'Turn the order around' }));
    expect(names()[0]).toBe('shop');
  });
});

describe('the states', () => {
  it('narrows the table to the clusters with problems, also those nothing is known about', () => {
    show();
    expect(states().getAllByRole('button').map((b) => b.textContent)).toEqual(['All 6', 'With problems 4']);
    fireEvent.click(states().getByRole('button', { name: 'With problems 4' }));
    expect(names()).toEqual(['shop', 'gone', 'new', 'small']);
  });

  it('says it in words when no cluster has a problem, unless a search hides some', () => {
    const { rerender } = show({ clusters: FLEET.slice(0, 2) });
    fireEvent.click(states().getByRole('button', { name: 'With problems 0' }));
    expect(screen.getByText('No cluster has a problem.')).toBeInTheDocument();
    rerender(page({ clusters: FLEET.slice(0, 2), searchQuery: 'node' }));
    expect(screen.queryByText('No cluster has a problem.')).toBeNull();
    expect(screen.getByText('No clusters in this state.')).toBeInTheDocument();
  });

  it('keeps a single state in view while it is chosen', () => {
    showAll({ clusters: FLEET.slice(0, 3) });
    fireEvent.click(states().getByRole('button', { name: 'Critical 1' }));
    fireEvent.click(screen.getByRole('button', { name: 'Show fewer details' }));
    expect(states().getAllByRole('button').map((b) => b.textContent)).toEqual(['All 3', 'With problems 1', 'Critical 1']);
    expect(names()).toEqual(['shop']);
  });

  it('narrows the table to one, and says when it is empty', () => {
    showAll({ clusters: FLEET.slice(0, 3) });
    expect(states().queryByRole('button', { name: /No data/ })).toBeNull();
    fireEvent.click(states().getByRole('button', { name: 'Critical 1' }));
    expect(states().getByRole('button', { name: 'Critical 1' })).toHaveAttribute('aria-pressed', 'true');
    expect(names()).toEqual(['shop']);
    fireEvent.click(states().getByRole('button', { name: 'Warning 0' }));
    expect(screen.getByText('No clusters in this state.')).toBeInTheDocument();
    fireEvent.click(states().getByRole('button', { name: 'All 3' }));
    expect(rows()).toHaveLength(3);
  });

  it('shows a large fleet page by page, from the first page after a change', () => {
    const many = Array.from({ length: 120 }, (_, i) => cluster(`c${i}`));
    show({ clusters: many });
    const pager = within(screen.getByRole('navigation', { name: 'Pages of clusters' }));
    expect(rows()).toHaveLength(50);
    fireEvent.click(pager.getByRole('button', { name: 'Next' }));
    fireEvent.click(pager.getByRole('button', { name: 'Next' }));
    expect(pager.getByText('101 to 120 of 120')).toBeInTheDocument();
    expect(names()[0]).toBe('c100');
    fireEvent.click(screen.getByRole('button', { name: 'Cluster' }));
    expect(pager.getByText('1 to 50 of 120')).toBeInTheDocument();
  });
});

describe('fixes and the search', () => {
  it('offers a fix only where one is planned, and says why it was refused', async () => {
    const triggerToast = vi.fn();
    apiFetch.mockResolvedValue({ ok: false, status: 403, json: async () => ({ detail: 'Operators only.' }) });
    showAll({ triggerToast });
    const button = screen.getByRole('button', { name: 'Try a restart' }); // the only one
    expect(button).toHaveAccessibleDescription('Fix for shop/api-1: Restart the pods.');
    fireEvent.click(button);
    await waitFor(() => expect(triggerToast).toHaveBeenCalledWith('Operators only.', 'error'));
    expect(screen.getByRole('button', { name: 'Try a restart' })).toBeEnabled();
    expect(screen.queryByText('Fix sent')).toBeNull();
  });

  it('says what it was searched for, and clears it', () => {
    const setSearchQuery = vi.fn();
    show({ filteredClusters: [FLEET[0]], searchQuery: 'node-10', setSearchQuery });
    expect(screen.getByText('Matching “node-10”.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Clear the search' }));
    expect(setSearchQuery).toHaveBeenCalledWith('');
  });
});

describe('what each role may do', () => {
  const buttons = () => ['Connect a cluster', 'Try a restart', /remove/i].filter((name) => screen.queryByRole('button', { name }));

  it.each([
    ['admin', ['Connect a cluster', 'Try a restart']],
    ['operator', ['Connect a cluster', 'Try a restart']],
    ['viewer', []],
  ])('shows an %s only the buttons that work, and none that removes a cluster', (role, expected) => {
    showAll({ user: as(role) });
    expect(buttons()).toEqual(expected);
    expect(cells('shop')[2]).toContain('CrashLoopBackOffshop/api-1'); // everybody sees the problem
    expect(screen.getByRole('button', { name: 'Open shop' })).toBeInTheDocument();
  });

  it('offers nothing to change while nobody is known to be signed in', () => {
    showAll({ user: null });
    expect(buttons()).toEqual([]);
  });

  it('tells a viewer without clusters who can connect one', () => {
    show({ user: as('viewer'), clusters: [] });
    expect(screen.getByText('No cluster is connected yet. An operator or admin of your organization can connect one.')).toBeInTheDocument();
  });
});

describe('without rows', () => {
  it('tells an empty fleet from a search that matches nothing', () => {
    const { rerender } = show({ clusters: [] });
    expect(screen.getByText('No cluster is connected yet.')).toBeInTheDocument();
    rerender(page({ filteredClusters: [], searchQuery: 'nope' }));
    expect(screen.getByText('No clusters match “nope”.')).toBeInTheDocument();
  });

  it('says that it is loading, or why it could not, instead of "none yet"', () => {
    const onRetry = vi.fn();
    const { rerender } = show({ clusters: [], loaded: false });
    expect(screen.getByText('Loading the clusters…')).toBeInTheDocument();
    expect(screen.queryByText('No cluster is connected yet.')).toBeNull();
    rerender(page({ clusters: [], loaded: false, loadError: 'the server can’t be reached.', onRetry }));
    expect(screen.getByRole('alert')).toHaveTextContent('Couldn’t load the clusters: the server can’t be reached.');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(onRetry).toHaveBeenCalled();
  });
});
