// v4 item 16, part C: the alert toasts, sound tests and the metrics purge.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { renderHook, act } from '@testing-library/react';

vi.mock('../utils/audioFx', () => ({
  soundFx: {
    playWarningSiren: vi.fn(), playHealSweep: vi.fn(), playOrbitPing: vi.fn(), playClick: vi.fn(), playSuccess: vi.fn(),
  },
}));

import { soundFx } from '../utils/audioFx';
import { useAlerts } from '../hooks/useAlerts';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

describe('useAlerts', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.clearAllMocks();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('shows its own toast for 4 seconds when the page passes none', () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useAlerts([]));
    act(() => result.current.triggerToast('Saved'));
    expect(result.current.alertToast).toEqual({ msg: 'Saved', type: 'info' });
    act(() => vi.advanceTimersByTime(3999));
    expect(result.current.alertToast).not.toBeNull();
    act(() => vi.advanceTimersByTime(1));
    expect(result.current.alertToast).toBeNull();
  });

  it('remembers the alert sound chosen earlier', () => {
    localStorage.setItem('zelqora_alert_persona', 'executive');
    const { result } = renderHook(() => useAlerts([]));
    expect(result.current.alertPersona).toBe('executive');
  });

  it.each([
    ['heal', 'playHealSweep'],
    ['orbit', 'playOrbitPing'],
    ['click', 'playClick'],
    ['success', 'playSuccess'],
  ])('plays the %s sound', async (sound, method) => {
    const toast = vi.fn();
    const { result } = renderHook(() => useAlerts([], toast));
    await act(() => result.current.handleSoundTest(sound));
    expect(soundFx[method]).toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith('Sound test played. No clusters are connected yet.', 'info');
  });

  it('sounds the siren for 3 seconds', async () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useAlerts([], vi.fn()));
    await act(() => result.current.handleSoundTest('siren'));
    expect(soundFx.playWarningSiren).toHaveBeenCalled();
    expect(result.current.sirenActive).toBe(true);
    act(() => vi.advanceTimersByTime(3000));
    expect(result.current.sirenActive).toBe(false);
  });

  it('names the top live issue, or says every cluster is healthy', async () => {
    const toast = vi.fn();
    const failing = [{ name: 'prod', top_issue: { pod_name: 'api-1', status: 'CrashLoopBackOff', namespace: 'shop' } }];
    const { result, rerender } = renderHook(({ clusters }) => useAlerts(clusters, toast), { initialProps: { clusters: failing } });
    await act(() => result.current.handleSoundTest('click'));
    expect(toast).toHaveBeenLastCalledWith('Sound test played. Top live issue: pod api-1 is CrashLoopBackOff in shop (prod).', 'warning');

    rerender({ clusters: [{ name: 'prod', top_issue: null }, { name: 'dev' }] });
    await act(() => result.current.handleSoundTest('click'));
    expect(toast).toHaveBeenLastCalledWith('Sound test played. All 2 connected cluster(s) are healthy.', 'success');
  });

  it('reports how many records the purge removed, for the days chosen', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(json({ status: 'SUCCESS', purged_records: 42, retention_days: 30 }));
    vi.stubGlobal('fetch', fetchImpl);
    const toast = vi.fn();
    const { result } = renderHook(() => useAlerts([], toast));
    act(() => result.current.setRetentionDays(30));
    await act(() => result.current.handlePurgeMetrics());
    expect(fetchImpl.mock.calls[0][0]).toBe('/api/v1/system/purge-metrics?days=30');
    expect(fetchImpl.mock.calls[0][1].method).toBe('POST');
    expect(toast).toHaveBeenCalledWith('42 telemetry records older than 30 days purged.', 'success');
  });

  it('says the purge did not happen when the server refuses it or cannot be reached', async () => {
    const toast = vi.fn();
    const { result } = renderHook(() => useAlerts([], toast));

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'Requires admin role' }, 403)));
    await act(() => result.current.handlePurgeMetrics());
    expect(toast).toHaveBeenLastCalledWith("Metrics weren't purged: Requires admin role.", 'error');

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 502 })));
    await act(() => result.current.handlePurgeMetrics());
    expect(toast).toHaveBeenLastCalledWith("Metrics weren't purged: the server answered 502.", 'error');

    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    await act(() => result.current.handlePurgeMetrics());
    expect(toast).toHaveBeenLastCalledWith("Metrics weren't purged: Failed to fetch.", 'error');
  });
});
