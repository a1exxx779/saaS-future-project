import { useCallback, useEffect, useRef, useState } from 'react';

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
 * Lightweight stale-while-revalidate query hook with TTL caching, key-change
 * synchronization, and out-of-order request cancellation safety.
 */
export function useQueryCache<T>(
  key: string,
  fetcher: () => Promise<T>,
  { ttlMs = 15000, enabled = true }: QueryCacheOptions = {}
): QueryCacheResult<T> {
  const initialCached = key ? (_QUERY_CACHE.get(key) as CacheEntry<T> | undefined) : undefined;
  const [data, setData] = useState<T | null>(initialCached ? initialCached.data : null);
  const [loading, setLoading] = useState<boolean>(Boolean(enabled && key && !initialCached));
  const [error, setError] = useState<unknown>(null);

  const latestKeyRef = useRef(key);
  latestKeyRef.current = key;
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const requestSeqRef = useRef(0);

  const refetch = useCallback(
    async (force = false): Promise<T | null> => {
      const requestKey = key;
      if (!enabled || !requestKey) {
        requestSeqRef.current += 1;
        setData(null);
        setError(null);
        setLoading(false);
        return null;
      }

      const now = Date.now();
      const entry = _QUERY_CACHE.get(requestKey) as CacheEntry<T> | undefined;
      if (!force && entry && now - entry.timestamp < ttlMs) {
        requestSeqRef.current += 1;
        if (latestKeyRef.current === requestKey) {
          setData(entry.data);
          setError(null);
          setLoading(false);
        }
        return entry.data;
      }

      const seq = ++requestSeqRef.current;
      if (latestKeyRef.current === requestKey) {
        setData(entry ? entry.data : null);
        setLoading(!entry);
      }

      try {
        const result = await fetcherRef.current();
        _QUERY_CACHE.set(requestKey, { data: result, timestamp: Date.now() });
        if (latestKeyRef.current === requestKey && requestSeqRef.current === seq) {
          setData(result);
          setError(null);
        }
        return result;
      } catch (err) {
        if (latestKeyRef.current === requestKey && requestSeqRef.current === seq) {
          setError(err);
        }
        return null;
      } finally {
        if (latestKeyRef.current === requestKey && requestSeqRef.current === seq) {
          setLoading(false);
        }
      }
    },
    [enabled, key, ttlMs]
  );

  useEffect(() => {
    void refetch(false);
  }, [refetch]);

  return { data, loading, error, refetch: () => refetch(true) };
}
