import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import PlanCard from '../components/PlanCard';
import OrgAdminPage from '../pages/OrgAdminPage';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';

const FREE = {
  plan: 'free',
  name: 'Free',
  limits: { clusters: 1, nodes: 10, users: 3 },
  usage: { clusters: 0, nodes: 0, users: 1, open_invites: 0 },
};
const withUsage = (usage) => ({ ...FREE, usage: { ...FREE.usage, ...usage } });
const jsonRes = (body, ok = true) => Promise.resolve({ ok, json: () => Promise.resolve(body) });

describe('PlanCard', () => {
  it('shows what is used of each limit', () => {
    render(<PlanCard plan={withUsage({ users: 2 })} />);
    expect(screen.getByRole('heading', { name: 'Plan: Free' })).toBeTruthy();
    expect(screen.getByText('0 of 1')).toBeTruthy();
    expect(screen.getByText('2 of 3')).toBeTruthy();
    expect(screen.getByLabelText('Users').getAttribute('value')).toBe('2');
    expect(screen.queryByText(/No places left/)).toBeNull();
  });

  it('says when a limit is reached, counting open invites', () => {
    const { rerender } = render(<PlanCard plan={withUsage({ clusters: 1 })} />);
    expect(screen.getByText(/No places left for clusters\./)).toBeTruthy();
    rerender(<PlanCard plan={withUsage({ users: 2, open_invites: 1 })} />);
    expect(screen.getByText(/1 open invite waiting/)).toBeTruthy();
    expect(screen.getByText(/No places left for users\./)).toBeTruthy();
  });

  it('shows usage over the limit as it is', () => {
    render(<PlanCard plan={withUsage({ clusters: 4, users: 9 })} />);
    expect(screen.getByText('4 of 1')).toBeTruthy();
    expect(screen.getByText(/No places left for clusters or users/)).toBeTruthy();
  });

  it('says when the nodes are used up, and that connected clusters can still grow', () => {
    const { rerender } = render(<PlanCard plan={withUsage({ nodes: 9 })} />);
    expect(screen.getByText('9 of 10')).toBeTruthy();
    expect(screen.queryByText(/No places left/)).toBeNull();
    rerender(<PlanCard plan={withUsage({ nodes: 14 })} />);
    expect(screen.getByText('14 of 10')).toBeTruthy();
    expect(screen.getByText(/No places left for nodes\./)).toBeTruthy();
    expect(screen.getByText(/connected clusters can still grow/)).toBeTruthy();
  });

  it('shows an organization without a plan as unlimited', () => {
    render(<PlanCard plan={{ ...FREE, plan: null, name: null, limits: { clusters: null, nodes: null, users: null } }} />);
    expect(screen.getByRole('heading', { name: 'Plan: no limits' })).toBeTruthy();
    expect(screen.getAllByText('0, no limit')).toHaveLength(2); // clusters and nodes
    expect(screen.queryByRole('meter')).toBeNull();
    expect(screen.queryByText(/No places left/)).toBeNull();
  });
});

describe('the plan on the Org Admin page', () => {
  const admin = { id: 'u-admin', email: 'admin@acme.io', role: 'admin', org_id: 'org-acme' };
  beforeEach(() => vi.clearAllMocks());

  it('updates when an invite takes a place, and shows why a full plan refuses one', async () => {
    let invites = 0;
    apiFetch.mockImplementation((url, opts) => {
      if (url === '/api/v1/org/plan') return jsonRes(withUsage({ users: 2, open_invites: invites }));
      if (url === '/api/v1/org/members') return jsonRes({ members: [] });
      if (url === '/api/v1/org/invites' && opts?.method === 'POST') {
        if (invites === 1) return jsonRes({ detail: 'The Free plan includes 3 users.' }, false);
        invites = 1;
        return jsonRes({ invite_token: 'zq_inv_x' });
      }
      if (url === '/api/v1/org/invites') return jsonRes({ invites: [] });
      return jsonRes({});
    });
    const triggerToast = vi.fn();
    render(<OrgAdminPage user={admin} triggerToast={triggerToast} />);
    await screen.findByText('2 of 3');
    expect(screen.queryByText(/No places left/)).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Create invite' }));
    await screen.findByText(/No places left for users/);
    fireEvent.click(await screen.findByRole('button', { name: 'Create invite' }));
    await waitFor(() => expect(triggerToast).toHaveBeenCalledWith('The Free plan includes 3 users.', 'error'));
  });

  it('says so when the plan cannot be read, and works without it', async () => {
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/org/plan') return Promise.reject(new Error('down'));
      if (url === '/api/v1/org/members') return jsonRes({ members: [{ ...admin, full_name: 'Alice', is_active: true }] });
      return jsonRes({});
    });
    render(<OrgAdminPage user={admin} triggerToast={vi.fn()} />);
    expect(await screen.findByText('Alice (you)')).toBeTruthy();
    expect(screen.queryByText(/^Plan:/)).toBeNull();
    expect(screen.getByText(/Couldn.t load the plan: the server can.t be reached/)).toBeTruthy();
  });
});
