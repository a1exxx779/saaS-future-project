import { afterEach, describe, expect, it, vi } from 'vitest';
import { request } from '../api/request';

const answer = (body: string, status = 200) => vi.fn(async (_url: string, _init?: RequestInit) => new Response(body, { status, headers: { 'Content-Type': 'application/json' } }));

describe('request', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('sends the body as JSON and gives back the answer', async () => {
    const fetchMock = answer('{"id":"rb-1"}');
    vi.stubGlobal('fetch', fetchMock);
    expect(await request('/api/v1/runbooks', 'Could not save.', 'POST', { name: 'Restart' })).toEqual({ id: 'rb-1' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toContain('/api/v1/runbooks');
    expect(init).toMatchObject({ method: 'POST', body: '{"name":"Restart"}' });
  });

  it('throws the server’s reason', async () => {
    vi.stubGlobal('fetch', answer('{"detail":"That name is taken."}', 409));
    await expect(request('/x', 'Could not save.', 'PUT', {})).rejects.toThrow('That name is taken.');
  });

  it('throws the fallback when the answer can’t be read, or never comes', async () => {
    vi.stubGlobal('fetch', answer('<html>Bad gateway</html>', 502));
    await expect(request('/x', 'Could not delete it.', 'DELETE')).rejects.toThrow('Could not delete it.');
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch'); }));
    await expect(request('/x', 'Could not delete it.', 'DELETE')).rejects.toThrow('Could not delete it.');
  });
});
