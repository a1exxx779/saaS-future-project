// v5 item 13, part A: the refresh token is in a cookie no script can read. The browser app only says that it uses the
// cookie; it never sees or keeps the token.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { createApiClient } from '../api/client';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const REFRESH = '/api/v1/auth/refresh';
const LOGOUT = '/api/v1/auth/logout';
const urls = (fetchImpl) => fetchImpl.mock.calls.map(([url]) => url);
const header = ([, init], name) => new Headers(init?.headers || {}).get(name);
const pending = () => localStorage.getItem('zelqora_sign_out_pending');

/** One lock at a time, as the browser gives it to every tab of the site. */
function useLocks() {
  let last = Promise.resolve();
  Object.defineProperty(navigator, 'locks', {
    value: { request: (_name, fn) => (last = last.then(fn, fn)) },
    configurable: true,
  });
}

beforeEach(() => localStorage.clear());
afterEach(() => { delete navigator.locks; });

describe('what the browser sends and keeps', () => {
  it('asks for the cookie at the sign-in endpoints only', async () => {
    const fetchImpl = vi.fn(async () => json({ access_token: 'a', user: {} }));
    const client = createApiClient({ fetchImpl });
    await client.auth.login('a@example.com', 'pw');
    await client.fetch('/api/v1/auth/mfa/verify', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
    await client.fetch('/api/v1/clusters');
    await client.fetch('https://elsewhere.test/api/v1/auth/login');
    expect(fetchImpl.mock.calls.map((call) => header(call, 'X-Zelqora-Session'))).toEqual(['cookie', 'cookie', null, null]);
    expect(header(fetchImpl.mock.calls[1], 'Content-Type')).toBe('application/json');
  });

  it('keeps no refresh token, even when a server sends one', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    const fetchImpl = vi.fn(async (url) =>
      url === REFRESH ? json({ access_token: 'a2', refresh_token: 'secret' }) : json({}, 401));
    await createApiClient({ fetchImpl }).fetch('/api/v1/clusters');
    expect(JSON.stringify({ ...localStorage })).not.toContain('secret');
  });
});

describe('a browser that signed in before the cookie existed', () => {
  beforeEach(() => {
    localStorage.setItem('zelqora_token', 'a1');
    localStorage.setItem('zelqora_refresh_token', 'kept');
  });

  it('sends the token it kept once, when the app starts, and forgets it', async () => {
    const fetchImpl = vi.fn(async () => json({ access_token: 'a2', refresh_token: null }));
    const client = createApiClient({ fetchImpl });
    await client.settleStoredSession();
    expect(JSON.parse(fetchImpl.mock.calls[0][1].body)).toEqual({ refresh_token: 'kept' });
    expect(localStorage.getItem('zelqora_refresh_token')).toBeNull();
    expect(localStorage.getItem('zelqora_token')).toBe('a2');

    await client.settleStoredSession(); // nothing left to do
    await client.refreshAccessToken();
    expect(urls(fetchImpl)).toEqual([REFRESH, REFRESH]);
    expect(fetchImpl.mock.calls[1][1].body).toBe('{}');
  });

  it.each([429, 503])('keeps it for the next try when the server answers %i', async (status) => {
    await createApiClient({ fetchImpl: vi.fn(async () => json({}, status)) }).settleStoredSession();
    expect(localStorage.getItem('zelqora_refresh_token')).toBe('kept');
    expect(localStorage.getItem('zelqora_token')).toBe('a1');
  });

  it('ends that token too when it signs out', async () => {
    const fetchImpl = vi.fn(async () => json({ ok: true }));
    await createApiClient({ fetchImpl }).auth.logout();
    expect(JSON.parse(fetchImpl.mock.calls[0][1].body)).toEqual({ refresh_token: 'kept' });
    expect(localStorage.length).toBe(0);
  });
});

