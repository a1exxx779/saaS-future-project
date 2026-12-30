import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Label, Thing } from '../fleet3d/layout';
import type { SceneOptions } from '../fleet3d/scene';
import type { FleetCluster } from '../hooks/useClusters';
import ShowcasePage from '../pages/ShowcasePage';

vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));
vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
vi.mock('../fleet3d/scene', () => ({ createScene: vi.fn() }));

import { apiFetch } from '../api/client';
import { createScene } from '../fleet3d/scene';

const cluster = (id: string, over: Partial<FleetCluster> = {}): FleetCluster => ({
  cluster_id: id, name: id, provider: 'AWS EKS', overall_status: 'Healthy', total_nodes: 2, ready_nodes: 2, total_pods: 6, problematic_pods_count: 0,
  last_checked_at: new Date(Date.now() - 300_000).toISOString().slice(0, 19).replace('T', ' ') + ' UTC', connection_mode: 'agent-push', ...over,
});
const FLEET = [
  cluster('fine'), cluster('shop', { overall_status: 'Warning', problematic_pods_count: 1 }),
  cluster('gone', { overall_status: 'Offline' }), cluster('new', { total_nodes: 0, ready_nodes: 0, total_pods: 0, last_checked_at: 'Waiting for the first report' }),
];
const DETAIL = {
  ...FLEET[1],
  nodes: [{ name: 'node-a', status: 'Ready', role: 'worker', cpu_capacity: '4', memory_capacity: '16Gi' }, { name: 'node-b', status: 'NotReady', role: 'worker' }],
  namespaces: [{ namespace: 'pay', pod_count: 6 }],
  deployments: [{ name: 'checkout', namespace: 'pay', replicas: 3, ready_replicas: 2 }, { name: 'old', namespace: 'pay' }],
  issues: [{ pod_name: 'checkout-6d9f7c8b5-q2w4e', namespace: 'pay', status: 'OOMKilled', restart_count: 1, node_name: 'node-a' }],
};
const json = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));

const scene = { setFleet: vi.fn(), open: vi.fn(), close: vi.fn(), zoom: vi.fn(), turn: vi.fn(), reset: vi.fn(), setCalm: vi.fn(), destroy: vi.fn(), labels: [] as Label[], project: () => [100, 100, 5] };
let options: SceneOptions;
const with3d = () => vi.mocked(createScene).mockImplementation((_canvas, given) => {
  options = given;
  return scene as unknown as ReturnType<typeof createScene>;
});

const show = (props: Partial<Parameters<typeof ShowcasePage>[0]> = {}) => {
  const setSelectedCluster = vi.fn();
  const page = (more = {}) => (
    <MemoryRouter><ShowcasePage filteredClusters={FLEET} clusterCount={FLEET.length} loaded searchQuery="" setSelectedCluster={setSelectedCluster} {...props} {...more} /></MemoryRouter>
  );
  const view = render(page());
  return { setSelectedCluster, again: (more: object) => view.rerender(page(more)), ...view };
};
const button = (name: string | RegExp) => screen.getByRole('button', { name });
const table = (name: RegExp) => within(screen.getByRole('heading', { name }).closest('section') as HTMLElement).getByRole('table');

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  scene.labels = [];
  vi.mocked(createScene).mockReturnValue(null);
  vi.mocked(apiFetch).mockImplementation((url) => json(String(url).endsWith('/new') ? FLEET[3] : { ...DETAIL, name: 'x' }));
});

