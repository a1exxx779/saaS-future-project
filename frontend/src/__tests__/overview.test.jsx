// UI item 6: the overview starts with what needs attention, then shows the state of the fleet and how fresh it is.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import OverviewPage from '../pages/OverviewPage';
import { listAttention } from '../utils/attention';
import { clusterState, describeFreshness, lastReportAt } from '../utils/clusterState';

const NOW = Date.parse('2026-12-25T10:00:00Z');
const at = (secondsAgo) => new Date(NOW - secondsAgo * 1000).toISOString();
const report = (secondsAgo) => at(secondsAgo).replace('T', ' ').replace('.000Z', ' UTC');
const cluster = (name, overall_status = 'Healthy', more = {}) => ({
  cluster_id: name, name, provider: 'EKS', overall_status, total_nodes: 3, ready_nodes: 3, total_pods: 20,
  problematic_pods_count: 0, last_checked_at: report(12), ...more,
});
const waitingCluster = (name) => cluster(name, 'Healthy', { total_nodes: 0, ready_nodes: 0, total_pods: 0, last_checked_at: 'Waiting for the first report' });
const incident = (id, more = {}) => ({
  id, cluster_id: 'prod', cluster_name: 'prod', issue_type: 'CrashLoopBackOff', namespace: 'shop', pod_name: `pod-${id}`,
  severity: 'CRITICAL', message: '', status: 'ACTIVE', assigned_to: 'unassigned', created_at: at(7200), resolved_at: null, ...more,
});
const fix = (id, more = {}) => ({
  action_id: id, cluster_id: 'prod', cluster_name: 'prod', action_type: 'scale_memory', namespace: 'shop', pod_name: `pod-${id}`, queued_at: at(300), ...more,
});
const pod = (name, more = {}) => ({ cluster_id: 'prod', cluster_name: 'prod', namespace: 'shop', pod_name: name, status: 'ImagePullBackOff', restart_count: 1, ...more });
const NOTHING = { incidents: [], openIncidents: 0, fixes: [], failingPods: [], clusters: [] };
const titles = (sources) => listAttention({ ...NOTHING, ...sources }).map((row) => row.title);

describe('listAttention', () => {
  it('makes one row of a failing pod, its incident and its waiting fix', () => {
    const rows = listAttention({ ...NOTHING, incidents: [incident('1')], openIncidents: 1, fixes: [fix('1')], failingPods: [pod('pod-1')] });
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ title: 'CrashLoopBackOff', where: 'shop/pod-1 on prod', fixWaiting: true, to: '/incidents?incident=1' });
  });

  it('keeps the same pod in another cluster or namespace apart', () => {
    expect(listAttention({
      ...NOTHING, incidents: [incident('1')], openIncidents: 1, fixes: [fix('1', { cluster_id: 'other' })], failingPods: [pod('pod-1', { namespace: 'web' })],
    })).toHaveLength(3);
  });

  it('puts decisions first, then critical, silent clusters and warnings', () => {
    expect(titles({
      incidents: [incident('w', { severity: 'WARNING', issue_type: 'Pending' }), incident('c')],
      openIncidents: 2,
      fixes: [fix('x')],
      clusters: [cluster('gone', 'Offline')],
    })).toEqual(['Proposed fix: Raise the memory limit', 'CrashLoopBackOff', 'Stopped reporting', 'Pending']);
  });

  it('lists a failing pod without an incident, but not while some incidents are not at hand', () => {
    expect(titles({ failingPods: [pod('a')] })).toEqual(['ImagePullBackOff']);
    expect(titles({ failingPods: [pod('a')], incidents: [incident('1')], openIncidents: 200 })).toEqual(['CrashLoopBackOff']);
  });

  it('shows a silent agent as its cluster, not as a failing pod', () => {
    const silent = { namespace: 'zelqora-agent', pod_name: 'outbound-daemon' };
    expect(titles({ failingPods: [pod('x', silent)], clusters: [cluster('prod', 'Warning', { problematic_pods_count: 1, top_issue: { ...silent, status: 'HeartbeatLost' } })] }))
      .toEqual(['Report overdue']);
  });

  it('gives every cluster that is not healthy a reason, once', () => {
    expect(titles({ clusters: [cluster('ok')] })).toEqual([]);
    expect(titles({ clusters: [cluster('n', 'Healthy', { ready_nodes: 2 })] })).toEqual(['1 of 3 nodes not ready']);
    expect(titles({ clusters: [cluster('u', 'Unreachable')] })).toEqual(['Unreachable']);
    expect(titles({ clusters: [cluster('f', 'Healthy', { problematic_pods_count: 2 })] })).toEqual(['2 failures']);
    expect(titles({ clusters: [waitingCluster('new')] })).toEqual(['Hasn’t reported yet']);
    // Its failing pod says why already.
    expect(titles({ clusters: [cluster('prod', 'Critical', { problematic_pods_count: 1 })], failingPods: [pod('a')] })).toEqual(['ImagePullBackOff']);
  });
});