describe('signing out', () => {
  beforeEach(() => localStorage.setItem('zelqora_token', 'a1'));

  it.each([200, 401])('is done when the server answers %i', async (status) => {
    const fetchImpl = vi.fn(async () => json({}, status));
    await createApiClient({ fetchImpl }).auth.logout();
    expect(urls(fetchImpl)).toEqual([LOGOUT]);
    expect(header(fetchImpl.mock.calls[0], 'Authorization')).toBe('Bearer a1');
    expect(header(fetchImpl.mock.calls[0], 'X-Zelqora-Session')).toBe('cookie');
    expect(fetchImpl.mock.calls[0][1].keepalive).toBe(true); // the tab may be closed right after
    expect(localStorage.length).toBe(0);
  });

  it.each([
    ['cannot be reached', async () => { throw new TypeError('Failed to fetch'); }],
    ['answers 503', async () => json({}, 503)],
  ])('is finished on the next visit when the server %s, as only the server can remove the cookie', async (_, answer) => {
    await createApiClient({ fetchImpl: vi.fn(answer) }).auth.logout();
    expect(localStorage.getItem('zelqora_token')).toBeNull(); // signed out here all the same
    expect(pending()).toBe('1');

    const nextVisit = vi.fn(async () => json({ ok: true }));
    await createApiClient({ fetchImpl: nextVisit }).settleStoredSession();
    expect(urls(nextVisit)).toEqual([LOGOUT]);
    expect(pending()).toBeNull();
  });

  it('never ends the session of somebody who signed in since', async () => {
    localStorage.setItem('zelqora_sign_out_pending', '1');
    const fetchImpl = vi.fn(async () => json({ ok: true }));
    await createApiClient({ fetchImpl }).settleStoredSession();
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it('makes a sign-in wait, so its cookie is not the one removed', async () => {
    let finishSignOut;
    const order = [];
    const fetchImpl = vi.fn(async (url) => {
      order.push(`sent ${url}`);
      if (url === LOGOUT) await new Promise((resolve) => { finishSignOut = resolve; });
      order.push(`answered ${url}`);
      return json({ access_token: 'a2', user: {} });
    });
    const client = createApiClient({ fetchImpl });
    const signedOut = client.auth.logout();
    const signedIn = client.auth.login('a@example.com', 'pw');
    await vi.waitFor(() => expect(finishSignOut).toBeTypeOf('function'));
    finishSignOut();
    await Promise.all([signedOut, signedIn]);
    expect(order).toEqual([`sent ${LOGOUT}`, `answered ${LOGOUT}`, 'sent /api/v1/auth/login', 'answered /api/v1/auth/login']);
  });

  it('does not hold up a sign-in for more than ten seconds', async () => {
    vi.useFakeTimers();
    try {
      const fetchImpl = vi.fn((url) => (url === LOGOUT ? new Promise(() => {}) : Promise.resolve(json({ access_token: 'a2', user: {} }))));
      const client = createApiClient({ fetchImpl });
      void client.auth.logout();
      const signedIn = client.auth.login('a@example.com', 'pw');
      await vi.advanceTimersByTimeAsync(9_000);
      expect(urls(fetchImpl)).toEqual([LOGOUT]);
      await vi.advanceTimersByTimeAsync(1_000);
      expect((await signedIn).access_token).toBe('a2');
    } finally {
      vi.useRealTimers();
    }
  });

  it.each([401, 403])('also happens on the server when a refresh is refused (%i), so its cookie goes', async (status) => {
    useLocks();
    const fetchImpl = vi.fn(async (url) => json({}, url === REFRESH ? status : url === LOGOUT ? 200 : 401));
    await createApiClient({ fetchImpl }).fetch('/api/v1/clusters');
    await vi.waitFor(() => expect(urls(fetchImpl)).toEqual(['/api/v1/clusters', REFRESH, LOGOUT]));
    await vi.waitFor(() => expect(localStorage.length).toBe(0));
  });

  it('is not undone by a refresh that was under way, and ends the session that refresh got', async () => {
    useLocks();
    let answerRefresh;
    let cookie = 'r1';
    const ended = [];
    const fetchImpl = vi.fn(async (url) => {
      if (url === REFRESH) {
        await new Promise((resolve) => { answerRefresh = resolve; });
        cookie = 'r2';
        return json({ access_token: 'a2' });
      }
      if (url === LOGOUT) ended.push(cookie);
      return json({}, url === LOGOUT ? 200 : 401);
    });
    const client = createApiClient({ fetchImpl });
    const request = client.fetch('/api/v1/clusters');
    await vi.waitFor(() => expect(answerRefresh).toBeTypeOf('function'));
    const signedOut = client.auth.logout();
    answerRefresh();
    await Promise.all([request, signedOut]);
    expect(ended).toEqual(['r2']);
    expect(localStorage.length).toBe(0);
  });
});
