import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import OrgAdminPage from '../pages/OrgAdminPage';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

describe('OrgAdminPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.history.replaceState(null, '', '/organization');
  });

  it('goes to the invitation form when opened to invite someone, and only then', async () => {
    const admin = { id: 'u-admin', email: 'admin@acme.io', role: 'admin', org_id: 'org-acme' };
    apiFetch.mockImplementation(async (url) => ({ ok: url !== '/api/v1/org/plan', json: async () => ({}) }));
    const { unmount } = render(<OrgAdminPage user={admin} triggerToast={vi.fn()} />);
    expect(await screen.findByText('No members.')).toBeInTheDocument();
    expect(document.body).toHaveFocus();
    unmount();
    window.history.replaceState(null, '', '/organization#invite');
    render(<OrgAdminPage user={admin} triggerToast={vi.fn()} />);
    await waitFor(() => expect(screen.getByLabelText('Email address (optional)')).toHaveFocus());

    // Loading the page's data again doesn't move the focus back to it.
    const refresh = screen.getByRole('button', { name: 'Refresh' });
    refresh.focus();
    fireEvent.click(refresh);
    await waitFor(() => expect(refresh).toBeDisabled());
    await waitFor(() => expect(refresh).toBeEnabled());
    expect(screen.getByLabelText('Email address (optional)')).not.toHaveFocus();
  });

  it('shows admin-only notice for non-admin roles', () => {
    render(
      <OrgAdminPage
        user={{ id: 'u-1', email: 'viewer@acme.io', role: 'viewer', org_id: 'org-acme' }}
        triggerToast={vi.fn()}
      />
    );
    expect(screen.getByRole('heading', { name: 'Organization' })).toBeTruthy();
    expect(screen.getByText(/Only an organization admin can manage/)).toBeTruthy();
  });

  it('loads members, invites, and OIDC settings for org admins', async () => {
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/org/members') {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              members: [
                { id: 'u-admin', email: 'admin@acme.io', full_name: 'Alice Admin', role: 'admin', is_active: true },
                { id: 'u-op', email: 'op@acme.io', full_name: 'Bob Ops', role: 'operator', is_active: true },
              ],
            }),
        });
      }
      if (url === '/api/v1/org/invites') {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              invites: [{ id: 'inv-1', email: 'new@acme.io', role: 'viewer', expires_at: '2026-12-01T00:00:00Z' }],
            }),
        });
      }
      if (url === '/api/v1/org/sso/oidc') {
        return Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              enabled: true,
              provider_name: 'Okta SSO',
              issuer_url: 'https://acme.okta.com',
              client_id: 'okta-cid',
              masked_client_secret: 'abcd...wxyz',
              scopes: 'openid email profile',
              allowed_domains: ['acme.io'],
              default_role: 'operator',
              auto_provision: true,
            }),
        });
      }
      return Promise.resolve({ ok: false, json: () => Promise.resolve({}) });
    });

    render(
      <OrgAdminPage
        user={{ id: 'u-admin', email: 'admin@acme.io', role: 'admin', org_id: 'org-acme' }}
        triggerToast={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('Alice Admin (you)')).toBeTruthy();
      expect(screen.getByText('Bob Ops')).toBeTruthy();
      expect(screen.getByText('new@acme.io')).toBeTruthy();
      expect(screen.getByDisplayValue('https://acme.okta.com')).toBeTruthy();
    });
    expect(screen.getByText('Expired')).toBeTruthy(); // its last day was 1 December 2026
  });

  const admin = { id: 'u-admin', email: 'admin@acme.io', role: 'admin', org_id: 'org-acme' };
  const answer = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
  /** A server with two members and OIDC settings; `replies` answers "METHOD url" instead. */
  const open = async (replies = {}) => {
    const members = [
      { ...admin, full_name: 'Alice Admin', is_active: true },
      { id: 'u-op', email: 'op@acme.io', full_name: 'Bob Ops', role: 'operator', is_active: true, mfa_enabled: true },
    ];
    const pages = {
      'GET /api/v1/org/members': { members }, 'GET /api/v1/org/invites': { invites: [] }, 'GET /api/v1/org/security': { require_mfa: false },
      'GET /api/v1/org/sso/oidc': { enabled: true, issuer_url: 'https://acme.okta.com', masked_client_secret: '\u2022'.repeat(8), default_role: 'viewer' },
    };
    apiFetch.mockImplementation(async (url, init) => {
      const key = `${init?.method || 'GET'} ${url}`;
      return replies[key] ? replies[key]() : answer(pages[key] ?? {}, pages[key] ? 200 : 503);
    });
    const toast = vi.fn();
    render(<OrgAdminPage user={admin} triggerToast={toast} />);
    await screen.findByText('Alice Admin', { exact: false });
    return toast;
  };
  const sent = (method, url) => apiFetch.mock.calls.filter(([u, init]) => u === url && init?.method === method).map(([, init]) => init.body && JSON.parse(init.body));

  it('says what could not be loaded, instead of showing nothing there or default settings', async () => {
    const down = () => answer({ detail: 'busy' }, 503);
    await open({ 'GET /api/v1/org/invites': down, 'GET /api/v1/org/security': down, 'GET /api/v1/org/sso/oidc': down });
    expect(await screen.findByText(/Couldn.t load the OIDC settings: busy/)).toBeTruthy();
    expect(screen.getByText(/Couldn.t load the two-factor rule: busy/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Save OIDC settings' })).toBeNull();
    expect(screen.queryByText('No invitations yet.')).toBeNull();
    expect(screen.queryByText(/up to each member/)).toBeNull();
  });

  it('changes a role, suspends and removes others, never yourself, and asks before removing', async () => {
    const done = () => answer({});
    const url = '/api/v1/org/members/u-op';
    const toast = await open({ [`PATCH ${url}`]: done, [`DELETE ${url}`]: done, [`POST ${url}/mfa/reset`]: done });
    expect(screen.queryByRole('button', { name: /Alice Admin/ })).toBeNull();
    fireEvent.change(screen.getByLabelText('Role of Bob Ops'), { target: { value: 'viewer' } });
    await waitFor(() => expect(toast).toHaveBeenLastCalledWith('op@acme.io is now viewer.', 'success'));
    fireEvent.click(screen.getByRole('button', { name: 'Suspend Bob Ops' }));
    await waitFor(() => expect(toast).toHaveBeenLastCalledWith('op@acme.io was suspended.', 'success'));
    expect(sent('PATCH', url)).toEqual([{ role: 'viewer' }, { is_active: false }]);
    fireEvent.click(screen.getByRole('button', { name: 'Reset two-factor authentication of Bob Ops' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm reset two-factor authentication of Bob Ops' }));
    await waitFor(() => expect(sent('POST', `${url}/mfa/reset`)).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Remove Bob Ops' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Remove Bob Ops' }));
    expect(sent('DELETE', url)).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm remove Bob Ops' }));
    await waitFor(() => expect(toast).toHaveBeenLastCalledWith('op@acme.io was removed.', 'success'));
  });

  it('asks before everybody needs two-factor, and says why the server refused', async () => {
    const toast = await open({ 'PUT /api/v1/org/security': () => answer({ detail: 'Turn on yours first.' }, 409) });
    fireEvent.click(await screen.findByRole('button', { name: 'Require it for every member' }));
    fireEvent.click(screen.getByRole('button', { name: 'Yes, require it for every member' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Turn on yours first.', 'error'));
    expect(screen.getByText(/up to each member/)).toBeTruthy();
  });

  it('keeps what is typed in the sign-in settings when an invite is made, and sends no masked secret', async () => {
    const toast = await open({
      'POST /api/v1/org/invites': () => answer({ invite_token: 'zq_inv_x' }),
      'PUT /api/v1/org/sso/oidc': () => answer({ enabled: true, issuer_url: 'https://new.okta.com', masked_client_secret: '', default_role: 'viewer' }),
    });
    fireEvent.change(await screen.findByLabelText('Issuer address'), { target: { value: 'https://new.okta.com' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create invite' }));
    expect(await screen.findByText('zq_inv_x')).toBeTruthy();
    expect(screen.getByLabelText('Issuer address')).toHaveValue('https://new.okta.com');
    fireEvent.click(screen.getByRole('button', { name: 'Save OIDC settings' }));
    await waitFor(() => expect(toast).toHaveBeenLastCalledWith('OIDC settings saved.', 'success'));
    expect(sent('PUT', '/api/v1/org/sso/oidc')[0]).toMatchObject({ client_secret: null, issuer_url: 'https://new.okta.com' });
    // The server forgot the secret with the old address: so does the form.
    expect(screen.getByLabelText('Client secret (stored encrypted)')).toHaveValue('');
  });

  it('shows what testing the identity provider found', async () => {
    let up = true;
    await open({ 'POST /api/v1/org/sso/oidc/verify': () => (up ? answer({ valid: true, issuer: 'https://acme.okta.com', jwks_uri: 'https://acme.okta.com/keys' }) : answer({ detail: 'No answer in 5 s.' }, 400)) });
    fireEvent.click(await screen.findByRole('button', { name: 'Test the provider' }));
    expect(await screen.findByText(/The provider answers\. Found https:\/\/acme\.okta\.com\./)).toBeTruthy();
    up = false;
    fireEvent.click(screen.getByRole('button', { name: 'Test the provider' }));
    expect(await screen.findByText('The test failed. No answer in 5 s.')).toBeTruthy();
  });

  it('withdraws an open invite only after asking, and offers nothing for a used one', async () => {
    const invites = [
      { id: 'i1', email: 'new@acme.io', role: 'viewer', expires_at: '2999-01-01T00:00:00Z' },
      { id: 'i2', email: 'old@acme.io', role: 'viewer', expires_at: '2999-01-01T00:00:00Z', used_at: '2026-12-02T00:00:00Z' },
    ];
    const toast = await open({ 'GET /api/v1/org/invites': () => answer({ invites }), 'DELETE /api/v1/org/invites/i1': () => answer({}) });
    expect(await screen.findByText('Open')).toBeTruthy();
    expect(screen.getByText('Used')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /old@acme.io/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Withdraw the invite for new@acme.io' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm withdraw the invite for new@acme.io' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Invite withdrawn.', 'success'));
  });
});
