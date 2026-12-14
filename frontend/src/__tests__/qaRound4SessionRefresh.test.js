// QA round 4 (QA-021): refresh tokens are single-use and every tab shares them through localStorage. Tabs whose
// access token expired together each sent the same refresh token, and the refused ones signed every tab out.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { createApiClient } from '../api/client';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const bearer = (init) => new Headers(init?.headers || {}).get('Authorization');

function watchSignOut() {
  const expired = vi.fn();
  window.addEventListener('zelqora:session-expired', expired);
  return { expired, stop: () => window.removeEventListener('zelqora:session-expired', expired) };
}

describe('Session refresh shared by several tabs (QA-021)', () => {
  let signOut;

  beforeEach(() => {
    localStorage.clear();
    signOut = watchSignOut();
  });

  afterEach(() => {
    signOut.stop();
    delete navigator.locks;
  });

  it('uses the pair another tab got when its own refresh token was already spent', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    localStorage.setItem('zelqora_refresh_token', 'r1');
    const fetchImpl = vi.fn(async (url, init) => {
      if (url === '/api/v1/auth/refresh') {
        // The other tab spent r1 first and stored its new pair; the server refuses this second use of r1.
        localStorage.setItem('zelqora_token', 'a2');
        localStorage.setItem('zelqora_refresh_token', 'r2');
        return json({ detail: 'Refresh token already used' }, 401);
      }
      return bearer(init) === 'Bearer a2' ? json({ ok: true }) : json({ detail: 'Unauthorized' }, 401);
    });

    const res = await createApiClient({ fetchImpl }).fetch('/api/v1/clusters');

    expect(res.status).toBe(200);
    expect(bearer(fetchImpl.mock.calls.at(-1)[1])).toBe('Bearer a2');
    expect(localStorage.getItem('zelqora_refresh_token')).toBe('r2');
    expect(signOut.expired).not.toHaveBeenCalled();
  });

  it.each([429, 503])('keeps the session when the refresh is answered %i', async (status) => {
    localStorage.setItem('zelqora_token', 'expired');
    localStorage.setItem('zelqora_refresh_token', 'r1');
    const fetchImpl = vi.fn(async (url) =>
      url === '/api/v1/auth/refresh' ? json({ detail: 'Try later' }, status) : json({ detail: 'Unauthorized' }, 401));

    const res = await createApiClient({ fetchImpl }).fetch('/api/v1/clusters');

    expect(res.status).toBe(401);
    expect(localStorage.getItem('zelqora_token')).toBe('expired');
    expect(localStorage.getItem('zelqora_refresh_token')).toBe('r1');
    expect(signOut.expired).not.toHaveBeenCalled();
  });

  it('retries with the access token another tab stored, without refreshing again', async () => {
    localStorage.setItem('zelqora_token', 'a1');
    localStorage.setItem('zelqora_refresh_token', 'r1');
    const fetchImpl = vi.fn(async (url, init) => {
      if (url === '/api/v1/auth/refresh') return json({ detail: 'Refresh token already used' }, 401);
      if (bearer(init) === 'Bearer a1') {
        // While this request was out, another tab refreshed: a1 is no longer accepted, a2 is.
        localStorage.setItem('zelqora_token', 'a2');
        localStorage.setItem('zelqora_refresh_token', 'r2');
        return json({ detail: 'Unauthorized' }, 401);
      }
      return bearer(init) === 'Bearer a2' ? json({ ok: true }) : json({ detail: 'Unauthorized' }, 401);
    });

    const res = await createApiClient({ fetchImpl }).fetch('/api/v1/clusters');

    expect(res.status).toBe(200);
    expect(fetchImpl.mock.calls.filter(([url]) => url === '/api/v1/auth/refresh')).toHaveLength(0);
    expect(signOut.expired).not.toHaveBeenCalled();
  });

  it('makes two tabs refresh one at a time: one refresh, both requests succeed, nobody is signed out', async () => {
    // The Web Locks API, one lock at a time, as the browser gives it to every tab of the site.
    let tail = Promise.resolve();
    const request = vi.fn((name, fn) => {
      const run = tail.then(() => fn());
      tail = run.catch(() => {});
      return run;
    });
    Object.defineProperty(navigator, 'locks', { value: { request }, configurable: true });

    localStorage.setItem('zelqora_token', 'expired');
    localStorage.setItem('zelqora_refresh_token', 'r1');
    const spent = new Set();
    let pairs = 0;
    const fetchImpl = vi.fn(async (url, init) => {
      if (url === '/api/v1/auth/refresh') {
        const { refresh_token: token } = JSON.parse(init.body);
        if (spent.has(token)) return json({ detail: 'Refresh token already used' }, 401);
        spent.add(token);
        pairs += 1;
        return json({ access_token: `a${pairs + 1}`, refresh_token: `r${pairs + 1}` });
      }
      return bearer(init) === 'Bearer expired' ? json({ detail: 'Unauthorized' }, 401) : json({ ok: true });
    });
    const tabA = createApiClient({ fetchImpl });
    const tabB = createApiClient({ fetchImpl });

    const [a, b] = await Promise.all([tabA.fetch('/api/v1/clusters'), tabB.fetch('/api/v1/incidents')]);

    expect([a.status, b.status]).toEqual([200, 200]);
    expect(fetchImpl.mock.calls.filter(([url]) => url === '/api/v1/auth/refresh')).toHaveLength(1);
    expect(request).toHaveBeenCalledWith('zelqora-session-refresh', expect.any(Function));
    expect(localStorage.getItem('zelqora_refresh_token')).toBe('r2');
    expect(signOut.expired).not.toHaveBeenCalled();
  });

  it('still signs out when the refresh token itself is refused and no other tab replaced it', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    localStorage.setItem('zelqora_refresh_token', 'revoked');
    const fetchImpl = vi.fn(async () => json({ detail: 'Unauthorized' }, 401));

    const res = await createApiClient({ fetchImpl }).fetch('/api/v1/clusters');

    expect(res.status).toBe(401);
    expect(localStorage.getItem('zelqora_refresh_token')).toBeNull();
    expect(signOut.expired).toHaveBeenCalledTimes(1);
  });
});
