import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import AuthModal from '../components/AuthModal';
import MfaEnrollment from '../components/MfaEnrollment';
import PeoplePage from '../pages/PeoplePage';
import SignInPage from '../pages/SignInPage';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

const jsonRes = (body, ok = true, status = ok ? 200 : 400) =>
  Promise.resolve({ ok, status, json: () => Promise.resolve(body) });

describe('PR F: MFA sign-in, enrollment and org controls', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('asks for a code after the password and finishes sign-in through /auth/mfa/verify', async () => {
    const onAuthSuccess = vi.fn();
    apiFetch.mockImplementation((url, opts) => {
      if (url === '/api/v1/auth/login') {
        return jsonRes({ mfa_required: true, mfa_token: 'mfa-challenge-token', mfa_token_expires_in: 300 });
      }
      if (url === '/api/v1/auth/mfa/verify') {
        const body = JSON.parse(opts.body);
        expect(body).toEqual({ mfa_token: 'mfa-challenge-token', code: '123456' });
        return jsonRes({ access_token: 'acc', refresh_token: null, user: { id: 'u1', email: 'a@b.io' } });
      }
      return jsonRes({}, false);
    });

    render(<AuthModal onClose={vi.fn()} onAuthSuccess={onAuthSuccess} />);
    fireEvent.change(document.querySelector('input[type="email"]'), { target: { value: 'a@b.io' } });
    fireEvent.change(document.querySelector('input[type="password"]'), { target: { value: 'correct horse battery' } });
    fireEvent.submit(document.querySelector('form'));

    await waitFor(() => expect(screen.getByTestId('mfa-challenge')).toBeTruthy());
    expect(onAuthSuccess).not.toHaveBeenCalled();
    expect(localStorage.getItem('zelqora_token')).toBeNull();

    fireEvent.change(screen.getByLabelText('Verification code'), { target: { value: '123456' } });
    fireEvent.submit(screen.getByTestId('mfa-challenge'));

    await waitFor(() => expect(onAuthSuccess).toHaveBeenCalledWith({ id: 'u1', email: 'a@b.io' }, 'acc'));
    expect(localStorage.getItem('zelqora_token')).toBe('acc');
  });

  it('shows readable password-policy errors instead of [object Object]', async () => {
    apiFetch.mockImplementation(() =>
      jsonRes({ detail: [{ msg: 'Value error, Password must be at least 12 characters long.' }] }, false, 422)
    );
    render(<AuthModal onClose={vi.fn()} onAuthSuccess={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Create an account' }));
    fireEvent.change(document.querySelector('input[type="email"]'), { target: { value: 'a@b.io' } });
    fireEvent.change(document.querySelector('input[type="password"]'), { target: { value: 'x' } });
    fireEvent.submit(document.querySelector('form'));
    await waitFor(() => expect(screen.getByText('Password must be at least 12 characters long.')).toBeTruthy());
  });

  it('enrolls with the setup key, then shows recovery codes once', async () => {
    const onDone = vi.fn();
    apiFetch.mockImplementation((url, opts) => {
      if (url === '/api/v1/auth/mfa/setup') {
        expect(opts.headers.Authorization).toBe('Bearer enroll-token');
        return jsonRes({ secret: 'JBSWY3DPEHPK3PXP', otpauth_uri: 'otpauth://totp/ZELQORA:a@b.io?secret=JBSWY3DPEHPK3PXP' });
      }
      if (url === '/api/v1/auth/mfa/enable') {
        return jsonRes({ enabled: true, recovery_codes: ['abcde-fghjk', 'mnpqr-stuvw'], session: { access_token: 'acc' } });
      }
      return jsonRes({}, false);
    });

    render(<MfaEnrollment authToken="enroll-token" onDone={onDone} />);
    await waitFor(() => expect(screen.getByText('JBSWY3DPEHPK3PXP')).toBeTruthy());
    fireEvent.change(screen.getByLabelText('Verification code'), { target: { value: '654321' } });
    fireEvent.submit(screen.getByTestId('mfa-enrollment'));

    await waitFor(() => expect(screen.getByTestId('mfa-recovery-codes')).toBeTruthy());
    expect(screen.getByText(/abcde-fghjk/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'I saved my recovery codes' }));
    expect(onDone).toHaveBeenCalledWith(expect.objectContaining({ session: { access_token: 'acc' } }));
  });

  it('org admins see the MFA requirement and per-member 2FA status', async () => {
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/org/members') {
        return jsonRes({
          members: [
            { id: 'u-admin', email: 'admin@acme.io', role: 'admin', is_active: true, mfa_enabled: true },
            { id: 'u-op', email: 'op@acme.io', role: 'operator', is_active: true, mfa_enabled: true },
          ],
        });
      }
      if (url === '/api/v1/org/invites') return jsonRes({ invites: [] });
      if (url === '/api/v1/org/sso/oidc') return jsonRes({ enabled: false });
      if (url === '/api/v1/org/security') return jsonRes({ org_id: 'org-acme', require_mfa: true });
      return jsonRes({}, false);
    });

    const user = { id: 'u-admin', email: 'admin@acme.io', role: 'admin', org_id: 'org-acme' };
    render(<><SignInPage user={user} triggerToast={vi.fn()} /><PeoplePage user={user} triggerToast={vi.fn()} /></>);

    expect(await screen.findByText('Required for everybody')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Make it optional' })).toBeTruthy();
    // Reset is offered for other members, not for yourself.
    expect(await screen.findAllByRole('button', { name: /^Reset / })).toHaveLength(1);
  });
});
