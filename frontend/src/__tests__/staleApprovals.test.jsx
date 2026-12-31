// Roadmap item 26, part B: a waiting fix that must not run any more is EXPIRED. The Approvals page shows it as such,
// drops it from the queue when the server says so, and an approve that comes too late explains why.
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, renderHook, waitFor, act, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ApprovalsPage from '../pages/ApprovalsPage';
import { useClusters } from '../hooks/useClusters';
import { REMEDIATION_UPDATE_EVENT, describeRemediationStatus } from '../utils/remediationStatus';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

vi.mock('../utils/audioFx', () => ({
  soundFx: { playSuccess: vi.fn(), playOrbitPing: vi.fn() },
}));

import { apiFetch } from '../api/client';

const reply = (status, body) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });
const item = (status) => ({
  action_id: 'act-1',
  cluster_id: 'c-1',
  namespace: 'shop',
  pod_name: 'web-7d9f8b6c5d-abcde',
  action_type: 'rollback',
  status,
});

describe('Expired fixes', () => {
  beforeEach(() => {
    apiFetch.mockReset();
  });

  it('are final and labelled as not run', () => {
    expect(describeRemediationStatus('EXPIRED')).toEqual({ label: 'Expired, not run', tone: 'warn', final: true });
  });

  it('leave the queue when the server reports a status change', async () => {
    let status = 'PENDING_APPROVAL';
    apiFetch.mockImplementation((url) => (url === '/api/v1/remediations/approvals' ? reply(200, { approvals: [item(status)] }) : reply(200, {})));
    render(<ApprovalsPage clusters={[]} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    expect(await screen.findByRole('button', { name: /approve/i })).toBeInTheDocument();

    status = 'EXPIRED';
    act(() => {
      window.dispatchEvent(new CustomEvent(REMEDIATION_UPDATE_EVENT, { detail: { cluster_id: 'c-1' } }));
    });
    expect(await screen.findByText('Expired, not run')).toHaveClass('badge-warning');
    expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument();
  });

  it('explain why an approve came too late, and the page reloads', async () => {
    const toast = vi.fn();
    const why = 'Not run: deployment web moved from revision 3 to 4 since this fix was proposed.';
    let status = 'PENDING_APPROVAL';
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/remediations/approvals') return reply(200, { approvals: [item(status)] });
      if (url === '/api/v1/remediations/act-1/approve') {
        status = 'EXPIRED';
        return reply(409, { detail: why });
      }
      return reply(200, {});
    });
    render(<ApprovalsPage clusters={[]} triggerToast={toast} />, { wrapper: MemoryRouter });
    fireEvent.click(await screen.findByRole('button', { name: /approve/i }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(why, 'error'));
    expect(await screen.findByText('Expired, not run')).toBeInTheDocument();
  });
});

describe('The live stream', () => {
  let streams;

  beforeEach(() => {
    apiFetch.mockReset();
    apiFetch.mockImplementation(() => reply(200, []));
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

  it('announces an expired fix and tells open views to refresh', async () => {
    const toast = vi.fn();
    const updates = [];
    const onUpdate = (e) => updates.push(e.detail);
    window.addEventListener(REMEDIATION_UPDATE_EVENT, onUpdate);
    try {
      renderHook(() => useClusters('session-token', toast));
      await waitFor(() => expect(streams).toHaveLength(1));
      act(() => {
        streams[0].onmessage({
          data: JSON.stringify({
            event: 'REMEDIATION_EXPIRED',
            cluster_id: 'c-1',
            cluster_name: 'prod-eu',
            namespace: 'shop',
            pod_name: 'web-7d9f8b6c5d-abcde',
            status: 'EXPIRED',
            verification_details: 'Not run: the error it was for went away before it ran.',
          }),
        });
      });
      expect(toast).toHaveBeenCalledWith(
        'Expired, not run on prod-eu: shop/web-7d9f8b6c5d-abcde. Not run: the error it was for went away before it ran.',
        'info',
      );
      expect(updates).toEqual([{ cluster_id: 'c-1' }]);
    } finally {
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, onUpdate);
    }
  });
});
