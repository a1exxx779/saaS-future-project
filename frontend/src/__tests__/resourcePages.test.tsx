// The Namespaces and Resources pages (UI item 10), on the same table as the other fleet pages.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal<object>()), apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import type { FleetCluster } from '../hooks/useClusters';
import NamespacesPage from '../pages/NamespacesPage';
import ResourcesPage from '../pages/ResourcesPage';
import { formatCores } from '../utils/usage';
import { changeKind, sortChanges } from '../utils/workloadChanges';
import type { WorkloadChange } from '../types/api';

const now = () => new Date().toISOString();
const cluster = (id: string, over: object = {}) => ({
  cluster_id: id, name: id, provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 3, ready_nodes: 3, total_pods: 18, problematic_pods_count: 0,
  last_checked_at: now(), ...over,
}) as unknown as FleetCluster;
const EAST = cluster('east');
const SILENT = cluster('silent', { overall_status: 'Offline', total_pods: 40, last_checked_at: new Date(Date.now() - 3 * 3600_000).toISOString() });
const NEW = cluster('new', { total_nodes: 0, ready_nodes: 0, total_pods: 0, last_checked_at: 'Waiting for the first report' });

const ns = (cluster_id: string, namespace: string, over: object = {}) => ({
  cluster_id, cluster_name: cluster_id, namespace, pod_count: 4, cpu_request_cores: 2, memory_request_mb: 4096, cpu_usage_cores: 1, memory_usage_mb: 1536,
  pods_without_requests: 0, ...over,
});
const change = (id: string, over: object = {}): WorkloadChange => ({
  id, pod_name: 'checkout', namespace: 'pay', change_type: 'deployment_revision', previous_value: 'rev 4', new_value: 'rev 5',
  diff: 'deployment_revision: rev 4 -> rev 5', ts: '2026-12-24T12:00:00Z', ...over,
});

type Answers = Record<string, object | (() => Response | Promise<Response>)>;
const server = (answers: Answers) => vi.mocked(apiFetch).mockImplementation(async (input) => {
  const key = Object.keys(answers).find((k) => String(input).startsWith(k));
  const answer = key ? answers[key] : { total: 0, items: [], changes: [] };
  return typeof answer === 'function' ? answer() : new Response(JSON.stringify(answer));
});
const asked = () => String(vi.mocked(apiFetch).mock.lastCall?.[0]);
const table = (name: string) => within(screen.getByRole('region', { name }));
const rows = (name: string) => table(name).getAllByRole('row').slice(1).map((r) => within(r).getAllByRole('cell').map((c) => c.textContent));

beforeEach(() => vi.clearAllMocks());

describe('Namespaces', () => {
  const props = { clusters: [EAST, SILENT], searchQuery: '', setSearchQuery: vi.fn(), setSelectedCluster: vi.fn() };
  const list = (...items: object[]) => server({ '/api/v1/fleet/namespaces': { total: items.length, items } });

  it('shows what each uses and requests, and tells the same name in two clusters apart', async () => {
    list(ns('east', 'default'), ns('silent', 'default', { cpu_usage_cores: 0, cpu_request_cores: 0, memory_usage_mb: null, pods_without_requests: 4 }));
    render(<NamespacesPage {...props} />);
    await screen.findByText('2 in total');
    expect(rows('Namespaces')).toEqual([
      ['default', 'east', '1 core', '1.5 GiB'],
      ['default', 'silentLast report 3 h ago', '0 cores', 'Not measured'],
    ]);
    const bars = () => screen.getByRole('table').querySelectorAll('.zq-bar').length;
    expect(bars()).toBe(0); // nothing says what they are measured against
    fireEvent.click(screen.getByRole('button', { name: 'Show all details' }));
    expect(bars()).toBe(2);
    expect(rows('Namespaces')).toEqual([
      ['default', 'east', '4', '1 core', '2 cores', '1.5 GiB', '4 GiB'],
      ['default', 'silentLast report 3 h ago', '44 without requests', '0 cores', 'None', 'Not measured', '4 GiB'],
    ]);
  });

  it('mutes the figures of a cluster that stopped reporting', async () => {
    list(ns('east', 'shop'), ns('silent', 'old'));
    render(<NamespacesPage {...props} />);
    const cell = async (name: string) => within((await screen.findByRole('cell', { name })).closest('tr')!).getByText('1 core');
    expect(await cell('old')).toHaveClass('zq-inc-muted');
    expect(await cell('shop')).not.toHaveClass('zq-inc-muted');
  });

  it('asks the server to sort and search all of them, and has no states to choose', async () => {
    list(ns('east', 'shop'));
    const { rerender } = render(<NamespacesPage {...props} />);
    await screen.findByText('shop');
    expect(asked()).toBe('/api/v1/fleet/namespaces?sort=namespace&order=asc&limit=50');
    expect(screen.queryByRole('group', { name: 'State' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'CPU used' }));
    await waitFor(() => expect(asked()).toBe('/api/v1/fleet/namespaces?sort=cpu&order=desc&limit=50'));
    rerender(<NamespacesPage {...props} searchQuery="shop" />);
    await waitFor(() => expect(asked()).toBe('/api/v1/fleet/namespaces?q=shop&sort=cpu&order=desc&limit=50'));
    fireEvent.click(await screen.findByRole('button', { name: 'Clear the search' }));
    expect(props.setSearchQuery).toHaveBeenCalledWith('');
    fireEvent.click(screen.getByRole('button', { name: 'Open east' }));
    expect(props.setSelectedCluster).toHaveBeenCalledWith(EAST);
  });

  it('says why there are none', async () => {
    const { rerender } = render(<NamespacesPage {...props} clusters={[]} />);
    expect(await screen.findByText('No cluster is connected yet.')).toBeInTheDocument();
    list();
    rerender(<NamespacesPage {...props} />);
    expect(await screen.findByText(/No namespaces yet/)).toBeInTheDocument();
  });
});

