import { useCallback, useEffect, useState } from 'react';

interface CacheEntry<T> {
  data: T;
  timestamp: number;
}

export interface QueryCacheOptions {
  ttlMs?: number;
  enabled?: boolean;
}

export interface QueryCacheResult<T> {
  data: T | null;
  loading: boolean;
  error: unknown;
  refetch: () => Promise<T | null>;
}

const _QUERY_CACHE = new Map<string, CacheEntry<unknown>>();

export function invalidateQueryCache(prefix = ''): void {
  for (const key of Array.from(_QUERY_CACHE.keys())) {
    if (!prefix || key.startsWith(prefix)) {
      _QUERY_CACHE.delete(key);
    }
  }
}

/**
 * Lightweight stale-while-revalidate query hook with TTL caching and manual refetch.
 */
export function useQueryCache<T>(
  key: string,
  fetcher: () => Promise<T>,
  { ttlMs = 15000, enabled = true }: QueryCacheOptions = {}
): QueryCacheResult<T> {
  const cached = _QUERY_CACHE.get(key) as CacheEntry<T> | undefined;
  const [data, setData] = useState<T | null>(cached ? cached.data : null);
  const [loading, setLoading] = useState<boolean>(!cached);
  const [error, setError] = useState<unknown>(null);

  const refetch = useCallback(
    async (force = false): Promise<T | null> => {
      if (!enabled || !key) return null;
      const now = Date.now();
      const entry = _QUERY_CACHE.get(key) as CacheEntry<T> | undefined;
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
    void refetch(false);
  }, [refetch]);

  return { data, loading, error, refetch: () => refetch(true) };
}