describe('the state of a cluster and its freshness', () => {
  it('reads the report time, and knows when there is none', () => {
    expect(lastReportAt({ last_checked_at: '2026-12-25 09:59:48 UTC' })).toBe(NOW - 12_000);
    expect(lastReportAt({ last_checked_at: 'Waiting for the first report' })).toBeNull();
    expect(lastReportAt({})).toBeNull();
  });

  it('never calls a cluster healthy that has not reported', () => {
    expect(clusterState(waitingCluster('new'))).toEqual({ health: 'offline', label: 'No report yet' });
    expect(clusterState(cluster('gone', 'Offline'))).toEqual({ health: 'offline', label: 'Offline' });
    expect(clusterState(cluster('node', 'Healthy', { ready_nodes: 2 })).health).toBe('critical');
    expect(clusterState(cluster('ok'))).toEqual({ health: 'healthy', label: 'Healthy' });
  });

  it('names the oldest report and the clusters without one', () => {
    const old = cluster('old', 'Offline', { last_checked_at: report(300) });
    expect(describeFreshness([cluster('a'), cluster('b')], NOW)).toBe('All reported in the last minute.');
    expect(describeFreshness([cluster('a'), old], NOW)).toBe('Oldest report: old, 5 min ago.');
    expect(describeFreshness([cluster('a'), waitingCluster('n')], NOW)).toBe('1 cluster hasn’t reported yet. The others reported in the last minute.');
    expect(describeFreshness([cluster('demo', 'Healthy', { is_mock: true })], NOW)).toBe('Demo data only: no real cluster is connected.');
  });
});

