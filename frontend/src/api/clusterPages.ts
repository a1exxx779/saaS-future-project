// GET /api/v1/clusters returns one page at a time: `X-Total-Count` gives the number of clusters and, while there
// are more, `Link: <...>; rel="next"` the next page. The fleet views need every cluster, so they follow the pages.

export const CLUSTERS_FIRST_PAGE = '/api/v1/clusters?limit=500';
// 200 pages of 500 is 100,000 clusters: far past any fleet, and a stop if a server ever linked pages in a loop.
const MAX_PAGES = 200;

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

interface ClusterLike {
  cluster_id?: string;
  id?: string;
}

/** The URL of the `rel="next"` page in a Link header, if it is a cluster list page on this origin. */
export function nextClustersPage(link: string | null | undefined): string | null {
  if (!link) return null;
  for (const part of link.split(',')) {
    const match = part.match(/<([^>]*)>\s*;\s*rel="?next"?/i);
    if (match) {
      const url = match[1].trim();
      // Only a relative path to the same list: never follow a link to another host or endpoint.
      return url.startsWith('/api/v1/clusters?') ? url : null;
    }
  }
  return null;
}

/**
 * Every cluster of the org, page by page. Throws if a page fails, so the caller keeps what it showed before
 * instead of a partial fleet. A cluster seen twice (the list changed between pages) is kept once.
 */
export async function fetchAllClusters<T extends ClusterLike>(
  fetchPage: FetchLike,
  init: RequestInit = {}
): Promise<T[]> {
  const clusters: T[] = [];
  const seen = new Set<string>();
  let url: string | null = CLUSTERS_FIRST_PAGE;
  for (let page = 0; url && page < MAX_PAGES; page += 1) {
    const res = await fetchPage(url, init);
    if (!res.ok) throw new Error(`Loading clusters failed with status ${res.status}`);
    const items = (await res.json()) as T[];
    for (const cluster of items) {
      const key = cluster.cluster_id || cluster.id;
      if (key && seen.has(key)) continue;
      if (key) seen.add(key);
      clusters.push(cluster);
    }
    url = nextClustersPage(res.headers.get('Link'));
  }
  return clusters;
}
