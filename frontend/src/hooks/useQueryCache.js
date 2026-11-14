import { useCallback, useEffect, useState } from 'react';

const _QUERY_CACHE = new Map();

export function invalidateQueryCache(prefix = '') {
  for (const key of Array.from(_QUERY_CACHE.keys())) {
    if (!prefix || key.startsWith(prefix)) {
      _QUERY_CACHE.delete(key);
    }
  }
}

/**
 * Lightweight stale-while-revalidate query hook with TTL caching and manual refetch.
 */
export function useQueryCache(key, fetcher, { ttlMs = 15000, enabled = true } = {}) {
  const cached = _QUERY_CACHE.get(key);
  const [data, setData] = useState(cached ? cached.data : null);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState(null);

  const refetch = useCallback(
    async (force = false) => {
      if (!enabled || !key) return null;
      const now = Date.now();
      const entry = _QUERY_CACHE.get(key);
      if (!force && entry && now - entry.timestamp < ttlMs) {
        setData(entry.data);
        setLoading(false);
        return entry.data;
      }

      setLoading(!entry);
      try {
        const result = await fetcher();
        _QUERY_CACHE.set(key, { data: result, timestamp: Date.now() });
        setData(result);
        setError(null);
        return result;
      } catch (err) {
        setError(err);
        return null;
      } finally {
        setLoading(false);
      }
    },
    [enabled, fetcher, key, ttlMs]
  );

  useEffect(() => {
    refetch(false);
  }, [refetch]);

  return { data, loading, error, refetch: () => refetch(true) };
}
