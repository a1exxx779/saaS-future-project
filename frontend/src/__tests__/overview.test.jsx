// The overview answers first: a headline says whether something needs somebody, one button opens the most urgent problem,
// and below are the problems in plain words and one tile per cluster.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import process from 'node:process';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import OverviewPage from '../pages/OverviewPage';
import { listAttention } from '../utils/attention';
import { clusterState, describeFreshness, lastReportAt } from '../utils/clusterState';
import { problemWords } from '../utils/problemWords';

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
const list = (sources) => listAttention({ ...NOTHING, ...sources }, NOW);
const titles = (sources) => list(sources).map((row) => row.title);

describe('listAttention', () => {
  it('makes one row of a failing pod, its incident and its waiting fix', () => {
    const rows = list({ incidents: [incident('1')], openIncidents: 1, fixes: [fix('1')], failingPods: [pod('pod-1')] });
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ title: 'Keeps crashing', term: 'CrashLoopBackOff', clusterId: 'prod', where: 'shop/pod-1 on prod', fixWaiting: true, to: '/incidents?incident=1' });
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
    })).toEqual(['Proposed fix: Raise the memory limit', 'Keeps crashing', 'Stopped reporting', 'Waits for a node to run on']);
  });

  it('lists a failing pod without an incident, but not while some incidents are not at hand', () => {
    expect(titles({ failingPods: [pod('a')] })).toEqual(['Can’t download its image']);
    expect(titles({ failingPods: [pod('a')], incidents: [incident('1')], openIncidents: 200 })).toEqual(['Keeps crashing']);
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
    expect(titles({ clusters: [cluster('prod', 'Critical', { problematic_pods_count: 1 })], failingPods: [pod('a')] })).toEqual(['Can’t download its image']);
  });

  it('gives a cluster a row when no new report arrived here for long, also when it was healthy', () => {
    expect(titles({ clusters: [cluster('ok', 'Healthy', { last_checked_at: report(290) })] })).toEqual([]);
    expect(titles({ clusters: [cluster('old', 'Healthy', { last_checked_at: report(310) })] })).toEqual(['No recent report']);
    expect(titles({ clusters: [cluster('demo', 'Healthy', { last_checked_at: report(9000), is_mock: true })] })).toEqual([]);
  });
});