describe('Resources', () => {
  const props = { clusters: [EAST, SILENT, NEW], loaded: true, loadError: '', onRetry: vi.fn(), setSelectedCluster: vi.fn() };
  const CHANGES = 'Recent changes to workloads';
  const SIZES = 'Nodes and pods per cluster';

  it('lists the nodes and pods of each cluster, never a figure for one that has not reported', async () => {
    server({});
    render(<ResourcesPage {...props} />);
    await screen.findByText(/No changes recorded for east yet/);
    expect(rows(SIZES)).toEqual([['silentLast report 3 h ago', '3 of 3', '40'], ['east', '3 of 3', '18'], ['new', 'Not known', 'Not known']]);
    expect(table(SIZES).getByText('40')).toHaveClass('zq-inc-muted');
    fireEvent.click(table(SIZES).getByRole('button', { name: 'Cluster' }));
    expect(rows(SIZES).map((r) => r[0])).toEqual(['east', 'new', 'silentLast report 3 h ago']);
    fireEvent.click(table(SIZES).getByRole('button', { name: 'Open east' }));
    expect(props.setSelectedCluster).toHaveBeenCalledWith(EAST);
  });

  it('says that the clusters could not be loaded', async () => {
    server({});
    render(<ResourcesPage {...props} clusters={[]} loaded={false} loadError="Busy" />);
    expect(table(SIZES).getByRole('alert')).toHaveTextContent('Couldn’t load the clusters: Busy');
    fireEvent.click(table(SIZES).getByRole('button', { name: 'Try again' }));
    expect(props.onRetry).toHaveBeenCalled();
    expect(screen.getAllByRole('region')).toHaveLength(1); // the failure is said once
    expect(screen.queryByText(/No cluster is connected|CPU use/)).toBeNull();
  });

  it('says what changed in plain words, the latest first', async () => {
    server({ '/api/v1/clusters/east/changes': { changes: [
      change('1'),
      change('2', { change_type: 'configmap_update', previous_value: '', new_value: '', diff: 'configmap/checkout-config', pod_name: 'api', ts: '2026-12-25T12:00:00Z' }),
    ] } });
    render(<ResourcesPage {...props} />);
    await screen.findByText('New rollout');
    expect(rows(CHANGES)[1].slice(0, 3)).toEqual(['checkout', 'pay', 'New rollout']);
    expect(rows(CHANGES)[1]).toHaveLength(4);
    fireEvent.click(table(CHANGES).getByRole('button', { name: 'Show all details' }));
    const time = (ts: string) => new Date(ts).toLocaleString();
    expect(rows(CHANGES)).toEqual([
      ['api', 'pay', 'ConfigMap changed', 'Not recorded', 'configmap/checkout-config', time('2026-12-25T12:00:00Z')],
      ['checkout', 'pay', 'New rollout', 'rev 4', 'rev 5', time('2026-12-24T12:00:00Z')],
    ]);
    fireEvent.click(table(CHANGES).getByRole('button', { name: 'When' }));
    expect(rows(CHANGES).map((r) => r[0])).toEqual(['checkout', 'api']);
  });

  it('never shows a failure as "no changes", nor one cluster’s changes as another’s', async () => {
    let fail = false;
    server({
      '/api/v1/clusters/east/changes': () => (fail ? new Response('{"detail": "Busy"}', { status: 503 }) : new Response(JSON.stringify({ changes: [change('1')] }))),
      '/api/v1/clusters/silent/changes': () => new Response('{"detail": "Not today"}', { status: 500 }),
    });
    render(<ResourcesPage {...props} />);
    await screen.findByText('New rollout');
    fail = true;
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t load the changes: Busy What is shown may be out of date.');
    expect(screen.getByText('New rollout')).toBeInTheDocument();

    fireEvent.change(screen.getByRole('combobox', { name: 'Cluster' }), { target: { value: 'silent' } });
    expect(screen.queryByText('New rollout')).toBeNull();
    expect(await screen.findByText(/Couldn’t load the changes: Not today$/)).toBeInTheDocument();
    expect(screen.queryByText(/No changes recorded/)).toBeNull();
  });

  it('ignores the answer for a cluster that is no longer chosen', async () => {
    let answerEast = (_: Response) => {};
    server({
      '/api/v1/clusters/east/changes': () => new Promise<Response>((resolve) => { answerEast = resolve; }),
      '/api/v1/clusters/silent/changes': { changes: [change('s', { pod_name: 'old-app' })] },
    });
    render(<ResourcesPage {...props} />);
    fireEvent.change(screen.getByRole('combobox', { name: 'Cluster' }), { target: { value: 'silent' } });
    await screen.findByText('old-app');
    await act(async () => answerEast(new Response(JSON.stringify({ changes: [change('e')] }))));
    expect(rows(CHANGES).map((r) => r[0])).toEqual(['old-app']);
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled();
  });

  it('starts with the first cluster that can have changes, and says when it last reported', async () => {
    server({});
    render(<ResourcesPage {...props} clusters={[NEW, cluster('a-demo', { is_mock: true }), SILENT]} />);
    expect(await screen.findByText(/No changes recorded for silent yet/)).toBeInTheDocument();
    expect(table(CHANGES).getByText(/^Last report: 3 h ago\. New images/)).toBeInTheDocument();
    const choice = screen.getByRole('combobox', { name: 'Cluster' });
    expect(within(choice).getAllByRole('option').map((o) => o.textContent)).toEqual(['a-demo', 'new', 'silent']);
    fireEvent.change(choice, { target: { value: 'new' } });
    expect(await screen.findByText(/^new hasn’t reported yet\. New images/)).toBeInTheDocument();
  });

  it('loads the changes again when the cluster reports, and says that a demo cluster has none', async () => {
    server({});
    const { rerender } = render(<ResourcesPage {...props} clusters={[EAST]} />);
    await screen.findByText(/No changes recorded for east yet/);
    const changesAsked = () => vi.mocked(apiFetch).mock.calls.filter(([url]) => String(url).endsWith('/changes')).length;
    const before = changesAsked();
    rerender(<ResourcesPage {...props} clusters={[{ ...EAST, last_checked_at: '2099-01-01 00:00:00 UTC' }]} />);
    await waitFor(() => expect(changesAsked()).toBe(before + 1));
    rerender(<ResourcesPage {...props} clusters={[cluster('demo', { is_mock: true })]} />);
    expect(await screen.findByText(/This is a demo cluster: no agent reports its changes/)).toBeInTheDocument();
  });
});

describe('a change', () => {
  it.each([
    ['image_update', 'New image'], ['spec_template_update', 'Pod settings changed'], ['feature_flag', 'Feature flag'], ['custom', 'Other change'], ['', 'Other change'],
  ])('%s is called "%s"', (change_type, words) => expect(changeKind({ change_type })).toBe(words));

  it('sorts by every column', () => {
    const list = [change('a', { pod_name: 'web-10', change_type: 'image_update', namespace: '' }), change('b', { pod_name: 'web-9', ts: '2026-12-25T00:00:00Z' })];
    const order = (key: string, desc = false) => sortChanges(list, key, desc).map((c) => c.id).join('');
    expect([order('workload'), order('namespace', true), order('kind'), order('when', true), order('unknown')]).toEqual(['ba', 'ba', 'ab', 'ba', 'ab']);
  });
});

it('one core is one core', () => expect([formatCores(1), formatCores(0.5)]).toEqual(['1 core', '0.5 cores']));
