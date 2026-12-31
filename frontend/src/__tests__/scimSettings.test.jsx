import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import ScimSettingsCard from '../components/ScimSettingsCard';

const jsonRes = (body, ok = true, status = ok ? 200 : 400) => Promise.resolve({ ok, status, json: () => Promise.resolve(body) });

const TOKEN = { id: 'scim-1', hint: 'wxyz', created_by: 'admin@acme.test', creator_is_admin: true, created_at: '2026-12-24T09:00:00+00:00', last_used_at: null };
const SETTINGS = {
  base_url: 'https://app.zelqora.test/api/v1/scim/v2', problem: null, sso_enabled: true, jit_enabled: false, default_role: 'viewer', max_tokens: 2, tokens: [],
};

/** A server that keeps the tokens the card makes and revokes. */
const serve = (settings = {}) => {
  let tokens = settings.tokens ?? [];
  apiFetch.mockImplementation((url, opts) => {
    if (opts?.method === 'POST') {
      tokens = [...tokens, TOKEN];
      return jsonRes({ ...TOKEN, token: 'zq_scim_secret-wxyz' });
    }
    if (opts?.method === 'DELETE') {
      tokens = tokens.filter((t) => !url.endsWith(`/${t.id}`));
      return jsonRes({ status: 'REVOKED' });
    }
    return jsonRes({ ...SETTINGS, ...settings, tokens });
  });
};

beforeEach(() => vi.restoreAllMocks());

describe('the SCIM card', () => {
  it('gives the address, shows a new token once and revokes it', async () => {
    serve();
    const notify = vi.fn();
    render(<ScimSettingsCard notify={notify} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up SCIM' }));
    expect(screen.getByText(SETTINGS.base_url)).toBeTruthy();
    expect(screen.getByText('No SCIM tokens yet.')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Create a SCIM token' }));
    expect(await screen.findByText('zq_scim_secret-wxyz')).toBeTruthy();
    expect(await screen.findByText('Token ending in wxyz')).toBeTruthy();

    const revoke = screen.getByRole('button', { name: 'Revoke the token ending in wxyz' });
    await waitFor(() => expect(revoke.disabled).toBe(false));
    fireEvent.click(revoke);
    expect(apiFetch.mock.calls.some(([, o]) => o?.method === 'DELETE')).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm revoke the token ending in wxyz' }));
    await waitFor(() => expect(screen.getByText('No SCIM tokens yet.')).toBeTruthy());
    expect(screen.queryByText('zq_scim_secret-wxyz')).toBeNull();
    expect(notify).toHaveBeenLastCalledWith('SCIM token revoked.', 'success');
  });

  it('warns when nobody could sign in, and allows no third token', async () => {
    serve({ sso_enabled: false, tokens: [TOKEN, { ...TOKEN, id: 'scim-2', hint: 'abcd' }] });
    render(<ScimSettingsCard notify={vi.fn()} />);
    expect(await screen.findByText(/the users it adds have no password/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Change the SCIM settings' }));
    expect(screen.getAllByText(/the users it adds have no password/)).toHaveLength(1);
    expect(screen.getByRole('button', { name: 'Create a SCIM token' }).disabled).toBe(true);
  });

  it('warns about sign-up at first sign-in and about a token whose creator left', async () => {
    serve({ jit_enabled: true, tokens: [TOKEN, { ...TOKEN, id: 'scim-2', hint: 'abcd', creator_is_admin: false }] });
    render(<ScimSettingsCard notify={vi.fn()} />);
    expect(await screen.findByText(/turn off “Create an account at somebody’s first sign-in”/)).toBeTruthy();
    const warned = screen.getAllByText(/is no longer an admin here/);
    expect(warned).toHaveLength(1);
    expect(warned[0].textContent).toContain('the token ending in abcd');
  });

  it('says what the operator has to set, and why a request failed', async () => {
    serve({ base_url: null, problem: 'The operator must set SAML_SP_BASE_URL first.' });
    const { unmount } = render(<ScimSettingsCard notify={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up SCIM' }));
    expect(screen.getByText('The operator must set SAML_SP_BASE_URL first.')).toBeTruthy();
    unmount();
    apiFetch.mockImplementation(() => jsonRes({ detail: 'Only organization admins.' }, false, 403));
    render(<ScimSettingsCard notify={vi.fn()} />);
    expect((await screen.findByRole('alert')).textContent).toContain('Only organization admins.');
  });

  it('shows an error, not a broken page, on an answer it cannot read', async () => {
    apiFetch.mockImplementation(() => jsonRes({}));
    render(<ScimSettingsCard notify={vi.fn()} />);
    expect((await screen.findByRole('alert')).textContent).toContain('unexpected answer');
  });
});
