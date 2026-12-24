// v4 item 16, part C: the API client's session and error paths, which every page depends on.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { createApiClient, ApiError } from '../api/client';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const authHeader = (call) => new Headers(call[1].headers).get('Authorization');

describe('API client: sessions', () => {
  beforeEach(() => localStorage.clear());

  it('signs the user out when the refresh is refused, and returns the original 401', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    localStorage.setItem('zelqora_refresh_token', 'revoked');
    const expired = vi.fn();
    window.addEventListener('zelqora:session-expired', expired);
    try {
      const fetchImpl = vi.fn()
        .mockResolvedValueOnce(json({ detail: 'Unauthorized' }, 401))
        .mockResolvedValueOnce(json({ detail: 'Refresh token revoked' }, 401));
      const client = createApiClient({ fetchImpl });

      await expect(client.get('/api/v1/clusters')).rejects.toMatchObject({ status: 401, message: 'Unauthorized' });
      expect(fetchImpl).toHaveBeenCalledTimes(2);
      expect(localStorage.getItem('zelqora_token')).toBeNull();
      expect(localStorage.getItem('zelqora_refresh_token')).toBeNull();
      expect(expired).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener('zelqora:session-expired', expired);
    }
  });

  it('does not try to refresh without a refresh token', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    const fetchImpl = vi.fn().mockResolvedValue(json({ detail: 'Unauthorized' }, 401));
    const client = createApiClient({ fetchImpl });

    const res = await client.fetch('/api/v1/clusters');
    expect(res.status).toBe(401);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it('treats a refresh that fails on the network as no session, without signing out', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    localStorage.setItem('zelqora_refresh_token', 'still-valid');
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(json({}, 401))
      .mockRejectedValueOnce(new TypeError('Failed to fetch'));
    const client = createApiClient({ fetchImpl });

    const res = await client.fetch('/api/v1/clusters');
    expect(res.status).toBe(401);
    // A network blip is not a revoked session: the refresh token stays for the next try.
    expect(localStorage.getItem('zelqora_refresh_token')).toBe('still-valid');
  });

  it('changes the password and keeps the new session', async () => {
    localStorage.setItem('zelqora_token', 'old');
    localStorage.setItem('zelqora_refresh_token', 'r-old');
    const fetchImpl = vi.fn().mockResolvedValue(json({ access_token: 'new', refresh_token: 'r-new', user: {} }));
    const session = await createApiClient({ fetchImpl }).auth.changePassword('Old-1', 'New-1');
    expect(session.access_token).toBe('new');
    expect(authHeader(fetchImpl.mock.calls[0])).toBe('Bearer old');
    expect(JSON.parse(fetchImpl.mock.calls[0][1].body)).toEqual({ current_password: 'Old-1', password: 'New-1' });
    expect([localStorage.getItem('zelqora_token'), localStorage.getItem('zelqora_refresh_token')]).toEqual(['new', 'r-new']);
  });

  it('refreshes an expired session before it changes the password, and keeps the session when that is refused', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    localStorage.setItem('zelqora_refresh_token', 'r1');
    const fetchImpl = vi.fn(async (url, init) => {
      if (url === '/api/v1/auth/refresh') return json({ access_token: 'fresh', refresh_token: 'r2' });
      return authHeader([url, init]) === 'Bearer fresh' ? json({ detail: "That isn't your current password." }, 400) : json({}, 401);
    });
    await expect(createApiClient({ fetchImpl }).auth.changePassword('Wrong-1', 'New-1')).rejects.toMatchObject({
      status: 400,
      message: "That isn't your current password.",
    });
    expect(localStorage.getItem('zelqora_token')).toBe('fresh');
  });

  it('a request refused while the password changes waits for the new session instead of signing out', async () => {
    // The browser's lock, shared by every tab: one holder at a time.
    let last = Promise.resolve();
    vi.stubGlobal('navigator', { locks: { request: (_name, fn) => (last = last.then(fn, fn)) } });
    const expired = vi.fn();
    window.addEventListener('zelqora:session-expired', expired);
    try {
      localStorage.setItem('zelqora_token', 'old');
      localStorage.setItem('zelqora_refresh_token', 'r-old');
      let answerChange;
      const changed = new Promise((resolve) => { answerChange = resolve; });
      const fetchImpl = vi.fn(async (url, init) => {
        if (url === '/api/v1/auth/password/change') {
          await changed;
          return json({ access_token: 'new', refresh_token: 'r-new', user: {} });
        }
        if (url === '/api/v1/auth/refresh') return json({ detail: 'revoked' }, 401); // the old session has ended
        return authHeader([url, init]) === 'Bearer new' ? json({ ok: true }) : json({}, 401);
      });
      const client = createApiClient({ fetchImpl });
      const change = client.auth.changePassword('Old-1', 'New-1');
      const background = client.fetch('/api/v1/clusters'); // the server already refuses the old token
      await new Promise((resolve) => setTimeout(resolve, 20));
      answerChange();
      await change;
      expect((await background).status).toBe(200);
      expect(expired).not.toHaveBeenCalled();
      expect(localStorage.getItem('zelqora_token')).toBe('new');
    } finally {
      window.removeEventListener('zelqora:session-expired', expired);
      vi.unstubAllGlobals();
    }
  });

  it('shares one refresh between requests that get a 401 at the same time', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    localStorage.setItem('zelqora_refresh_token', 'r1');
    let releaseRefresh;
    const refreshGate = new Promise((resolve) => { releaseRefresh = resolve; });
    const fetchImpl = vi.fn(async (url, init) => {
      if (url === '/api/v1/auth/refresh') {
        await refreshGate;
        return json({ access_token: 'fresh', refresh_token: 'r2' });
      }
      return authHeader([url, init]) === 'Bearer fresh' ? json({ ok: url }) : json({}, 401);
    });
    const client = createApiClient({ fetchImpl });

    const pending = Promise.all([client.get('/api/v1/clusters'), client.get('/api/v1/alerts')]);
    await vi.waitFor(() => expect(fetchImpl.mock.calls.filter(([u]) => u === '/api/v1/auth/refresh')).toHaveLength(1));
    releaseRefresh();

    expect(await pending).toEqual([{ ok: '/api/v1/clusters' }, { ok: '/api/v1/alerts' }]);
    expect(fetchImpl.mock.calls.filter(([u]) => u === '/api/v1/auth/refresh')).toHaveLength(1);
    expect(localStorage.getItem('zelqora_refresh_token')).toBe('r2');
  });

  it('retries only once: a second 401 after a refresh is returned, not refreshed again', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    localStorage.setItem('zelqora_refresh_token', 'r1');
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(json({}, 401))
      .mockResolvedValueOnce(json({ access_token: 'fresh' }))
      .mockResolvedValueOnce(json({ detail: 'Still unauthorized' }, 401));
    const client = createApiClient({ fetchImpl });

    const res = await client.fetch('/api/v1/clusters');
    expect(res.status).toBe(401);
    expect(fetchImpl).toHaveBeenCalledTimes(3);
  });

  it('never refreshes for the logout call or the public auth endpoints', async () => {
    localStorage.setItem('zelqora_token', 'expired');
    localStorage.setItem('zelqora_refresh_token', 'r1');
    const fetchImpl = vi.fn().mockResolvedValue(json({ detail: 'nope' }, 401));
    const client = createApiClient({ fetchImpl });

    await client.auth.logout('r1');
    await expect(client.auth.login('a@example.com', 'pw')).rejects.toBeInstanceOf(ApiError);
    expect(fetchImpl.mock.calls.map(([u]) => u)).toEqual(['/api/v1/auth/logout', '/api/v1/auth/login']);
  });

  it('keeps an Authorization header the caller set, and adds none outside /api/v1/', async () => {
    localStorage.setItem('zelqora_token', 'session');
    const fetchImpl = vi.fn().mockResolvedValue(json({}));
    const client = createApiClient({ fetchImpl });

    await client.fetch('/api/v1/clusters', { headers: { Authorization: 'Bearer stream-token' } });
    await client.fetch('/health');
    expect(authHeader(fetchImpl.mock.calls[0])).toBe('Bearer stream-token');
    expect(authHeader(fetchImpl.mock.calls[1])).toBeNull();
  });

  // A Request's or URL's address is always absolute, so the client never treats one as an API call and adds no
  // token: the app passes path strings. This pins that down, so a token can't start going to another origin.
  it('adds no token to Request or URL inputs, whose addresses are absolute', async () => {
    localStorage.setItem('zelqora_token', 'session');
    const fetchImpl = vi.fn().mockResolvedValue(json({}));
    const client = createApiClient({ fetchImpl });

    await client.fetch(new Request('http://127.0.0.1/api/v1/clusters', { headers: { 'X-Trace': '1' } }));
    await client.fetch(new URL('http://127.0.0.1/api/v1/clusters'));
    expect(fetchImpl.mock.calls[0][1].headers).toBeUndefined();
    expect(fetchImpl.mock.calls[1][1].headers).toBeUndefined();
  });
});

