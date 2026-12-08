import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import AuthModal from '../components/AuthModal';

vi.mock('../api/client', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '../api/client';

const jsonRes = (body, ok = true) => Promise.resolve({ ok, status: ok ? 200 : 500, json: () => Promise.resolve(body) });

describe('Demo admin sign-in is dev-only', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows the demo button when the backend reports demo_login: true', async () => {
    apiFetch.mockImplementation((url) => (url === '/api/v1/auth/options' ? jsonRes({ demo_login: true }) : jsonRes({}, false)));
    render(<AuthModal onClose={vi.fn()} onAuthSuccess={vi.fn()} />);
    await waitFor(() => expect(screen.getByTestId('demo-login-button')).toBeTruthy());
  });

  it.each([
    ['demo_login: false', () => jsonRes({ demo_login: false })],
    ['an error response', () => jsonRes({}, false)],
    ['a network failure', () => Promise.reject(new Error('offline'))],
  ])('hides the demo button on %s', async (_label, optionsResponse) => {
    apiFetch.mockImplementation((url) => (url === '/api/v1/auth/options' ? optionsResponse() : jsonRes({}, false)));
    render(<AuthModal onClose={vi.fn()} onAuthSuccess={vi.fn()} />);
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith('/api/v1/auth/options'));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId('demo-login-button')).toBeNull();
    expect(screen.queryByText(/Quick Demo Admin/)).toBeNull();
  });
});
