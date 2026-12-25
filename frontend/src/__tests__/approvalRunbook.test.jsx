// v4 item 20, part A: a runbook run waiting for approval shows its runbook and the steps it will run, and a cluster's
// policy can allow scale_replicas, the action only a runbook step makes.
import { describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import ApprovalsPage from '../pages/ApprovalsPage';
import ApprovalReview from '../components/ApprovalReview';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: { playSuccess: vi.fn(), playOrbitPing: vi.fn() } }));

import { apiFetch } from '../api/client';

const reply = (status, body) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });

const PREVIEW = {
  action: 'runbook',
  workload: 'web',
  namespace: 'shop',
  change: "Runs runbook 'Scale and restart' (version 2) on web in shop, stopping at the first step that fails.",
  pods_replaced: 3,
  replicas: 3,
  ready_replicas: 3,
  strategy: 'RollingUpdate',
  image: null,
  revision: '7',
  cluster_wide: false,
  impact: null,
  data_age_seconds: null,
  runbook: {
    id: 'rb-1',
    name: 'Scale and restart',
    version: 2,
    steps: [{ type: 'scale_replicas', replicas: 4 }, { type: 'restart' }, { type: 'restart' }],
    step_texts: ['Scale the workload to 4 copies', "Restart the workload's pods", "Restart the workload's pods"],
  },
};

describe('A runbook run waiting for approval', () => {
  it('shows the runbook, its version and every step in order, repeated steps included', () => {
    render(<ApprovalReview preview={PREVIEW} />);
    expect(screen.getByText('Scale and restart')).toBeInTheDocument();
    const steps = within(screen.getByRole('list', { name: 'Runbook steps' })).getAllByRole('listitem');
    expect(steps.map((s) => s.textContent)).toEqual(PREVIEW.runbook.step_texts);
  });

  it('shows no step list for a single fix', () => {
    render(<ApprovalReview preview={{ ...PREVIEW, action: 'restart', runbook: null }} />);
    expect(screen.queryByRole('list', { name: 'Runbook steps' })).toBeNull();
  });
});

describe("The cluster's policy", () => {
  it('offers scale_replicas, off unless the saved policy allows it', async () => {
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/clusters/c-1/policy') {
        return reply(200, { mode: 'approve', allowed_actions: ['restart', 'scale_replicas'], allowed_namespaces: ['*'], max_actions_per_hour: 6 });
      }
      if (url === '/api/v1/remediations/approvals') return reply(200, { approvals: [] });
      return reply(200, {});
    });
    render(<ApprovalsPage clusters={[{ cluster_id: 'c-1', name: 'prod-eu' }]} triggerToast={vi.fn()} />);
    const box = await screen.findByRole('checkbox', { name: 'Change the number of pods' });
    await vi.waitFor(() => expect(box).toBeChecked());
    expect(screen.getByRole('checkbox', { name: 'Restart CoreDNS' })).not.toBeChecked();
  });
});
