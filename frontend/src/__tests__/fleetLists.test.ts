// v5 item 4: the fleet lists' requests, and what each failure says.
import { describe, it, expect, vi, beforeEach } from 'vitest';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal<object>()), apiFetch: vi.fn() }));

import { apiFetch } from '../api/client';
import { fetchFleetList, getJson } from '../api/fleetLists';

const answer = (body: string, status = 200) => vi.mocked(apiFetch).mockResolvedValueOnce(new Response(body, { status }));

beforeEach(() => vi.mocked(apiFetch).mockReset());

describe('fetchFleetList', () => {
  it('sends only the filters that are set, encoded', async () => {
    answer('{"total": 0, "items": []}');
    expect(await fetchFleetList('failing-pods', { q: 'a&b', namespace: '', workload: undefined, limit: 50 })).toEqual({ total: 0, items: [] });
    expect(apiFetch).toHaveBeenCalledWith('/api/v1/fleet/failing-pods?q=a%26b&limit=50');
  });

  it('refuses an answer that is not a list, rather than showing it as empty', async () => {
    answer('{}');
    await expect(fetchFleetList('nodes')).rejects.toThrow("the server's answer couldn't be read.");
  });
});

describe('getJson', () => {
  it('says when the server is out of reach', async () => {
    vi.mocked(apiFetch).mockRejectedValueOnce(new TypeError('Failed to fetch'));
    await expect(getJson('/api/v1/fleet/nodes')).rejects.toThrow("the server can't be reached.");
  });

  it("gives the server's reason, or its status when it gives none", async () => {
    answer('{"detail": "Not allowed"}', 403);
    await expect(getJson('/x')).rejects.toThrow('Not allowed');
    answer('<html>Bad gateway</html>', 502);
    await expect(getJson('/x')).rejects.toThrow('the server answered 502.');
  });
});
