import { describe, expect, it, vi } from 'vitest';
import { CLUSTERS_FIRST_PAGE, fetchAllClusters, nextClustersPage } from '../api/clusterPages';

const page = (items: unknown[], link?: string, status = 200) =>
  new Response(JSON.stringify(items), {
    status,
    headers: { 'Content-Type': 'application/json', ...(link ? { Link: link } : {}) },
  });

describe('nextClustersPage', () => {
  it('reads the rel="next" page', () => {
    expect(nextClustersPage('</api/v1/clusters?limit=500&offset=500>; rel="next"')).toBe(
      '/api/v1/clusters?limit=500&offset=500'
    );
    expect(nextClustersPage('</api/v1/clusters?offset=0>; rel="prev", </api/v1/clusters?offset=9>; rel="next"')).toBe(
      '/api/v1/clusters?offset=9'
    );
  });

  it('has no next page without a link, and never follows one off the cluster list', () => {
    expect(nextClustersPage(null)).toBeNull();
    expect(nextClustersPage('</api/v1/clusters?offset=0>; rel="prev"')).toBeNull();
    expect(nextClustersPage('<https://evil.example/api/v1/clusters?offset=1>; rel="next"')).toBeNull();
    expect(nextClustersPage('<//evil.example/x>; rel="next"')).toBeNull();
    expect(nextClustersPage('</api/v1/auth/logout?x=1>; rel="next"')).toBeNull();
  });
});

describe('fetchAllClusters', () => {
  it('follows the pages and returns every cluster once', async () => {
    const fetchPage = vi
      .fn()
      .mockResolvedValueOnce(page([{ cluster_id: 'a' }, { cluster_id: 'b' }], '</api/v1/clusters?limit=500&offset=500>; rel="next"'))
      // The list changed between pages: "b" moved onto the second page too.
      .mockResolvedValueOnce(page([{ cluster_id: 'b' }, { cluster_id: 'c' }]));
    const init = { headers: { Authorization: 'Bearer t' } };

    expect(await fetchAllClusters(fetchPage, init)).toEqual([{ cluster_id: 'a' }, { cluster_id: 'b' }, { cluster_id: 'c' }]);
    expect(fetchPage.mock.calls).toEqual([
      [CLUSTERS_FIRST_PAGE, init],
      ['/api/v1/clusters?limit=500&offset=500', init],
    ]);
  });

  it('fails as a whole when a page fails, instead of returning part of the fleet', async () => {
    const fetchPage = vi
      .fn()
      .mockResolvedValueOnce(page([{ cluster_id: 'a' }], '</api/v1/clusters?limit=500&offset=500>; rel="next"'))
      .mockResolvedValueOnce(page({ detail: 'boom' } as unknown as unknown[], undefined, 503));
    await expect(fetchAllClusters(fetchPage)).rejects.toThrow('the server answered 503');
  });

  it('stops if pages link in a loop', async () => {
    const fetchPage = vi.fn().mockImplementation(async () => page([], '</api/v1/clusters?limit=500&offset=0>; rel="next"'));
    expect(await fetchAllClusters(fetchPage)).toEqual([]);
    expect(fetchPage).toHaveBeenCalledTimes(200);
  });
});
