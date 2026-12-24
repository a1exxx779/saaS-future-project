import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchFleetList, type FleetLists } from '../api/fleetLists';
import { messageOf } from '../utils/incidents';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

/** How often an agent reports, so how often a list can change. */
const REFRESH_MS = 15_000;
const SEARCH_DELAY_MS = 300;

export interface UseFleetListOptions {
  /** How many clusters the fleet has: without any there is nothing to load, and when it changes the list loads again. */
  clusterCount: number;
  pageSize: number;
  search?: string;
  sort?: 'cpu';
}

export interface FleetListState<T> {
  /** Null until the first answer. */
  items: T[] | null;
  total: number;
  /** Counted from 0. */
  page: number;
  setPage: (page: number) => void;
  pageSize: number;
  /** The search the shown items answer. */
  search: string;
  error: string;
  reload: () => void;
}

/** One page of the fleet's failing pods, nodes or namespaces, kept up to date while it is shown. */
export function useFleetList<K extends keyof FleetLists>(
  list: K, { clusterCount, pageSize, search = '', sort }: UseFleetListOptions
): FleetListState<FleetLists[K]> {
  const wanted = search.trim().slice(0, 200);
  const [q, setQ] = useState(wanted);
  const [page, setPage] = useState(0);
  const [shown, setShown] = useState<{ items: FleetLists[K][] | null; total: number }>({ items: null, total: 0 });
  const [error, setError] = useState('');
  const request = useRef(0);

  // Searches once the typing pauses.
  useEffect(() => {
    if (wanted === q) return undefined;
    const timer = setTimeout(() => { setQ(wanted); setPage(0); }, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [wanted, q]);

  const load = useCallback(async () => {
    const id = ++request.current;
    if (clusterCount === 0) {
      setShown({ items: [], total: 0 });
      setError('');
      return;
    }
    try {
      const answer = await fetchFleetList(list, { q, sort, limit: pageSize, offset: page * pageSize || undefined });
      if (request.current !== id) return; // a later request answers instead
      setError('');
      if (answer.items.length === 0 && page > 0) setPage(page - 1); // the last page emptied meanwhile
      else setShown({ items: answer.items, total: answer.total });
    } catch (err) {
      // The last list stays: an empty one would read as "nothing is wrong".
      if (request.current === id) setError(messageOf(err));
    }
  }, [list, q, sort, page, pageSize, clusterCount]);

  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
    window.addEventListener(REMEDIATION_UPDATE_EVENT, load);
    return () => {
      request.current += 1;
      clearInterval(timer);
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, load);
    };
  }, [load]);

  return { ...shown, page, setPage, pageSize, search: q, error, reload: load };
}
