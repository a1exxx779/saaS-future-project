// Roadmap item 25: fix outcomes are shown with the same honest labels everywhere, and a fix whose error came back
// is announced live instead of staying "Fixed and verified" until a reload.
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, renderHook, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ApprovalsPage from '../pages/ApprovalsPage';
import { useClusters } from '../hooks/useClusters';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

vi.mock('../utils/audioFx', () => ({
  soundFx: { playSuccess: vi.fn(), playOrbitPing: vi.fn() },
}));

import { apiFetch } from '../api/client';

const ok = (body) => Promise.resolve({ ok: true, json: () => Promise.resolve(body) });

describe('Approvals page history', () => {
  beforeEach(() => {
    apiFetch.mockReset();
  });

  it('shows each outcome with its label and tone, not the raw status', async () => {
    const item = (id, status) => ({
      action_id: id,
      cluster_id: 'c-1',
      namespace: 'prod',
      pod_name: `api-${id}`,
      action_type: 'restart',
      status,
    });
    apiFetch.mockImplementation((url) =>
      url === '/api/v1/remediations/approvals'
        ? ok({ approvals: [item('a', 'REGRESSED'), item('b', 'UNVERIFIED'), item('c', 'COMPLETED')] })
        : ok({}),
    );
    render(<ApprovalsPage clusters={[]} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    const regressed = await screen.findByText('Fixed, but the error came back');
    expect(regressed).toHaveClass('badge', 'badge-critical');
    expect(screen.getByText('Ran, but not confirmed')).toHaveClass('badge-warning');
    expect(screen.getByText('Fixed and verified')).toHaveClass('badge-healthy');
    expect(screen.queryByText('REGRESSED')).not.toBeInTheDocument();
  });
});

describe('Live fix results', () => {
  let streams;

  beforeEach(() => {
    apiFetch.mockReset();
    apiFetch.mockImplementation(() => ok([]));
    streams = [];
    vi.stubGlobal(
      'EventSource',
      class {
        constructor() {
          streams.push(this);
        }
        close() {}
      },
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const emit = (payload) =>
    act(() => {
      streams[0].onmessage({ data: JSON.stringify(payload) });
    });

  it('announces a fix whose error came back and tells an open cluster view to refresh', async () => {
    const toast = vi.fn();
    const updates = [];
    const onUpdate = (e) => updates.push(e.detail);
    window.addEventListener(REMEDIATION_UPDATE_EVENT, onUpdate);
    try {
      renderHook(() => useClusters('session-token', toast));
      await waitFor(() => expect(streams).toHaveLength(1));
      emit({
        event: 'REMEDIATION_REGRESSED',
        cluster_id: 'c-1',
        cluster_name: 'prod-eu',
        namespace: 'prod',
        pod_name: 'api-7b89f5d69-x92kl',
        status: 'REGRESSED',
        verification_details: 'Fixed, but the error came back: pod api-7b89f5d69-zzzzz shows CrashLoopBackOff.',
      });
      expect(toast).toHaveBeenCalledWith(
        expect.stringMatching(/^Fixed, but the error came back on prod-eu: prod\/api-7b89f5d69-x92kl\./),
        'error',
      );
      expect(updates).toEqual([{ cluster_id: 'c-1' }]);
    } finally {
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, onUpdate);
    }
  });

  it('does not call an unconfirmed fix a failure', async () => {
    const toast = vi.fn();
    renderHook(() => useClusters('session-token', toast));
    await waitFor(() => expect(streams).toHaveLength(1));
    emit({ event: 'REMEDIATION_VERIFIED', cluster_id: 'c-1', namespace: 'prod', pod_name: 'api-1', status: 'UNVERIFIED' });
    expect(toast).toHaveBeenCalledWith('Ran, but not confirmed on c-1: prod/api-1.', 'info');
    expect(toast.mock.calls[0][0]).not.toMatch(/Failed/);
  });
});