describe('API client: responses and errors', () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.restoreAllMocks());

  it.each([
    [{ detail: 'Cluster not found' }, 'Cluster not found'],
    [{ message: 'Rate limited' }, 'Rate limited'],
    [{ error: 'Bad gateway' }, 'Bad gateway'],
    [{ unrelated: true }, 'HTTP 502'],
  ])('takes the error message from %j', async (body, message) => {
    const client = createApiClient({ fetchImpl: vi.fn().mockResolvedValue(json(body, 502)) });
    const err = await client.get('/api/v1/x').catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ name: 'ApiError', status: 502, message, data: body });
  });

  it('reads a JSON body sent without a JSON content type, and keeps plain text as text', async () => {
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(new Response('{"a":1}', { status: 200 }))
      .mockResolvedValueOnce(new Response('upstream timed out', { status: 504 }))
      .mockResolvedValueOnce(new Response('', { status: 200 }));
    const client = createApiClient({ fetchImpl });

    expect(await client.get('/api/v1/a')).toEqual({ a: 1 });
    await expect(client.get('/api/v1/b')).rejects.toMatchObject({ status: 504, message: 'HTTP 504', data: 'upstream timed out' });
    expect(await client.get('/api/v1/c')).toBeNull();
  });

  it('treats a broken JSON body as no data', async () => {
    const res = new Response('{not json', { status: 500, headers: { 'Content-Type': 'application/json' } });
    const client = createApiClient({ fetchImpl: vi.fn().mockResolvedValue(res) });
    await expect(client.get('/api/v1/x')).rejects.toMatchObject({ status: 500, message: 'HTTP 500', data: null });
  });

  it('sends JSON bodies with the method and content type, and passes strings through', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(json({}));
    const client = createApiClient({ fetchImpl });

    await client.post('/api/v1/a', { x: 1 });
    await client.put('/api/v1/b', 'raw-body', { headers: { 'Content-Type': 'text/plain' } });
    await client.patch('/api/v1/c', { y: 2 });
    await client.delete('/api/v1/d');
    await client.post('/api/v1/e');

    const [post, put, patch, del, empty] = fetchImpl.mock.calls.map(([, init]) => init);
    expect(post).toMatchObject({ method: 'POST', body: '{"x":1}' });
    expect(new Headers(post.headers).get('Content-Type')).toBe('application/json');
    expect(put).toMatchObject({ method: 'PUT', body: 'raw-body' });
    expect(new Headers(put.headers).get('Content-Type')).toBe('text/plain');
    expect(patch).toMatchObject({ method: 'PATCH', body: '{"y":2}' });
    expect(del.method).toBe('DELETE');
    expect(empty.body).toBeUndefined();
    expect(new Headers(empty.headers).has('Content-Type')).toBe(false);
  });

  it('calls the cluster and account endpoints it names', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(json([]));
    const client = createApiClient({ fetchImpl });

    await client.clusters.list();
    await client.clusters.discover();
    await client.clusters.validate({ name: 'a' });
    await client.clusters.create({ name: 'a' });
    await client.clusters.remove('cluster-1');
    await client.auth.me();
    await client.auth.streamToken();
    await client.auth.register({ email: 'a@example.com' });

    expect(fetchImpl.mock.calls.map(([u, i]) => `${i.method} ${u}`)).toEqual([
      'GET /api/v1/clusters',
      'GET /api/v1/clusters/discover',
      'POST /api/v1/clusters/validate',
      'POST /api/v1/clusters',
      'DELETE /api/v1/clusters/cluster-1',
      'GET /api/v1/auth/me',
      'POST /api/v1/auth/stream-token',
      'POST /api/v1/auth/register',
    ]);
  });
});
