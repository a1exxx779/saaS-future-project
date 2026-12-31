// QA round 4 (QA-021): refresh tokens are single-use and every tab shares them (since v5 item 13, through a cookie the
// scripts can't read). Tabs whose access token expired together each sent the same refresh token, and the refused ones
// signed every tab out.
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

// Found with issue #243, item 2: a page reloaded while it renewed the session signed the user out. The server had used up
// the old token, and the answer with the new cookie went to a page that was gone.
describe('A renewal cut off by a reload', () => {
  const REFRESH = '/api/v1/auth/refresh';
  const refreshes = (fetchImpl) => fetchImpl.mock.calls.filter(([url]) => url === REFRESH);
  /** A server that refuses the first `refused` renewals of this page. */
  const server = (refused, status = 401) => {
    let asked = 0;
    return vi.fn(async (url, init) => {
      if (url === REFRESH) return ++asked > refused ? json({ access_token: 'a2' }) : json({ detail: 'Refresh token has been revoked.' }, status);
      return bearer(init) === 'Bearer a2' ? json({ ok: true }) : json({ detail: 'Unauthorized' }, 401);
    });
  };
  /** Leaves the browser as the page that was reloaded in the middle of its renewal. */
  const cutOff = () => {
    void createApiClient({ fetchImpl: vi.fn((url) => (url === REFRESH ? new Promise(() => {}) : Promise.resolve(json({}, 401)))) }).fetch('/api/v1/clusters');
    return vi.advanceTimersByTimeAsync(0);
  };
  const open = async (fetchImpl, ms) => {
    const answer = createApiClient({ fetchImpl }).fetch('/api/v1/clusters');
    await vi.advanceTimersByTimeAsync(ms);
    return answer;
  };
  let signOut;

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    localStorage.setItem('zelqora_token', 'expired');
    signOut = watchSignOut();
  });
  afterEach(() => {
    signOut.stop();
    vi.useRealTimers();
  });

  it('goes on without the page, for the browser to get the new cookie', async () => {
    const fetchImpl = server(0);
    await open(fetchImpl, 0);
    expect(refreshes(fetchImpl)[0][1].keepalive).toBe(true);
  });

  it.each([[1, 1000], [2, 3000]])('is waited for by the next page, which is refused %i times first', async (refused, ms) => {
    await cutOff();
    const fetchImpl = server(refused);
    expect((await open(fetchImpl, ms)).status).toBe(200);
    expect(refreshes(fetchImpl)).toHaveLength(refused + 1);
    expect(localStorage.getItem('zelqora_token')).toBe('a2');
    expect(signOut.expired).not.toHaveBeenCalled();
  });

  it('is waited for again by a page opened during that wait', async () => {
    await cutOff();
    void createApiClient({ fetchImpl: server(9) }).fetch('/api/v1/clusters');
    await vi.advanceTimersByTimeAsync(500); // it was refused, waits, and is reloaded too
    vi.clearAllTimers();
    expect((await open(server(1), 1000)).status).toBe(200);
    expect(signOut.expired).not.toHaveBeenCalled();
  });

  it('still signs out when the session has really ended, after three refusals', async () => {
    await cutOff();
    const fetchImpl = server(9);
    expect((await open(fetchImpl, 3000)).status).toBe(401);
    expect(refreshes(fetchImpl)).toHaveLength(3);
    expect(signOut.expired).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem('zelqora_token')).toBeNull();
  });

  it('changes nothing for a suspended account, and nothing 30 seconds later: one refusal signs out', async () => {
    await cutOff();
    let fetchImpl = server(9, 403);
    await open(fetchImpl, 0);
    expect(refreshes(fetchImpl)).toHaveLength(1);
    expect(signOut.expired).toHaveBeenCalledTimes(1);

    localStorage.setItem('zelqora_token', 'expired');
    await cutOff();
    vi.setSystemTime(Date.now() + 30_000);
    fetchImpl = server(9);
    await open(fetchImpl, 0);
    expect(refreshes(fetchImpl)).toHaveLength(1);
    expect(signOut.expired).toHaveBeenCalledTimes(2);
  });

  it('is remembered when the browser fails the request while the page closes, and forgotten once an answer came', async () => {
    const failing = vi.fn(async (url) => {
      if (url === REFRESH) throw new TypeError('NetworkError');
      return json({}, 401);
    });
    await open(failing, 0);
    let fetchImpl = server(1);
    expect((await open(fetchImpl, 1000)).status).toBe(200);

    localStorage.setItem('zelqora_token', 'expired');
    fetchImpl = server(9);
    await open(fetchImpl, 0);
    expect(refreshes(fetchImpl)).toHaveLength(1);
    expect(signOut.expired).toHaveBeenCalledTimes(1);
  });

  it('is not tried again after signing out, and uses what another tab got', async () => {
    await cutOff();
    let fetchImpl = server(9);
    let answer = createApiClient({ fetchImpl }).fetch('/api/v1/clusters');
    await vi.advanceTimersByTimeAsync(500);
    localStorage.removeItem('zelqora_token');
    await vi.advanceTimersByTimeAsync(500);
    expect((await answer).status).toBe(401);
    expect(refreshes(fetchImpl)).toHaveLength(1);

    localStorage.setItem('zelqora_token', 'expired');
    fetchImpl = server(9);
    answer = createApiClient({ fetchImpl }).fetch('/api/v1/clusters');
    await vi.advanceTimersByTimeAsync(500);
    localStorage.setItem('zelqora_token', 'a2');
    await vi.advanceTimersByTimeAsync(500);
    expect((await answer).status).toBe(200);
    expect(refreshes(fetchImpl)).toHaveLength(1);
    expect(signOut.expired).not.toHaveBeenCalled();
  });

  it('tries again with the cookie, not with a token kept from before it', async () => {
    localStorage.setItem('zelqora_refresh_token', 'kept');
    await cutOff();
    const fetchImpl = server(1);
    await open(fetchImpl, 1000);
    expect(refreshes(fetchImpl).map(([, init]) => JSON.parse(init.body))).toEqual([{ refresh_token: 'kept' }, {}]);
    expect(localStorage.getItem('zelqora_refresh_token')).toBeNull();
  });
});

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

  it('uses the access token another tab got when its own refresh token was already spent', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    const fetchImpl = vi.fn(async (url, init) => {
      if (url === '/api/v1/auth/refresh') {
        // The other tab spent the cookie's token first and stored its answer; the server refuses this second use.
        localStorage.setItem('zelqora_token', 'a2');
        return json({ detail: 'Refresh token already used' }, 401);
      }
      return bearer(init) === 'Bearer a2' ? json({ ok: true }) : json({ detail: 'Unauthorized' }, 401);
    });

    const res = await createApiClient({ fetchImpl }).fetch('/api/v1/clusters');

    expect(res.status).toBe(200);
    expect(bearer(fetchImpl.mock.calls.at(-1)[1])).toBe('Bearer a2');
    expect(localStorage.getItem('zelqora_token')).toBe('a2');
    expect(signOut.expired).not.toHaveBeenCalled();
  });

  it.each([429, 503])('keeps the session when the refresh is answered %i', async (status) => {
    localStorage.setItem('zelqora_token', 'expired');
    const fetchImpl = vi.fn(async (url) =>
      url === '/api/v1/auth/refresh' ? json({ detail: 'Try later' }, status) : json({ detail: 'Unauthorized' }, 401));

    const res = await createApiClient({ fetchImpl }).fetch('/api/v1/clusters');

    expect(res.status).toBe(401);
    expect(localStorage.getItem('zelqora_token')).toBe('expired');
    expect(signOut.expired).not.toHaveBeenCalled();
  });

  it('retries with the access token another tab stored, without refreshing again', async () => {
    localStorage.setItem('zelqora_token', 'a1');
    const fetchImpl = vi.fn(async (url, init) => {
      if (url === '/api/v1/auth/refresh') return json({ detail: 'Refresh token already used' }, 401);
      if (bearer(init) === 'Bearer a1') {
        // While this request was out, another tab refreshed: a1 is no longer accepted, a2 is.
        localStorage.setItem('zelqora_token', 'a2');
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
    let cookie = 'r1'; // the browser's, sent by both tabs
    const spent = new Set();
    let pairs = 0;
    const fetchImpl = vi.fn(async (url, init) => {
      if (url === '/api/v1/auth/refresh') {
        const token = cookie;
        await Promise.resolve();
        if (spent.has(token)) return json({ detail: 'Refresh token already used' }, 401);
        spent.add(token);
        pairs += 1;
        cookie = `r${pairs + 1}`;
        return json({ access_token: `a${pairs + 1}`, refresh_token: null });
      }
      return bearer(init) === 'Bearer expired' ? json({ detail: 'Unauthorized' }, 401) : json({ ok: true });
    });
    const tabA = createApiClient({ fetchImpl });
    const tabB = createApiClient({ fetchImpl });

    const [a, b] = await Promise.all([tabA.fetch('/api/v1/clusters'), tabB.fetch('/api/v1/incidents')]);

    expect([a.status, b.status]).toEqual([200, 200]);
    expect(fetchImpl.mock.calls.filter(([url]) => url === '/api/v1/auth/refresh')).toHaveLength(1);
    expect(request).toHaveBeenCalledWith('zelqora-session-refresh', expect.any(Function));
    expect(localStorage.getItem('zelqora_token')).toBe('a2');
    expect(signOut.expired).not.toHaveBeenCalled();
  });

  it('still signs out when the refresh token itself is refused and no other tab replaced it', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    const fetchImpl = vi.fn(async () => json({ detail: 'Unauthorized' }, 401));

    const res = await createApiClient({ fetchImpl }).fetch('/api/v1/clusters');

    expect(res.status).toBe(401);
    expect(localStorage.getItem('zelqora_token')).toBeNull();
    expect(signOut.expired).toHaveBeenCalledTimes(1);
  });
});