describe('the 3D page without 3D', () => {
  it('shows the list, says why, and tells the state of each cluster in words', () => {
    show();
    expect(screen.getByText(/This browser can’t draw the 3D view/)).toBeInTheDocument();
    const rows = within(screen.getByRole('table')).getAllByRole('row').slice(1).map((r) => r.textContent);
    expect(rows[0]).toMatch(/^fineHealthy2 of 2605 min ago/);
    expect(rows[1]).toMatch(/^shopWarning2 of 2615 min ago/);
    expect(rows[2]).toMatch(/^goneOffline\d of \d\d+Not known/);
    expect(rows[3]).toMatch(/^newNo report yetNot knownNot knownNot knownNever/);
    expect(screen.getByText(/4 clusters, 3 need a look\./)).toBeInTheDocument();
    expect(screen.getAllByRole('listitem').map((l) => l.textContent)).toEqual(['Healthy 1', 'Warning 1', 'Critical 0', 'No data 2']);
  });

  it('opens a cluster as tables with everything the 3D view shows, and goes back from the keyboard', async () => {
    const { setSelectedCluster } = show();
    button('Open shop').focus();
    fireEvent.click(button('Open shop'));
    expect(screen.getByText('Loading what is in it…')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'shop' })).toHaveFocus();
    await screen.findByRole('heading', { name: 'Failing pods (1)' });
    expect(table(/Failing pods/)).toHaveTextContent('checkout-6d9f7c8b5-q2w4eOOMKilledpaynode-a1');
    expect(table(/Nodes/)).toHaveTextContent('node-bNot readyworkerNot reportedNot reported');
    expect(table(/Namespaces/)).toHaveTextContent('pay61');
    expect(table(/Deployments/)).toHaveTextContent('checkoutpay2 of 31');
    expect(table(/Deployments/)).toHaveTextContent('oldpayNot reported0');
    fireEvent.click(button('Incidents and fixes'));
    expect(setSelectedCluster).toHaveBeenCalledWith(FLEET[1]);
    fireEvent.keyDown(screen.getByRole('heading', { name: 'shop' }), { key: 'Escape' });
    expect(screen.getByRole('heading', { name: 'Your clusters' })).toBeInTheDocument();
  });

  it('says when nothing is known, and when it couldn’t be loaded', async () => {
    show();
    fireEvent.click(button('Open new'));
    expect(await screen.findByText('Nothing is known about it until its agent reports.')).toBeInTheDocument();
    fireEvent.click(button('All clusters'));
    vi.mocked(apiFetch).mockImplementation(() => json({ detail: 'The server is busy.' }, 503));
    fireEvent.click(button('Open gone'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t load what is in it: The server is busy.');
    expect(screen.getByText(/It stopped reporting\. What is shown is from its last report\./)).toBeInTheDocument();
    vi.mocked(apiFetch).mockImplementation(() => json({ ...FLEET[2], nodes: [], namespaces: [] }));
    fireEvent.click(button('Try again'));
    expect(await screen.findByText('Its last report holds no nodes or namespaces.')).toBeInTheDocument();
  });

  it('goes through the clusters with a problem, the worst first', async () => {
    show({ filteredClusters: [...FLEET, cluster('worst', { overall_status: 'Critical', problematic_pods_count: 5 })] });
    for (const name of ['worst', 'shop', 'gone', 'new', 'worst']) {
      fireEvent.click(button('Next problem'));
      expect(await screen.findByRole('heading', { name })).toBeInTheDocument();
    }
  });

  it('closes a cluster the search hides, and has words for an empty page', () => {
    const { again } = show();
    fireEvent.click(button('Open shop'));
    again({ filteredClusters: [FLEET[0]], searchQuery: 'fine' });
    expect(screen.getByRole('heading', { name: 'Your clusters' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Next problem' })).toBeNull();
    again({ filteredClusters: [], searchQuery: ' xyz ' });
    expect(screen.getByText('No cluster matches “xyz”.')).toBeInTheDocument();
    again({ filteredClusters: [], clusterCount: 0 });
    expect(screen.getByRole('link', { name: 'Overview' })).toHaveAttribute('href', '/');
    again({ filteredClusters: [], clusterCount: 0, loaded: false });
    expect(screen.getByRole('status')).toHaveTextContent('Loading the clusters…');
  });
});

describe('the 3D page in 3D', () => {
  beforeEach(() => { with3d(); });

  it('gives the scene the clusters, opens the one clicked and closes it again', async () => {
    show();
    expect(scene.setFleet).toHaveBeenLastCalledWith([expect.objectContaining({ id: 'fine' }), expect.objectContaining({ id: 'shop', note: '1 failing' }), expect.anything(), expect.anything()]);
    expect(screen.queryByRole('table')).toBeNull();
    act(() => options.onPick({ kind: 'cluster', cluster: { id: 'shop' } } as unknown as Thing));
    await waitFor(() => expect(scene.open).toHaveBeenCalledWith('shop', expect.objectContaining({ failing: [expect.objectContaining({ node: 'node-a' })] })));
    expect(button('Incidents and fixes')).toBeInTheDocument();
    fireEvent.click(button('All clusters'));
    expect(scene.close).toHaveBeenCalled();
  });

  it('says how many pods a block stands for in a very large cluster', async () => {
    vi.mocked(apiFetch).mockImplementation(() => json({ ...DETAIL, namespaces: [{ namespace: 'pay', pod_count: 12_500 }] }));
    show();
    act(() => options.onPick({ kind: 'cluster', cluster: { id: 'shop' } } as unknown as Thing));
    expect(await screen.findByText('It is so large that each block stands for about 3 pods.')).toBeInTheDocument();
  });

  it('describes what the pointer is on', async () => {
    show();
    const point = (thing: unknown) => act(() => options.onHover(thing as Thing));
    const { clusters } = { clusters: scene.setFleet.mock.lastCall?.[0] };
    point({ kind: 'cluster', cluster: clusters[2] });
    expect(screen.getByText('It stopped reporting. What is shown is from its last report.')).toBeInTheDocument();
    point({ kind: 'cluster', cluster: { ...clusters[0], note: '1 node not ready' } });
    expect(screen.getByText('1 node not ready.')).toBeInTheDocument();
    act(() => options.onPick({ kind: 'cluster', cluster: { id: 'shop' } } as unknown as Thing));
    await waitFor(() => expect(scene.open).toHaveBeenCalled());
    const [, contents] = scene.open.mock.lastCall as [string, { nodes: object[]; namespaces: { workloads: { name: string; failing: object[] }[] }[] }];
    point({ kind: 'node', node: contents.nodes[0] });
    expect(screen.getByText('Failing pods on it').parentElement).toHaveTextContent('1');
    expect(screen.getByText(/OOMKilled, 1 restart/)).toBeInTheDocument();
    point({ kind: 'namespace', namespace: contents.namespaces[0] });
    expect(screen.getByText('2 deployments')).toBeInTheDocument();
    const [checkout] = contents.namespaces[0].workloads;
    point({ kind: 'workload', workload: checkout, namespace: 'pay' });
    expect(screen.getByText('2 of 3')).toBeInTheDocument();
    expect(screen.getByText(/on node-a/)).toBeInTheDocument();
    const many = Array.from({ length: 6 }, (_, i) => ({ name: `p${i}`, status: 'Error', restarts: 2, node: null }));
    point({ kind: 'workload', workload: { name: '', pods: 9, ready: null, wanted: null, failing: many }, namespace: 'pay' });
    expect(screen.getByText('Other pods')).toBeInTheDocument();
    expect(screen.getByText(/And 2 more/)).toBeInTheDocument();
    point(null);
    expect(screen.getByText('Point at a tower, a namespace or a node, or tap it.')).toBeInTheDocument();
  });

  it('has buttons for the camera, and remembers the list when it is chosen', () => {
    const { unmount } = show();
    fireEvent.click(button('Turn left'));
    fireEvent.click(button('Turn right'));
    fireEvent.click(button('Zoom in'));
    fireEvent.click(button('Zoom out'));
    fireEvent.click(button('Reset view'));
    expect(scene.turn.mock.calls).toEqual([[-0.4], [0.4]]);
    expect(scene.zoom.mock.calls).toEqual([[0.75], [1.33]]);
    expect(scene.reset).toHaveBeenCalledTimes(1);
    fireEvent.click(button('List'));
    expect(scene.destroy).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('table')).toBeInTheDocument();
    unmount();
    show();
    expect(button('List')).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(button('3D'));
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('shows the list when the browser takes the graphics away, and starts again on request', () => {
    show();
    act(() => options.onLost());
    expect(screen.getByText(/The browser stopped drawing the 3D view/)).toBeInTheDocument();
    fireEvent.click(button('3D'));
    expect(createScene).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('writes names as text, the most important first, never one over another', () => {
    const { container } = show();
    const label = (text: string, tone: Label['tone'], rank: number): Label => ({ text, note: 'n', tone, marked: rank === 0, x: 0, y: 0, z: 0, rank });
    scene.labels = [label('second', '', 1), label('<b>first</b>', 'critical', 0)];
    const layer = container.querySelector('.zq-map-labels') as HTMLElement;
    Object.defineProperties(layer, { clientWidth: { value: 1000 }, clientHeight: { value: 600 } });
    const names = () => [...layer.children].filter((e) => (e as HTMLElement).style.visibility === 'visible').map((e) => e.textContent);
    options.onDraw();
    expect(names()).toEqual(['<b>first</b>n']); // both belong at the same place
    scene.labels = [label('second', '', 1)];
    options.onDraw();
    expect(names()).toEqual(['secondn']);
    expect(layer.querySelector('b b')).toBeNull();
  });
});
