import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch } from '../api/client';
import { hasClusters, REPOSITORIES } from '../utils/gitRepositories';
import type { GitRepository } from '../utils/gitRepositories';
import type { GitDrift } from '../utils/gitopsDrift';

export interface Comparison {
  /** Null: not known, or it couldn't be loaded. */
  drift: GitDrift | null;
  loading: boolean;
}

/** The server reads a few repositories at a time and lets the others wait: so does the page. */
const TOGETHER = 2;

/** The connected Git repositories, and what the comparison of each with its clusters found. */
export function useGitRepositories() {
  /** Null: not loaded yet, or it couldn't be. */
  const [repositories, setRepositories] = useState<GitRepository[] | null>(null);
  const [limit, setLimit] = useState(Infinity);
  const [loading, setLoading] = useState(true);
  const [comparisons, setComparisons] = useState<Record<string, Comparison>>({});

  // Reading Git can take seconds. Only the newest request's answer is shown, so a late one can't bring back a removed
  // repository or the branch before.
  const newest = useRef<Record<string, number>>({});
  const branches = useRef<Record<string, string | undefined>>({});
  const waiting = useRef<(() => Promise<void>)[]>([]);
  const running = useRef(0);

  const startNext = useCallback(function start() {
    while (running.current < TOGETHER) {
      const job = waiting.current.shift();
      if (!job) return;
      running.current += 1;
      job().finally(() => {
        running.current -= 1;
        start();
      });
    }
  }, []);

  /** Compares a repository again; with `branch`, on that one instead of its own. */
  const compare = useCallback((repository: GitRepository, branch?: string) => {
    const { id } = repository;
    const turn = (newest.current[id] ?? 0) + 1;
    newest.current[id] = turn;
    branches.current[id] = branch;
    const possible = hasClusters(repository);
    setComparisons((prev) => ({ ...prev, [id]: { drift: (possible && prev[id]?.drift) || null, loading: possible } }));
    if (!possible) return;
    waiting.current.push(async () => {
      if (newest.current[id] !== turn) return; // asked for again, or removed, while it waited
      let drift: GitDrift | null = null;
      try {
        const query = new URLSearchParams({ repository_id: id, ...(branch && { branch }) });
        const res = await apiFetch(`/api/v1/gitops/drift?${query}`);
        if (res.ok) drift = await res.json();
      } catch {
        // The page says that it couldn't be loaded.
      }
      if (newest.current[id] === turn) setComparisons((prev) => ({ ...prev, [id]: { drift, loading: false } }));
    });
    startNext();
  }, [startNext]);

  const newestList = useRef(0);
  const listLoading = useRef(false);
  /** Loads the list again and compares every repository, each on the branch it was compared with last. */
  const reload = useCallback(async () => {
    const turn = ++newestList.current;
    listLoading.current = true;
    setLoading(true);
    let list: GitRepository[] | null = null;
    try {
      const res = await apiFetch(REPOSITORIES);
      const data = res.ok ? await res.json() : null;
      if (Array.isArray(data?.repositories)) list = data.repositories;
      if (turn === newestList.current && typeof data?.limit === 'number') setLimit(data.limit);
    } catch {
      // The page says that they couldn't be loaded.
    }
    if (turn !== newestList.current) return;
    listLoading.current = false;
    setRepositories(list);
    setLoading(false);
    list?.forEach((repository) => compare(repository, branches.current[repository.id]));
  }, [compare]);

  useEffect(() => {
    reload();
    return () => { waiting.current = []; }; // the page is left: nobody waits for the rest
  }, [reload]);

  /** Shows a change that the server made. A list asked for before it may be older: then it is asked for again. */
  const changed = useCallback((change: (list: GitRepository[]) => GitRepository[]) => {
    setRepositories((list) => change(list || []));
    if (listLoading.current) reload();
  }, [reload]);

  const add = useCallback((repository: GitRepository) => {
    changed((list) => [...list.filter((r) => r.id !== repository.id), repository]);
    compare(repository);
  }, [changed, compare]);

  /** `again`: something changed that the comparison depends on. */
  const replace = useCallback((repository: GitRepository, again: boolean) => {
    changed((list) => list.map((r) => (r.id === repository.id ? repository : r)));
    if (again) compare(repository);
  }, [changed, compare]);

  const remove = useCallback((id: string) => {
    newest.current[id] = (newest.current[id] ?? 0) + 1;
    changed((list) => list.filter((r) => r.id !== id));
    setComparisons(({ [id]: _gone, ...rest }) => rest);
  }, [changed]);

  const comparing = loading || Object.values(comparisons).some((c) => c.loading);
  return { repositories, limit, loading, comparing, comparisons, reload, compare, add, replace, remove };
}
