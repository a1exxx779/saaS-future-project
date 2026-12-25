// UI item 3: the menu shows the open incidents and the fixes waiting for approval.
import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import { useNavCounts } from '../hooks/useNavCounts';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

const INCIDENTS = '/api/v1/incidents/summary';
const APPROVALS = '/api/v1/remediations/approvals?status=PENDING_APPROVAL';
const ok = (body) => Promise.resolve({ ok: true, json: () => Promise.resolve(body) });

let open;
let waiting;
beforeEach(() => {
  open = 3;
  waiting = 2;
  apiFetch.mockReset();
  apiFetch.mockImplementation((url) => (url === INCIDENTS ? ok({ open }) : ok({ approvals: Array(waiting).fill({}) })));
});
afterEach(() => vi.useRealTimers());

const mount = (userId = 'u1') =>
  renderHook(({ id, page }) => useNavCounts(id, page), { initialProps: { id: userId, page: 'overview' } });

describe('useNavCounts', () => {
  it('counts for a signed-in user, once each even when the address opens another page', async () => {
    const { result, rerender } = mount();
    rerender({ id: 'u1', page: 'pods' });
    await waitFor(() => expect(result.current).toEqual({
      incidents: { text: '3', note: '3 open' }, approvals: { text: '2', note: '2 waiting' },
    }));
    expect(apiFetch.mock.calls.map(([url]) => url).sort()).toEqual([INCIDENTS, APPROVALS].sort());
  });

  it('asks nothing without a user, and forgets the counts on signing out', async () => {
    const { result, rerender } = mount(null);
    expect(apiFetch).not.toHaveBeenCalled();
    rerender({ id: 'u1', page: 'overview' });
    await waitFor(() => expect(result.current.incidents?.text).toBe('3'));
    rerender({ id: undefined, page: 'overview' });
    expect(result.current).toEqual({});
  });

  it('shows no number for nothing, and says when there may be more than the server lists', async () => {
    open = 0;
    waiting = 50;
    const { result } = mount();
    await waitFor(() => expect(result.current).toEqual({ approvals: { text: '50+', note: '50+ waiting' } }));
  });

  it('follows a changed fix, another page and the clock', async () => {
    vi.useFakeTimers();
    const { result, rerender } = mount();
    await act(() => vi.advanceTimersByTimeAsync(100));
    waiting = 1;
    await act(async () => { window.dispatchEvent(new Event(REMEDIATION_UPDATE_EVENT)); });
    expect(result.current.approvals.text).toBe('1');
    open = 4;
    await act(async () => { rerender({ id: 'u1', page: 'incidents' }); });
    expect(result.current.incidents.text).toBe('3'); // asked a moment ago
    await act(() => vi.advanceTimersByTimeAsync(11_000));
    await act(async () => { rerender({ id: 'u1', page: 'pods' }); });
    expect(result.current.incidents.text).toBe('4');
    open = 5;
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(result.current.incidents.text).toBe('5');
  });

  it('keeps the last count when the server fails, since no number would read as nothing waiting', async () => {
    vi.useFakeTimers();
    const { result } = mount();
    await act(() => vi.advanceTimersByTimeAsync(100));
    expect(result.current.incidents.text).toBe('3');
    apiFetch.mockClear();
    apiFetch.mockImplementation((url) => (url === INCIDENTS ? Promise.resolve({ ok: false, status: 500 }) : Promise.reject(new Error('down'))));
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(apiFetch).toHaveBeenCalledTimes(2);
    expect(result.current).toMatchObject({ incidents: { text: '3' }, approvals: { text: '2' } });
  });
});
