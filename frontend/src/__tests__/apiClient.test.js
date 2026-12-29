import { describe, it, expect, beforeEach, vi } from 'vitest';
import { createApiClient, ApiError } from '../api/client';

describe('createApiClient', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('attaches Bearer token for protected /api/v1/ endpoints', async () => {
    localStorage.setItem('zelqora_token', 'abc-token');
    const mockFetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    const client = createApiClient({ fetchImpl: mockFetch });

    const data = await client.get('/api/v1/clusters');
    expect(data).toEqual({ ok: true });

    const [, init] = mockFetch.mock.calls[0];
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer abc-token');
  });

  it('does not attach Bearer token on public auth endpoints', async () => {
    localStorage.setItem('zelqora_token', 'stale-token');
    const mockFetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ access_token: 'new' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    const client = createApiClient({ fetchImpl: mockFetch });

    await client.auth.login('user@example.com', 'secret');
    const [, init] = mockFetch.mock.calls[0];
    expect(new Headers(init.headers).has('Authorization')).toBe(false);
  });

  it('refreshes token on 401 and retries once', async () => {
    localStorage.setItem('zelqora_token', 'expired-token');

    const mockFetch = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Unauthorized' }), { status: 401 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ access_token: 'fresh-token', refresh_token: null }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ clusters: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      );

    const client = createApiClient({ fetchImpl: mockFetch });
    const result = await client.get('/api/v1/clusters');

    expect(result).toEqual({ clusters: [] });
    expect(mockFetch).toHaveBeenCalledTimes(3);
    expect(localStorage.getItem('zelqora_token')).toBe('fresh-token');
    const [refreshUrl, refresh] = mockFetch.mock.calls[1];
    expect([refreshUrl, refresh.method, refresh.body]).toEqual(['/api/v1/auth/refresh', 'POST', '{}']); // the cookie holds the token
    expect(new Headers(refresh.headers).get('X-Zelqora-Session')).toBe('cookie');

    const retryHeaders = new Headers(mockFetch.mock.calls[2][1].headers);
    expect(retryHeaders.get('Authorization')).toBe('Bearer fresh-token');
  });

  it('throws ApiError on non-ok JSON response', async () => {
    const mockFetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Cluster not found' }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      })
    );
    const client = createApiClient({ fetchImpl: mockFetch });

    await expect(client.get('/api/v1/clusters/missing')).rejects.toMatchObject({
      name: 'ApiError',
      status: 404,
      message: 'Cluster not found',
    });
    expect(new ApiError('x', 400)).toBeInstanceOf(Error);
  });
});