describe('problemWords', () => {
  it('says it in plain words with the Kubernetes term beside them, and keeps a status it does not know', () => {
    expect(problemWords('OOMKilled')).toEqual({ title: 'Ran out of memory', term: 'OOMKilled' });
    expect(problemWords('JobFailed')).toEqual({ title: 'Job failed' });
    expect(problemWords('KubeNodeUnreachable')).toEqual({ title: 'KubeNodeUnreachable' });
    expect(problemWords('constructor')).toEqual({ title: 'constructor' });
  });

  it('has words for every state the agent reports a pod in', () => {
    const agent = readFileSync(resolve(process.cwd(), '../backend/app/agent/push_agent.py'), 'utf8');
    const waiting = /if reason in \[("CrashLoopBackOff".*?)\]:/.exec(agent)[1].match(/\w+/g);
    const starting = /_STARTING_FAILURES = \((.*?)\)/.exec(agent)[1].match(/\w+/g);
    const own = [...agent.matchAll(/^ {16,20}"status": "(\w+)",$/gm)].map(([, status]) => status);
    expect(waiting).toHaveLength(9);
    expect(starting).toHaveLength(3);
    expect(own).toEqual(expect.arrayContaining(['Terminating', 'Pending', 'NotReady']));
    for (const status of [...waiting, ...starting, ...own]) expect(problemWords(status).term).toBe(status);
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
    expect(describeFreshness([cluster('demo', 'Healthy', { is_mock: true })], NOW)).toBe('Demo data only: none of these clusters is real.');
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
    const on = { onRetry: vi.fn(), setSelectedCluster: vi.fn(), onConnectCluster: vi.fn(), onAddDemo: vi.fn(async () => {}), onOpenDocs: vi.fn() };
    const clusters = props.clusters || [cluster('prod')];
    render(
      <MemoryRouter>
        <OverviewPage user={{ email: 'me@example.com', role: 'viewer' }} filteredClusters={clusters} searchQuery="" loadedAt={NOW} loadError="" {...on} {...props} clusters={clusters} />
      </MemoryRouter>,
    );
    await act(() => vi.advanceTimersByTimeAsync(10));
    return on;
  };
  const headline = () => document.getElementById('attention-title').textContent;
  const attention = () => within(document.querySelector('[aria-labelledby="attention-title"]'));
  const main = () => document.querySelectorAll('.btn-primary');
  const tiles = () => within(screen.getByRole('region', { name: 'Clusters' })).getAllByRole('button').map((tile) => tile.textContent);

  it('answers first, then lists the problems, then the clusters', async () => {
    answers = { ...answers, incidents: [incident('1', { assigned_to: 'me@example.com' })], open: 1, fixes: [fix('1')], pods: [pod('pod-1')] };
    await show({ clusters: [cluster('prod', 'Critical', { problematic_pods_count: 1 })] });
    expect(screen.getAllByRole('heading').map((h) => h.textContent)).toEqual(['1 problem needs you', 'Clusters']);
    expect(attention().getByText(/^On prod\./)).toHaveTextContent('On prod. 1 fix waits for approval');
    expect(attention().getByRole('link', { name: '1 fix waits for approval' })).toHaveAttribute('href', '/approvals');
    expect(attention().getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'CriticalKeeps crashing CrashLoopBackOffshop/pod-1 on prodOpen for 2 hYoursReview the fix',
    ]);
    expect(attention().getByRole('link', { name: 'Keeps crashing' })).toHaveAttribute('href', '/incidents?incident=1');
    expect(attention().getByRole('link', { name: 'Review the fix' })).toHaveAttribute('href', '/approvals');
  });

  it('has one main button, which opens the most urgent problem', async () => {
    answers = { ...answers, incidents: [incident('w', { severity: 'WARNING', issue_type: 'Pending' }), incident('c')], open: 2 };
    await show({ clusters: [cluster('prod'), cluster('b'), cluster('c')] });
    expect(headline()).toBe('2 problems need you');
    expect(attention().getByText('On prod. The other 2 are healthy.')).toBeInTheDocument();
    expect(main()).toHaveLength(1);
    expect(main()[0]).toHaveTextContent('Start with the most urgent');
    expect(main()[0]).toHaveAccessibleName('Start with the most urgent: Keeps crashing, shop/pod-c on prod');
    expect(main()[0]).toHaveAttribute('href', '/incidents?incident=c');
  });

  it('counts only what is a problem: a fix without one waits for approval', async () => {
    answers = { ...answers, fixes: [fix('1'), fix('2')] };
    await show();
    expect(headline()).toBe('2 fixes wait for approval');
    expect(main()[0]).toHaveTextContent('Review the fixes');
    expect(main()[0]).toHaveAttribute('href', '/approvals');
    cleanup();
    answers = { ...answers, incidents: [incident('9')], open: 1 };
    await show();
    expect(headline()).toBe('1 problem needs you');
    expect(attention().getByRole('link', { name: '2 fixes wait for approval' })).toBeInTheDocument();
  });

  it('doesn’t call the other clusters healthy when one of them only has a fix waiting', async () => {
    answers = { ...answers, incidents: [incident('1')], open: 1, pods: [pod('pod-x', { cluster_id: 'b' })], fixes: [fix('x', { cluster_id: 'b' })] };
    await show({ clusters: [cluster('prod'), cluster('b', 'Warning', { problematic_pods_count: 1 })] });
    expect(headline()).toBe('1 problem needs you');
    expect(attention().getByText(/^On prod\./)).toHaveTextContent('On prod. 1 fix waits for approval');
  });

  it('says "at least" when more is failing than was loaded or has an incident', async () => {
    answers = { ...answers, pods: [pod('a'), pod('b')], podsTotal: 60 };
    await show();
    expect(headline()).toBe('At least 2 problems need you');
  });

  it('says which clusters have no recent report, instead of that nothing is wrong', async () => {
    const gone = cluster('gone', 'Offline', { last_checked_at: report(3600) });
    await show({ clusters: [cluster('ok'), waitingCluster('new')] });
    expect(headline()).toBe('new hasn’t reported yet');
    expect(tiles()).toEqual(['newNo report yet', 'okHealthy']);
    cleanup();
    await show({ clusters: [cluster('ok'), waitingCluster('new'), gone] });
    expect(headline()).toBe('2 clusters aren’t reporting');
    expect(attention().getByText(/^new and gone\./)).toHaveTextContent('Until they report, new problems in them aren’t known.');
    cleanup();
    // The server's word that it went silent didn't arrive: the live updates stopped.
    const { setSelectedCluster } = await show({ clusters: [cluster('ok'), cluster('old', 'Healthy', { last_checked_at: report(600) })] });
    expect(headline()).toBe('old hasn’t reported recently');
    expect(tiles()).toEqual(['oldNo recent reportLast report 10 min ago', 'okHealthy']);
    fireEvent.click(main()[0]);
    expect(setSelectedCluster).toHaveBeenCalledWith(expect.objectContaining({ name: 'old' }));
  });

  it('stops saying that nothing is wrong when no report comes any more', async () => {
    await show();
    expect(headline()).toBe('Nothing needs you now');
    await act(() => vi.advanceTimersByTimeAsync(5 * 60_000));
    expect(headline()).toBe('prod hasn’t reported recently');
  });

  it('gives a cluster the colour of its worst problem, also when only an open incident says so', async () => {
    answers = { ...answers, incidents: [incident('1', { issue_type: 'KubeNodeUnreachable' })], open: 1 };
    await show({ clusters: [
      cluster('ok'), cluster('prod'), cluster('slow', 'Warning', { problematic_pods_count: 2 }),
      cluster('crash', 'Warning', { problematic_pods_count: 1, critical_pods_count: 1 }),
    ] });
    expect(tiles()).toEqual(['prodCritical1 problem', 'crashCritical1 problem', 'slowWarning1 problem', 'okHealthy']);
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
    expect(headline()).toBe('Nothing needs you now'); // at once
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
    expect(headline()).toBe('Checking your clusters');
    expect(attention().getByRole('status')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Clusters' })).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(tiles()).toEqual(['prodHealthy']);
    expect(attention().getByRole('status')).toBeInTheDocument();
    await act(async () => { answer(json({ approvals: [] })); });
    expect(headline()).toBe('Nothing needs you now');
  });

  it('says that nothing is wrong only when everything loaded and every cluster is healthy', async () => {
    await show();
    expect(headline()).toBe('Nothing needs you now');
    expect(attention().getByText('Nothing is failing, no incident is open and no fix waits for approval.')).toBeInTheDocument();
    expect(screen.getByText('prod reported in the last minute.')).toBeInTheDocument();
    expect(main()).toHaveLength(0);
    cleanup();
    await show({ clusters: [cluster('a'), cluster('b')] });
    expect(attention().getByText('All 2 clusters are healthy.')).toBeInTheDocument();
  });

  it('does not say that nothing is wrong when a list could not be loaded', async () => {
    answers.incidents = null;
    await show();
    expect(attention().getByRole('alert')).toHaveTextContent('Couldn’t load the open incidents: Database is busy');
    expect(headline()).toBe('Can’t tell if something needs you');
    answers.incidents = [];
    fireEvent.click(attention().getByRole('button', { name: 'Try again' }));
    await act(() => vi.advanceTimersByTimeAsync(10));
    expect(headline()).toBe('Nothing needs you now');
  });

  it('keeps what it knew when a refresh fails', async () => {
    answers = { ...answers, incidents: [incident('1')], open: 1 };
    await show();
    answers.incidents = null;
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(attention().getByRole('alert')).toBeInTheDocument();
    expect(headline()).toBe('At least 1 problem needs you');
    expect(attention().queryByText(/healthy/)).toBeNull();
    expect(attention().getByRole('link', { name: 'Keeps crashing' })).toBeInTheDocument();
  });

  it('shows the most urgent of many, and says so', async () => {
    answers = { ...answers, incidents: Array.from({ length: 30 }, (_, i) => incident(String(i))), open: 30 };
    await show();
    expect(headline()).toBe('30 problems need you');
    expect(attention().getAllByRole('link', { name: 'Keeps crashing' })).toHaveLength(8);
    expect(attention().getByText(/The 8 most urgent of 30\./)).toBeInTheDocument();
    expect(attention().getByRole('link', { name: 'all incidents' })).toHaveAttribute('href', '/incidents');
    cleanup();
    answers.open = 130; // more than were loaded
    await show();
    expect(headline()).toBe('130 problems need you');
    expect(attention().getByText(/The 8 most urgent of 130\./)).toBeInTheDocument();
  });

  it('opens a silent cluster from its row', async () => {
    const gone = cluster('gone', 'Offline', { last_checked_at: report(300) });
    const { setSelectedCluster } = await show({ clusters: [gone] });
    expect(headline()).toBe('gone stopped reporting');
    expect(attention().getByText('Last report 5 min ago')).toBeInTheDocument();
    fireEvent.click(attention().getByRole('button', { name: 'Stopped reporting' }));
    expect(setSelectedCluster).toHaveBeenCalledWith(gone);
  });

  it('narrows everything to the search', async () => {
    answers = { ...answers, fixes: [fix('1')] };
    await show({ searchQuery: 'web', filteredClusters: [] });
    expect(vi.mocked(apiFetch).mock.calls.some(([url]) => url === '/api/v1/incidents?status=ACTIVE&q=web&limit=100')).toBe(true);
    expect(headline()).toBe('Nothing here matches “web”');
    expect(screen.getByText('No cluster matches “web”.')).toBeInTheDocument();
    cleanup();
    await show({ searchQuery: 'pod-1' });
    expect(headline()).toBe('1 fix waits for approval');
    expect(attention().getByText('Only what matches “pod-1”.')).toBeInTheDocument();
  });

  it('lists the clusters worst first, and links to the rest', async () => {
    const { setSelectedCluster } = await show({
      clusters: [...Array.from({ length: 13 }, (_, i) => cluster(`ok-${i}`)), waitingCluster('new'), cluster('bad', 'Critical', { problematic_pods_count: 4 })],
    });
    const cards = within(screen.getByRole('region', { name: 'Clusters' })).getAllByRole('button');
    expect(cards).toHaveLength(12);
    expect(cards[0]).toHaveTextContent('badCritical1 problem');
    expect(cards[1]).toHaveTextContent('newNo report yet');
    expect(screen.getByRole('link', { name: 'All 15 clusters' })).toHaveAttribute('href', '/clusters');
    fireEvent.click(cards[0]);
    expect(setSelectedCluster).toHaveBeenCalledWith(expect.objectContaining({ name: 'bad' }));
  });

  it('shows no figures before the clusters are loaded, and says why when they can’t be', async () => {
    await show({ clusters: [], loadedAt: null });
    expect(screen.getByRole('status')).toHaveTextContent('Loading the clusters…');
    expect(headline()).toBe('Checking your clusters');
    expect(screen.queryByRole('region', { name: 'Clusters' })).toBeNull();
  });

  it('dates what it still shows when the clusters can’t be refreshed', async () => {
    const { onRetry } = await show({ loadError: "the server can't be reached." });
    expect(screen.getByRole('alert')).toHaveTextContent(`What is shown is from ${new Date(NOW).toLocaleTimeString()}.`);
    expect(headline()).toBe('Can’t tell if something needs you');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(onRetry).toHaveBeenCalled();
  });

  it('offers to connect a cluster to those who may, instead of empty panels', async () => {
    const { onConnectCluster } = await show({ clusters: [], user: { email: 'o@example.com', role: 'Operator' } });
    expect(screen.queryByRole('region', { name: 'Clusters' })).toBeNull();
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
