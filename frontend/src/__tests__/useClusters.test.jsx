// v4 item 16, part C: the fleet state behind every view: loading, the live stream, its reconnects, and add/delete.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';

vi.mock('../utils/audioFx', () => ({
  soundFx: { playOrbitPing: vi.fn(), playClick: vi.fn(), playSuccess: vi.fn(), playHealSweep: vi.fn() },
}));

import { useClusters } from '../hooks/useClusters';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

class FakeEventSource {
  static instances = [];
  constructor(url) {
    this.url = url;
    this.closed = false;
    FakeEventSource.instances.push(this);
  }
  close() { this.closed = true; }
  emit(payload) { this.onmessage?.({ data: typeof payload === 'string' ? payload : JSON.stringify(payload) }); }
  fail() { this.onerror?.(); }
}
const latestStream = () => FakeEventSource.instances[FakeEventSource.instances.length - 1];

const PROD = { cluster_id: 'c-prod', name: 'prod', overall_status: 'Healthy' };
const STAGING = { cluster_id: 'c-staging', name: 'staging', overall_status: 'Warning' };

let server;
function serve(routes) {
  server = vi.fn(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${url}`;
    const handler = routes[key] ?? routes[url];
    if (!handler) return json({ detail: `no route for ${key}` }, 500);
    return typeof handler === 'function' ? handler(url, init) : handler.clone();
  });
  vi.stubGlobal('fetch', server);
}
const calls = (method, url) => server.mock.calls.filter(([u, i = {}]) => u === url && (i.method || 'GET') === method);

const renderWithToken = () =>
  renderHook(({ token }) => useClusters(token, vi.fn()), { initialProps: { token: 'session-token' } });

async function mountWithStream(toast = vi.fn()) {
  const hook = renderHook(() => useClusters('session-token', toast));
  await waitFor(() => expect(hook.result.current.clusters).toHaveLength(2));
  await waitFor(() => expect(FakeEventSource.instances).toHaveLength(1));
  return { ...hook, toast };
}

describe('useClusters', () => {
  beforeEach(() => {
    localStorage.clear();
    FakeEventSource.instances = [];
    vi.stubGlobal('EventSource', FakeEventSource);
    serve({
      'GET /api/v1/clusters?limit=500': json([PROD, STAGING]),
      'POST /api/v1/auth/stream-token': json({ stream_token: 'short lived/1' }),
    });
  });
  it('clears the clusters when the session ends, and keeps them when its token is renewed', async () => {
    const { result, rerender } = renderWithToken();
    await waitFor(() => expect(result.current.clusters).toHaveLength(2));

    serve({
      'GET /api/v1/clusters?limit=500': () => json({ detail: 'Authentication required.' }, 401),
      'POST /api/v1/auth/stream-token': json({ stream_token: 's' }),
    });
    rerender({ token: 'renewed-token' });
    await waitFor(() => expect(calls('GET', '/api/v1/clusters?limit=500')).toHaveLength(1));
    expect(result.current.clusters).toHaveLength(2);

    rerender({ token: null });
    expect(result.current.clusters).toEqual([]);
  });

  it("drops an answer that arrives after its session ended", async () => {
    let answer;
    serve({
      'GET /api/v1/clusters?limit=500': (_url, init) =>
        new Headers(init.headers).get('Authorization')
          ? new Promise((resolve) => { answer = () => resolve(json([PROD])); })
          : json({ detail: 'Authentication required.' }, 401),
      'POST /api/v1/auth/stream-token': json({ stream_token: 's' }),
    });
    const { result, rerender } = renderWithToken();
    await waitFor(() => expect(answer).toBeTypeOf('function'));
    rerender({ token: null });
    await act(async () => { answer(); await new Promise((r) => setTimeout(r, 20)); });
    expect(result.current.clusters).toEqual([]);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('loads the fleet and opens the stream with a short-lived stream token, not the session token', async () => {
    const { result } = await mountWithStream();
    expect(result.current.clusters.map((c) => c.name)).toEqual(['prod', 'staging']);
    expect(result.current.loading).toBe(false);
    expect(new Headers(calls('GET', '/api/v1/clusters?limit=500')[0][1].headers).get('Authorization')).toBe('Bearer session-token');
    expect(latestStream().url).toBe('/api/v1/stream/events?token=short%20lived%2F1');
    expect(latestStream().url).not.toContain('session-token');
  });

  it('asks for nothing, and opens no stream, while nobody is signed in', async () => {
    renderHook(() => useClusters(null, vi.fn()));
    await act(async () => {});
    expect(calls('GET', '/api/v1/clusters?limit=500')).toHaveLength(0);
    expect(calls('POST', '/api/v1/auth/stream-token')).toHaveLength(0);
    expect(latestStream()).toBeUndefined();
  });

  it('opens the stream without a token when none can be had', async () => {
    serve({
      'GET /api/v1/clusters?limit=500': json([PROD, STAGING]),
      'POST /api/v1/auth/stream-token': json({ detail: 'nope' }, 403),
    });
    await mountWithStream();
    expect(latestStream().url).toBe('/api/v1/stream/events');
  });

  it('keeps the fleet it has when loading fails', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const { result } = await mountWithStream();
    serve({ 'GET /api/v1/clusters?limit=500': json({ detail: 'down' }, 503) });
    await act(() => result.current.fetchClusters());
    expect(result.current.clusters).toHaveLength(2);
    expect(warn).toHaveBeenCalled();
  });

  it('merges live telemetry into the cluster it is for, and adds a cluster it has not seen', async () => {
    const { result, toast } = await mountWithStream();
    act(() => {
      latestStream().emit({
        event: 'CLUSTER_TELEMETRY_UPDATED',
        cluster_name: 'staging',
        cluster_data: { cluster_id: 'c-staging', overall_status: 'Critical' },
      });
      latestStream().emit({ event: 'CLUSTER_TELEMETRY_UPDATED', cluster_data: { cluster_id: 'c-new', name: 'new' } });
    });
    const staging = result.current.clusters.find((c) => c.cluster_id === 'c-staging');
    expect(staging).toMatchObject({ name: 'staging', overall_status: 'Critical', is_remediating: false });
    expect(result.current.clusters.map((c) => c.cluster_id)).toEqual(['c-prod', 'c-staging', 'c-new']);
    // Every cluster's agent sends one each 15 seconds: a message for each would never stop.
    expect(toast).not.toHaveBeenCalled();
  });

  it('reloads the fleet for an update or a new cluster that carries no data', async () => {
    await mountWithStream();
    const before = calls('GET', '/api/v1/clusters?limit=500').length;
    act(() => {
      latestStream().emit({ event: 'CLUSTER_TELEMETRY_UPDATED' });
      latestStream().emit({ event: 'CLUSTER_CREATED' });
    });
    await waitFor(() => expect(calls('GET', '/api/v1/clusters?limit=500').length).toBe(before + 2));
  });

  it('adds a created cluster once, and removes deleted ones', async () => {
    const { result } = await mountWithStream();
    act(() => {
      latestStream().emit({ event: 'CLUSTER_CREATED', cluster_data: { cluster_id: 'c-new', name: 'new' } });
      latestStream().emit({ event: 'CLUSTER_CREATED', cluster_data: { cluster_id: 'c-new', name: 'new' } });
    });
    expect(result.current.clusters.map((c) => c.cluster_id)).toEqual(['c-prod', 'c-staging', 'c-new']);

    act(() => latestStream().emit({ event: 'CLUSTER_DELETED', cluster_id: 'c-prod' }));
    expect(result.current.clusters.map((c) => c.cluster_id)).toEqual(['c-staging', 'c-new']);

    act(() => latestStream().emit({ event: 'CLUSTER_DELETED', cluster_id: 'all' }));
    expect(result.current.clusters).toEqual([]);
  });

  it('marks the cluster a fix was sent to', async () => {
    const { result } = await mountWithStream();
    act(() => latestStream().emit({ event: 'REMEDIATION_TRIGGERED', cluster_id: 'c-prod', pod_name: 'api-1' }));
    expect(result.current.clusters[0]).toMatchObject({ is_remediating: true, remediating_pod: 'api-1' });
    expect(result.current.clusters[1].is_remediating).toBeUndefined();
  });

  it.each([
    ['REMEDIATION_VERIFIED', 'COMPLETED', /^Fixed and verified on prod: shop\/api-1\. What was done: Raise the memory limit\. State now: Running\.$/, 'success'],
    ['REMEDIATION_REGRESSED', 'REGRESSED', /the error came back on prod: shop\/api-1\. CrashLoopBackOff again/, 'error'],
    ['REMEDIATION_EXPIRED', 'EXPIRED', /Expired, not run on prod: shop\/api-1\./, 'info'],
  ])('reports %s (%s) truthfully, reloads, and tells open views', async (event, status, message, tone) => {
    const { toast } = await mountWithStream();
    const update = vi.fn();
    window.addEventListener(REMEDIATION_UPDATE_EVENT, update);
    try {
      const before = calls('GET', '/api/v1/clusters?limit=500').length;
      act(() => latestStream().emit({
        event, status, cluster_id: 'c-prod', cluster_name: 'prod', namespace: 'shop', pod_name: 'api-1',
        action_type: 'scale_memory', post_heal_pod_status: 'Running',
        verification_details: status === 'REGRESSED' ? 'CrashLoopBackOff again' : undefined,
      }));
      expect(toast).toHaveBeenCalledWith(expect.stringMatching(message), tone);
      expect(update.mock.calls[0][0].detail).toEqual({ cluster_id: 'c-prod' });
      await waitFor(() => expect(calls('GET', '/api/v1/clusters?limit=500').length).toBe(before + 1));
    } finally {
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, update);
    }
  });

  it('ignores heartbeats and malformed messages', async () => {
    const { result, toast } = await mountWithStream();
    act(() => {
      latestStream().emit(': heartbeat');
      latestStream().emit({ event: 'SOMETHING_NEW' });
    });
    expect(result.current.clusters).toHaveLength(2);
    expect(toast).not.toHaveBeenCalled();
  });

  it('reconnects after an error, backing off 3 s, 6 s, 12 s, then 15 s at most, and resets once connected', async () => {
    await mountWithStream();
    vi.useFakeTimers();
    const reconnectAfter = async (ms) => {
      const count = FakeEventSource.instances.length;
      const failed = latestStream();
      act(() => failed.fail());
      expect(failed.closed).toBe(true);
      await act(() => vi.advanceTimersByTimeAsync(ms - 1));
      expect(FakeEventSource.instances).toHaveLength(count);
      await act(() => vi.advanceTimersByTimeAsync(1));
      await vi.waitFor(() => expect(FakeEventSource.instances).toHaveLength(count + 1));
    };
    await reconnectAfter(3000);
    await reconnectAfter(6000);
    await reconnectAfter(12000);
    await reconnectAfter(15000);
    await reconnectAfter(15000);
    act(() => latestStream().onopen());
    await reconnectAfter(3000);
  });

  it('closes the stream and stops reconnecting and polling when unmounted', async () => {
    const { unmount } = await mountWithStream();
    vi.useFakeTimers();
    const stream = latestStream();
    act(() => stream.fail());
    unmount();
    await vi.advanceTimersByTimeAsync(60000);
    expect(FakeEventSource.instances).toHaveLength(1);
    expect(stream.closed).toBe(true);
  });

  it('reloads the fleet every 30 seconds', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await mountWithStream();
    const before = calls('GET', '/api/v1/clusters?limit=500').length;
    await act(() => vi.advanceTimersByTimeAsync(30000));
    expect(calls('GET', '/api/v1/clusters?limit=500').length).toBe(before + 1);
  });

  describe('add and delete', () => {
    it('adds a registered cluster, and reports a refused one without adding it', async () => {
      const { result, toast } = await mountWithStream();
      serve({ 'POST /api/v1/clusters': json({ cluster_id: 'c-new', name: 'new' }) });
      let outcome;
      await act(async () => { outcome = await result.current.handleAddCluster({ name: 'new' }); });
      expect(outcome).toEqual({ success: true, cluster: { cluster_id: 'c-new', name: 'new' } });
      expect(result.current.clusters).toHaveLength(3);
      expect(JSON.parse(calls('POST', '/api/v1/clusters')[0][1].body)).toEqual({ name: 'new' });

      serve({ 'POST /api/v1/clusters': json({ detail: 'Cluster limit reached' }, 402) });
      await act(async () => { outcome = await result.current.handleAddCluster({ name: 'more' }); });
      expect(outcome).toEqual({ success: false, error: 'Cluster limit reached' });
      expect(toast).toHaveBeenLastCalledWith('Validation Error: Cluster limit reached', 'error');
      expect(result.current.clusters).toHaveLength(3);
    });

    it('lists a new cluster once when the live stream announces it before the answer arrives', async () => {
      const { result } = await mountWithStream();
      const added = { cluster_id: 'c-new', name: 'new' };
      let answer;
      serve({ 'POST /api/v1/clusters': () => new Promise((resolve) => { answer = resolve; }) });
      let adding;
      act(() => { adding = result.current.handleAddCluster({ name: 'new' }); });
      await act(async () => { latestStream().emit({ event: 'CLUSTER_CREATED', cluster_data: added }); });
      expect(result.current.clusters).toHaveLength(3);
      await act(async () => { answer(json(added)); await adding; });
      expect(result.current.clusters.filter((c) => c.cluster_id === 'c-new')).toHaveLength(1);
      expect(result.current.clusters).toHaveLength(3);
    });

    it.each([
      [{ is_mock: true, connection_mode: 'mock' }, 'Demo cluster added.'],
      [{ connection_mode: 'agent-push' }, 'Cluster added. It shows data once its agent reports.'],
      [{ connection_mode: 'direct' }, 'Cluster connected.'],
    ])('says what was added: %o', async (kind, message) => {
      const { result, toast } = await mountWithStream();
      serve({ 'POST /api/v1/clusters': json({ cluster_id: 'c-new', name: 'new' }) });
      await act(async () => { await result.current.handleAddCluster({ name: 'new', ...kind }); });
      expect(toast).toHaveBeenLastCalledWith(message, 'success');
    });

    it('reports a registration that could not reach the server', async () => {
      vi.spyOn(console, 'error').mockImplementation(() => {});
      const { result, toast } = await mountWithStream();
      vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
      let outcome;
      await act(async () => { outcome = await result.current.handleAddCluster({ name: 'new' }); });
      expect(outcome).toEqual({ success: false, error: 'Failed to fetch' });
      expect(toast).toHaveBeenLastCalledWith('Failed to fetch', 'error');
    });

    it('removes a cluster the server deleted, or that was already gone', async () => {
      const { result, toast } = await mountWithStream();
      serve({ 'DELETE /api/v1/clusters/c-prod': json({ status: 'DELETED' }), 'DELETE /api/v1/clusters/c-staging': json({ detail: 'Cluster not found' }, 404) });
      await act(() => result.current.handleDeleteCluster('c-prod'));
      await act(() => result.current.handleDeleteCluster('c-staging'));
      expect(result.current.clusters).toEqual([]);
      expect(toast).toHaveBeenLastCalledWith('Cluster disconnected and removed from fleet.', 'success');
    });

    it('keeps a cluster whose delete was refused, and says why', async () => {
      const { result, toast } = await mountWithStream();
      serve({ 'DELETE /api/v1/clusters/c-prod': json({ detail: 'Requires operator role' }, 403) });
      await act(() => result.current.handleDeleteCluster('c-prod'));
      expect(result.current.clusters).toHaveLength(2);
      expect(toast).toHaveBeenLastCalledWith("Couldn't remove the cluster: Requires operator role.", 'error');

      serve({ 'DELETE /api/v1/clusters/c-prod': new Response('oops', { status: 500 }) });
      await act(() => result.current.handleDeleteCluster('c-prod'));
      expect(result.current.clusters).toHaveLength(2);
      expect(toast).toHaveBeenLastCalledWith("Couldn't remove the cluster: the server answered 500.", 'error');

      vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
      await act(() => result.current.handleDeleteCluster('c-prod'));
      expect(result.current.clusters).toHaveLength(2);
      expect(toast).toHaveBeenLastCalledWith("Couldn't remove the cluster: Failed to fetch.", 'error');
    });

    it('clears the fleet only when the server deleted every cluster', async () => {
      const { result, toast } = await mountWithStream();
      serve({ 'DELETE /api/v1/clusters': json({ detail: 'Requires admin role' }, 403) });
      await act(() => result.current.handleDeleteAllClusters());
      expect(result.current.clusters).toHaveLength(2);
      expect(toast).toHaveBeenLastCalledWith("Couldn't remove the clusters: Requires admin role.", 'error');

      vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
      await act(() => result.current.handleDeleteAllClusters());
      expect(result.current.clusters).toHaveLength(2);

      serve({ 'DELETE /api/v1/clusters': json({ deleted: 2 }) });
      await act(() => result.current.handleDeleteAllClusters());
      expect(result.current.clusters).toEqual([]);
      expect(toast).toHaveBeenLastCalledWith('All clusters were removed.', 'success');
    });
  });
});
