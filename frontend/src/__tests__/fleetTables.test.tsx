// The Nodes and Pods pages (UI item 10): the server sorts and filters the whole fleet; the pages only ask.
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal<object>()), apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import type { FleetCluster } from '../hooks/useClusters';
import NodesPage from '../pages/NodesPage';
import PodsPage from '../pages/PodsPage';
import { formatMemory } from '../utils/usage';

const cluster = (id: string, overall_status = 'Healthy', last_checked_at = new Date().toISOString()) => ({
  cluster_id: id, name: id, provider: 'AWS EKS', overall_status, total_nodes: 1, ready_nodes: 1, total_pods: 1, problematic_pods_count: 0, last_checked_at,
}) as unknown as FleetCluster;
const FLEET = [cluster('east'), cluster('silent', 'Offline', new Date(Date.now() - 3 * 3600_000).toISOString())];
const node = (name: string, over: object = {}) => ({
  cluster_id: 'east', cluster_name: 'east', name, status: 'Ready', state: 'ready', role: 'worker', kubelet_version: 'v1.31.2',
  cpu_capacity: '4', memory_capacity: '16Gi', cpu_cores: 4, memory_mb: 16384, ...over,
});
const pod = (name: string, over: object = {}) => ({
  cluster_id: 'east', cluster_name: 'east', namespace: 'shop', pod_name: name, status: 'CrashLoopBackOff', state: 'critical',
  last_reason: 'OOMKilled', restart_count: 7, node_name: 'node-1', ...over,
});

const props = { clusters: FLEET, searchQuery: '', setSearchQuery: vi.fn(), setSelectedCluster: vi.fn() };
const asked = () => String(vi.mocked(apiFetch).mock.lastCall?.[0]);
const answer = (items: object[], counts: object, total = items.length) =>
  vi.mocked(apiFetch).mockImplementation(async () => new Response(JSON.stringify({ total, items, counts })));
const cells = async (name: string) =>
  within((await screen.findByRole('cell', { name })).closest('tr')!).getAllByRole('cell').map((c) => c.textContent);

const all = () => fireEvent.click(screen.getByRole('button', { name: 'Show all details' }));

beforeEach(() => vi.clearAllMocks());