describe('OverviewPage', () => {
  let answers;
  const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
  beforeEach(() => {
    vi.useFakeTimers({ now: NOW });
    answers = { incidents: [], open: 0, fixes: [], pods: [], podsTotal: undefined, namespaces: [] };
    vi.mocked(apiFetch).mockImplementation(async (url) => {
      if (url.startsWith('/api/v1/incidents/summary')) return json({ open: answers.open, resolved: 0 });
      if (url.startsWith('/api/v1/incidents')) return answers.incidents === null ? json({ detail: 'Database is busy' }, 503) : json(answers.incidents);
      if (url.startsWith('/api/v1/remediations')) return json({ approvals: answers.fixes });
      if (url.startsWith('/api/v1/fleet/failing-pods')) return json({ total: answers.podsTotal ?? answers.pods.length, items: answers.pods });
      return json({ total: answers.namespaces.length, items: answers.namespaces });
    });
  });
  afterEach(() => vi.useRealTimers());

  const show = async (props = {}) => {
    const on = { onRetry: vi.fn(), setSelectedCluster: vi.fn(), onNavigate: vi.fn(), onConnectCluster: vi.fn(), onAddDemo: vi.fn(async () => {}), onOpenDocs: vi.fn() };
    const clusters = props.clusters || [cluster('prod')];
    render(
      <MemoryRouter>
        <OverviewPage user={{ email: 'me@example.com', role: 'viewer' }} filteredClusters={clusters} searchQuery="" loadedAt={NOW} loadError="" {...on} {...props} clusters={clusters} />
      </MemoryRouter>,
    );
    await act(() => vi.advanceTimersByTimeAsync(10));
    return on;
  };
  const attention = () => within(screen.getByRole('region', { name: 'Needs attention' }));

  it('starts with what needs attention, before the figures and the clusters', async () => {
    answers = { ...answers, incidents: [incident('1', { assigned_to: 'me@example.com' })], open: 1, fixes: [fix('1')], pods: [pod('pod-1')] };
    await show({ clusters: [cluster('prod', 'Critical', { problematic_pods_count: 1 })] });
    const page = document.body.textContent;
    expect(page.indexOf('Needs attention')).toBeLessThan(page.indexOf('Fleet health'));
    expect(page.indexOf('Fleet health')).toBeLessThan(page.indexOf('Reported less than a minute ago'));

    expect(attention().getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      '1 fix to approve', '1 open incident', '1 failure',
      'CriticalCrashLoopBackOffshop/pod-1 on prodOpen for 2 hYoursReview the fix',
    ]);
    expect(attention().getByRole('link', { name: 'CrashLoopBackOff' })).toHaveAttribute('href', '/incidents?incident=1');
    expect(attention().getByRole('link', { name: 'Review the fix' })).toHaveAttribute('href', '/approvals');
  });

  it('asks for the lists while the clusters are still loading, and only once', async () => {
    const page = (props) => (
      <MemoryRouter>
        <OverviewPage user={{ email: 'me@example.com', role: 'viewer' }} filteredClusters={props.clusters} searchQuery="" loadError="" {...props} />
      </MemoryRouter>
    );
    const asked = () => vi.mocked(apiFetch).mock.calls.filter(([url]) => url.startsWith('/api/v1/fleet/failing-pods')).length;
    vi.mocked(apiFetch).mockClear();
    const { rerender } = render(page({ clusters: [], loadedAt: null }));
    await act(() => vi.advanceTimersByTimeAsync(10));
    expect(screen.getByRole('status')).toHaveTextContent('Loading the clusters');
    expect(asked()).toBe(1);
    rerender(page({ clusters: [cluster('prod')], loadedAt: NOW }));
    expect(attention().getByText('Nothing right now.')).toBeInTheDocument(); // at once
    expect(asked()).toBe(1);
    rerender(page({ clusters: [cluster('prod'), cluster('new')], loadedAt: NOW }));
    expect(asked()).toBe(2);
    await act(() => vi.advanceTimersByTimeAsync(10));
  });

  it('shows what is below together with the list, but waits a second at most', async () => {
    let answer;
    const others = vi.mocked(apiFetch).getMockImplementation();
    vi.mocked(apiFetch).mockImplementation((url) => (url.startsWith('/api/v1/remediations') ? new Promise((resolve) => { answer = resolve; }) : others(url)));
    await show();
    expect(attention().getByRole('status')).toBeInTheDocument();
    expect(screen.queryByText('Fleet health')).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(screen.getByText('Fleet health')).toBeInTheDocument();
    expect(attention().getByRole('status')).toBeInTheDocument();
    await act(async () => { answer(json({ approvals: [] })); });
    expect(attention().getByText('Nothing right now.')).toBeInTheDocument();
  });

  it('says that nothing is wrong only when everything loaded and every cluster is healthy', async () => {
    await show();
    expect(attention().getByText('Nothing right now.')).toBeInTheDocument();
    expect(attention().getByText(/prod reported in the last minute/)).toBeInTheDocument();
  });

  it('does not say that nothing is wrong when a list could not be loaded', async () => {
    answers.incidents = null;
    await show();
    expect(attention().getByRole('alert')).toHaveTextContent('Couldn’t load the open incidents: Database is busy');
    expect(attention().queryByText('Nothing right now.')).toBeNull();
    answers.incidents = [];
    fireEvent.click(attention().getByRole('button', { name: 'Try again' }));
    await act(() => vi.advanceTimersByTimeAsync(10));
    expect(attention().getByText('Nothing right now.')).toBeInTheDocument();
  });

  it('keeps what it knew when a refresh fails', async () => {
    answers = { ...answers, incidents: [incident('1')], open: 1 };
    await show();
    answers.incidents = null;
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(attention().getByRole('alert')).toBeInTheDocument();
    expect(attention().getByRole('link', { name: 'CrashLoopBackOff' })).toBeInTheDocument();
  });

  it('shows the most urgent of many, and says so', async () => {
    answers = { ...answers, incidents: Array.from({ length: 30 }, (_, i) => incident(String(i))), open: 30 };
    await show();
    expect(attention().getAllByRole('link', { name: 'CrashLoopBackOff' })).toHaveLength(8);
    expect(attention().getByText(/The 8 most urgent of 30\./)).toBeInTheDocument();
  });

  it('opens a silent cluster from its row', async () => {
    const gone = cluster('gone', 'Offline', { last_checked_at: report(300) });
    const { setSelectedCluster } = await show({ clusters: [gone] });
    expect(attention().getByText('Last report 5 min ago')).toBeInTheDocument();
    fireEvent.click(attention().getByRole('button', { name: 'Stopped reporting' }));
    expect(setSelectedCluster).toHaveBeenCalledWith(gone);
  });

  it('narrows everything to the search', async () => {
    answers = { ...answers, fixes: [fix('1')] };
    await show({ searchQuery: 'web', filteredClusters: [] });
    expect(vi.mocked(apiFetch).mock.calls.some(([url]) => url === '/api/v1/incidents?status=ACTIVE&q=web&limit=100')).toBe(true);
    expect(attention().getByText('Nothing that needs attention matches “web”.')).toBeInTheDocument();
    expect(screen.getByText('No cluster matches “web”.')).toBeInTheDocument();
  });

  it('lists the clusters worst first, and links to the rest', async () => {
    const { setSelectedCluster } = await show({
      clusters: [...Array.from({ length: 13 }, (_, i) => cluster(`ok-${i}`)), waitingCluster('new'), cluster('bad', 'Critical', { problematic_pods_count: 4 })],
    });
    const cards = within(screen.getByRole('region', { name: 'Clusters' })).getAllByRole('button');
    expect(cards).toHaveLength(12);
    expect(cards[0]).toHaveTextContent('badCritical3 of 3 nodes ready, 20 pods, 4 failingReported less than a minute ago');
    expect(cards[1]).toHaveTextContent('newNo report yet');
    expect(screen.getByRole('link', { name: 'All 15 clusters' })).toHaveAttribute('href', '/clusters');
    fireEvent.click(cards[0]);
    expect(setSelectedCluster).toHaveBeenCalledWith(expect.objectContaining({ name: 'bad' }));
  });

  it('shows no figures before the clusters are loaded, and says why when they can’t be', async () => {
    await show({ clusters: [], loadedAt: null });
    expect(screen.getByRole('status')).toHaveTextContent('Loading the clusters…');
    expect(screen.queryByText('Fleet health')).toBeNull();
  });

  it('dates what it still shows when the clusters can’t be refreshed', async () => {
    const { onRetry } = await show({ loadError: "the server can't be reached." });
    expect(screen.getByRole('alert')).toHaveTextContent(`What is shown is from ${new Date(NOW).toLocaleTimeString()}.`);
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(onRetry).toHaveBeenCalled();
  });

  it('offers to connect a cluster to those who may, instead of empty panels', async () => {
    const { onConnectCluster } = await show({ clusters: [], user: { email: 'o@example.com', role: 'Operator' } });
    expect(screen.queryByText('Fleet health')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Connect a cluster' }));
    expect(onConnectCluster).toHaveBeenCalled();
  });

  it('gives an admin three first steps, an operator two: only admins invite people', async () => {
    const steps = () => screen.getAllByRole('listitem').map((li) => within(li).getByRole('heading').textContent);
    await show({ clusters: [], user: { email: 'a@example.com', role: 'Admin' } });
    expect(steps()).toEqual(['Connect a cluster', 'Or look around with a demo', 'Invite a colleague']);
    expect(screen.getByRole('link', { name: 'Invite a colleague' })).toHaveAttribute('href', '/organization#invite');
    cleanup();
    await show({ clusters: [], user: { email: 'o@example.com', role: 'operator' } });
    expect(steps()).toEqual(['Connect a cluster', 'Or look around with a demo']);
  });

  it('adds one demo cluster, however often the button is clicked, and lets it be tried again after a failure', async () => {
    let answer;
    const onAddDemo = vi.fn(() => new Promise((resolve) => { answer = resolve; }));
    await show({ clusters: [], user: { email: 'a@example.com', role: 'admin' }, onAddDemo });
    fireEvent.click(screen.getByRole('button', { name: 'Add a demo cluster' }));
    const busy = screen.getByRole('button', { name: 'Adding the demo cluster…' });
    expect(busy).toBeDisabled();
    fireEvent.click(busy);
    expect(onAddDemo).toHaveBeenCalledTimes(1);
    await act(async () => answer());
    expect(screen.getByRole('button', { name: 'Add a demo cluster' })).toBeEnabled();
  });

  it('says that demo data is made up, until a real cluster is connected', async () => {
    const demo = cluster('demo', 'Healthy', { is_mock: true });
    const { onConnectCluster } = await show({ clusters: [demo], user: { email: 'a@example.com', role: 'admin' } });
    expect(screen.getByText(/This is a demo: everything in it is made up/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Connect a real cluster' }));
    expect(onConnectCluster).toHaveBeenCalled();
    cleanup();
    await show({ clusters: [demo] });
    expect(screen.getByText(/This is a demo: everything in it is made up/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Connect a real cluster' })).toBeNull();
    cleanup();
    await show({ clusters: [demo, cluster('prod')] });
    expect(screen.queryByText(/This is a demo: everything in it is made up/)).toBeNull();
  });

  it('tells a viewer who can connect a cluster', async () => {
    await show({ clusters: [] });
    expect(screen.queryByRole('button', { name: 'Connect a cluster' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add a demo cluster' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'Invite a colleague' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Open the setup guide' })).toBeInTheDocument();
    expect(screen.getByText(/An operator or admin of your organization can connect one/)).toBeInTheDocument();
  });
});
