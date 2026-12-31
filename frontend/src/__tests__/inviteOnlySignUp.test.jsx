import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import AuthModal from '../components/AuthModal';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';

const jsonRes = (body, ok = true) => Promise.resolve({ ok, status: ok ? 200 : 403, json: () => Promise.resolve(body) });

function openModal(options, props = {}) {
  apiFetch.mockImplementation((url) => (url === '/api/v1/auth/options' ? jsonRes(options) : jsonRes({})));
  render(<AuthModal onClose={vi.fn()} onAuthSuccess={vi.fn()} {...props} />);
}

describe('Signing up where accounts are by invitation only', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('says so and asks for the invite token', async () => {
    openModal({ demo_login: false, invite_only: true });
    fireEvent.click(screen.getByRole('button', { name: 'Create an account' }));
    expect(await screen.findByText(/by invitation only/)).toBeInTheDocument();
    expect(screen.getByLabelText('Organization invite token')).toBeRequired();
    expect(screen.queryByText('(optional)')).toBeNull();
  });

  it('says nothing about it on the sign-in form', async () => {
    openModal({ demo_login: false, invite_only: true });
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith('/api/v1/auth/options'));
    expect(screen.queryByText(/by invitation only/)).toBeNull();
  });

  it('asks somebody who opened their invite for nothing more', async () => {
    openModal({ invite_only: true }, { emailLink: { kind: 'invite', token: 'zq_inv_x', email: 'ana@acme.test' } });
    expect(await screen.findByText(/You were invited to an organization/)).toBeInTheDocument();
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith('/api/v1/auth/options'));
    expect(screen.queryByText(/by invitation only/)).toBeNull();
    expect(screen.queryByLabelText(/Organization invite token/)).toBeNull();
  });

  it('leaves the token optional everywhere else', async () => {
    openModal({ demo_login: false, invite_only: false });
    fireEvent.click(screen.getByRole('button', { name: 'Create an account' }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith('/api/v1/auth/options'));
    expect(screen.getByLabelText('Organization invite token (optional)')).not.toBeRequired();
    expect(screen.queryByText(/by invitation only/)).toBeNull();
  });
});