describe('Nodes', () => {
  const COUNTS = { not_ready: 1, ready: 1, offline: 1 };
  const NODES = [
    node('bad', { status: 'NotReady', state: 'not_ready', cpu_cores: null, memory_mb: null, kubelet_version: '' }),
    node('gone', { cluster_id: 'silent', cluster_name: 'silent', state: 'offline' }),
    node('good', { cpu_cores: 3.92, memory_mb: 64300 }),
  ];

  it('shows the size as people read it, and says what was not reported', async () => {
    answer(NODES, COUNTS);
    render(<NodesPage {...props} />);
    expect(await cells('good')).toEqual(['good', 'Ready', 'east', 'worker']);
    all();
    expect(await cells('good')).toEqual(['good', 'Ready', 'east', 'worker', 'v1.31.2', '3.92', '62.8 GiB']);
    expect(await cells('bad')).toEqual(['bad', 'Not ready', 'east', 'worker', 'Not reported', 'Not reported', 'Not reported']);
  });

  it('never calls a node ready whose cluster stopped reporting', async () => {
    answer(NODES, COUNTS);
    render(<NodesPage {...props} />);
    expect((await cells('gone')).slice(1, 3)).toEqual(['Not knownReady in the last report', 'silentLast report 3 h ago']);
  });

  it('asks the server to sort and filter all nodes, from the first page', async () => {
    answer(NODES, COUNTS, 120);
    render(<NodesPage {...props} />);
    await screen.findByText('good');
    expect(asked()).toBe('/api/v1/fleet/nodes?sort=state&order=asc&limit=50');
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(asked()).toMatch(/offset=50$/));
    all();
    expect(asked()).toMatch(/offset=50$/); // the same page, with more columns
    fireEvent.click(screen.getByRole('button', { name: 'Memory' }));
    await waitFor(() => expect(asked()).toBe('/api/v1/fleet/nodes?sort=memory&order=desc&limit=50'));
    fireEvent.click(screen.getByRole('button', { name: 'Memory' }));
    await waitFor(() => expect(asked()).toBe('/api/v1/fleet/nodes?sort=memory&order=asc&limit=50'));
    fireEvent.click(screen.getByRole('button', { name: 'Not ready 1' }));
    await waitFor(() => expect(asked()).toBe('/api/v1/fleet/nodes?state=not_ready&sort=memory&order=asc&limit=50'));
    expect(screen.getByRole('columnheader', { name: 'Memory' })).toHaveAttribute('aria-sort', 'ascending');
  });

  it('uses the search of the header, which can be cleared here', async () => {
    answer([], { not_ready: 0, ready: 0, offline: 0 });
    render(<NodesPage {...props} searchQuery=" zone-b " />);
    expect(await screen.findByText('No nodes match “zone-b”.')).toBeInTheDocument();
    expect(asked()).toContain('q=zone-b&');
    fireEvent.click(screen.getByRole('button', { name: 'Clear the search' }));
    expect(props.setSearchQuery).toHaveBeenCalledWith('');
    expect(screen.queryByRole('button', { name: 'Ready 0' })).toBeNull();
    all();
    fireEvent.click(screen.getByRole('button', { name: 'Ready 0' }));
    expect(await screen.findByText('No nodes in this state.')).toBeInTheDocument();
  });

  it('opens the cluster of a node', async () => {
    answer(NODES, COUNTS);
    render(<NodesPage {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Open silent' }));
    expect(props.setSelectedCluster).toHaveBeenCalledWith(FLEET[1]);
  });
});

describe('Failing pods', () => {
  const COUNTS = { critical: 1, warning: 0, offline: 1 };

  it('says what each reported, and copies the command that describes it', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    answer([pod('api-1'), pod('new-1', { status: 'Pending', state: 'warning', last_reason: null, node_name: null, restart_count: 0 })], COUNTS);
    render(<PodsPage {...props} />);
    expect(await cells('api-1')).toEqual(['api-1', 'CriticalKeeps crashingCrashLoopBackOff, OOMKilled', 'east', 'shop']);
    all();
    expect(await cells('api-1')).toEqual(['api-1', 'CriticalKeeps crashingCrashLoopBackOff, OOMKilled', 'east', 'shop', 'node-1', '7', ' kubectl describe']);
    expect((await cells('new-1')).slice(1, 6)).toEqual(['WarningWaits for a node to run onPending', 'east', 'shop', 'Not known', '0']);
    fireEvent.click(screen.getByRole('button', { name: 'kubectl describe: copy the command for api-1' }));
    expect(writeText).toHaveBeenCalledWith('kubectl describe pod api-1 -n shop');
    expect(await screen.findByText('Copied')).toBeInTheDocument();
  });

  it('says when the browser refuses to copy', async () => {
    Object.assign(navigator, { clipboard: { writeText: vi.fn().mockRejectedValue(new Error('denied')) } });
    answer([pod('api-1')], COUNTS);
    render(<PodsPage {...props} />);
    all();
    fireEvent.click(await screen.findByRole('button', { name: /copy the command/ }));
    expect(await screen.findByText('Couldn’t copy')).toBeInTheDocument();
  });

  it('shows a silent cluster as such, not as a pod to describe', async () => {
    const silent = { cluster_id: 'silent', cluster_name: 'silent', namespace: 'zelqora-agent', pod_name: 'outbound-daemon', state: 'offline', last_reason: null, restart_count: 0 };
    answer([pod('', { ...silent, status: 'Offline' }), pod('', { ...silent, status: 'HeartbeatLost' }), pod('', { ...silent, pod_name: 'k8s-api-server', status: 'Unreachable' })], COUNTS);
    render(<PodsPage {...props} />);
    all();
    expect(await cells('The cluster stopped reporting')).toEqual(['The cluster stopped reporting', 'No data', 'silentLast report 3 h ago', '', '', '', '']);
    expect(screen.getByRole('cell', { name: 'The cluster’s report is overdue' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'The cluster can’t be reached' })).toBeInTheDocument();
    expect(screen.queryByText(/outbound-daemon|k8s-api-server/)).toBeNull();
    expect(screen.queryByRole('button', { name: /copy/i })).toBeNull();
  });

  it('finds them by the words it shows', async () => {
    answer([pod('api-1')], COUNTS);
    render(<PodsPage {...props} searchQuery="Keeps crashing" />);
    await screen.findByText('api-1');
    expect(asked()).toBe('/api/v1/fleet/failing-pods?q=Keeps+crashing&q_types=CrashLoopBackOff&sort=state&order=asc&limit=50');
  });

  it('offers no more details while nothing is failing', async () => {
    answer([], { critical: 0, warning: 0, offline: 0 });
    render(<PodsPage {...props} />);
    expect(await screen.findByText(/^Nothing is failing/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Show all details' })).toBeNull();
  });

  it('offers "Cluster offline" only when there is such a cluster', async () => {
    answer([pod('api-1')], { critical: 1, warning: 0, offline: 0 });
    render(<PodsPage {...props} />);
    expect(await screen.findByRole('button', { name: 'All 1' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByRole('button', { name: /Cluster offline/ })).toBeNull();
  });
});

describe('formatMemory', () => {
  it.each([[512, '512 MiB'], [1024, '1 GiB'], [64300, '62.8 GiB'], [2 * 1024 * 1024, '2 TiB'], [5000 * 1024 * 1024, '5000 TiB']])('%s MiB is %s', (mib, text) => {
    expect(formatMemory(mib)).toBe(text);
  });
});
