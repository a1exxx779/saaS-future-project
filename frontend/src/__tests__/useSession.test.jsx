// v4 item 16, part D: the session hook App.tsx uses (the paths App.test does not reach).
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../utils/audioFx', () => ({ soundFx: { playClick: vi.fn() } }));

import { useSession, OIDC_CALLBACK_PATH } from '../hooks/useSession';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const renderSession = (toast, path = '/') =>
  renderHook(() => useSession(toast), {
    wrapper: ({ children }) => <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>,
  });

const storeSession = (user = { email: 'ana@example.com', role: 'viewer' }) => {
  localStorage.setItem('zelqora_token', 'tok');
  localStorage.setItem('zelqora_user', JSON.stringify(user));
};

describe('useSession', () => {
  let toast;
  beforeEach(() => {
    localStorage.clear();
    toast = vi.fn();
  });
  afterEach(() => vi.unstubAllGlobals());

  it('starts signed out with nothing stored, and asks the server nothing', () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderSession(toast);
    expect(result.current.user).toBeNull();
    expect(result.current.token).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('ignores a stored user that is not JSON', () => {
    localStorage.setItem('zelqora_user', '{broken');
    vi.stubGlobal('fetch', vi.fn());
    const { result } = renderSession(toast);
    expect(result.current.user).toBeNull();
  });

  it('keeps the session when the server cannot be reached', async () => {
    storeSession();
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderSession(toast);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(result.current.token).toBe('tok');
    expect(result.current.user).toEqual({ email: 'ana@example.com', role: 'viewer' });
    expect(localStorage.getItem('zelqora_token')).toBe('tok');
  });

  it('keeps the stored user when /auth/me answers without a user', async () => {
    storeSession();
    const fetchMock = vi.fn().mockResolvedValue(new Response('not json', { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderSession(toast);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(result.current.user).toEqual({ email: 'ana@example.com', role: 'viewer' });
  });

  it('keeps the session on a server error from /auth/me', async () => {
    storeSession();
    const fetchMock = vi.fn().mockResolvedValue(json({ detail: 'boom' }, 500));
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderSession(toast);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(result.current.token).toBe('tok');
  });

  it('drops an /auth/me answer that arrives after unmount', async () => {
    storeSession();
    let answer;
    vi.stubGlobal('fetch', vi.fn(() => new Promise((resolve) => { answer = resolve; })));
    const { unmount } = renderSession(toast);
    await waitFor(() => expect(answer).toBeTypeOf('function'));
    unmount();
    await act(async () => answer(json({ email: 'ana@example.com', role: 'admin' })));
    expect(JSON.parse(localStorage.getItem('zelqora_user')).role).toBe('viewer');
  });

  it('signedIn sets the user and token and welcomes them', () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ email: 'bo@example.com', full_name: 'Bo' })));
    const { result } = renderSession(toast);
    act(() => result.current.signedIn({ email: 'bo@example.com', full_name: 'Bo' }, 'jwt'));
    expect(result.current.token).toBe('jwt');
    expect(result.current.user.full_name).toBe('Bo');
    expect(toast).toHaveBeenCalledWith('Welcome back to ZELQORA, Bo!', 'success');
    act(() => result.current.signedIn({ email: 'cy@example.com' }, 'jwt2'));
    expect(toast).toHaveBeenLastCalledWith('Welcome back to ZELQORA, cy@example.com!', 'success');
  });

  it('logs out in this browser even when the server cannot be reached', async () => {
    storeSession();
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderSession(toast);
    await act(async () => result.current.logout());
    expect(result.current.user).toBeNull();
    expect(result.current.token).toBeNull();
    expect(localStorage.getItem('zelqora_token')).toBeNull();
    expect(toast).toHaveBeenCalledWith('Logged out successfully.', 'info');
  });

  it('shows the sign-in screen at once, without waiting for the server', async () => {
    storeSession();
    let answer;
    vi.stubGlobal('fetch', vi.fn(() => new Promise((resolve) => { answer = resolve; })));
    const { result } = renderSession(toast);
    let ended;
    act(() => { ended = result.current.logout(); });
    expect(result.current.user).toBeNull();
    expect(toast).toHaveBeenCalledWith('Logged out successfully.', 'info');
    await act(async () => { answer(json({ ok: true })); await ended; });
  });

  it('settles what an earlier visit left when the app starts', async () => {
    localStorage.setItem('zelqora_sign_out_pending', '1');
    const fetchMock = vi.fn().mockResolvedValue(json({ ok: true }));
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderSession(toast);
    await waitFor(() => expect(localStorage.getItem('zelqora_sign_out_pending')).toBeNull());
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['/api/v1/auth/logout']);
    expect(result.current.user).toBeNull();
  });

  it('does not call the server to log out when there is no session', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderSession(toast);
    await act(async () => result.current.logout());
    expect(fetchMock).not.toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith('Logged out successfully.', 'info');
  });

  it('reports an SSO callback the server answers without tokens', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('not json', { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    renderSession(toast, `${OIDC_CALLBACK_PATH}?code=c1&state=session-test-1`);
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith('OIDC SSO Error: OIDC callback verification failed.', 'error')
    );
    expect(localStorage.getItem('zelqora_token')).toBeNull();
  });

  it('signs in through SSO', async () => {
    const fetchMock = vi.fn((url) =>
      String(url).includes('/oidc/callback')
        ? Promise.resolve(json({ access_token: 'sso', user: { email: 'dee@example.com' } }))
        : Promise.resolve(json({ email: 'dee@example.com' }))
    );
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderSession(toast, `${OIDC_CALLBACK_PATH}?code=c2&state=session-test-2`);
    await waitFor(() => expect(result.current.token).toBe('sso'));
    expect(localStorage.getItem('zelqora_token')).toBe('sso');
    expect(toast).toHaveBeenCalledWith('Signed in via SSO as dee@example.com', 'success');
  });

  it('ignores an SSO callback without a code or state', () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    renderSession(toast, `${OIDC_CALLBACK_PATH}?code=only-code`);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(toast).not.toHaveBeenCalled();
  });
});
