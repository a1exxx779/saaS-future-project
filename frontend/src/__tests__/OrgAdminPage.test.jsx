import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import OrgAdminPage from '../pages/OrgAdminPage';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

describe('OrgAdminPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows admin-only notice for non-admin roles', () => {
    render(
      <OrgAdminPage
        user={{ id: 'u-1', email: 'viewer@acme.io', role: 'viewer', org_id: 'org-acme' }}
        triggerToast={vi.fn()}
      />
    );
    expect(screen.getByRole('heading', { name: 'Organization' })).toBeTruthy();
    expect(screen.getByText(/Only users with the/i)).toBeTruthy();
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
      expect(screen.getByText('Alice Admin')).toBeTruthy();
      expect(screen.getByText('Bob Ops')).toBeTruthy();
      expect(screen.getByText('new@acme.io')).toBeTruthy();
      expect(screen.getByDisplayValue('https://acme.okta.com')).toBeTruthy();
    });
  });
});
