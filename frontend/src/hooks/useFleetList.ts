import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchFleetList, type FleetLists } from '../api/fleetLists';
import { messageOf } from '../utils/incidents';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import { useClusterLoad } from './useClusterLoad';

/** How often an agent reports, so how often a list can change. */
const REFRESH_MS = 15_000;
const SEARCH_DELAY_MS = 300;
const NOTHING: never[] = [];

export interface UseFleetListOptions {
  /** How many clusters the fleet has: without any there is nothing to load, and when it changes the list loads again. */
  clusterCount: number;
  pageSize: number;
  search?: string;
  /** Only the entries in this state; empty for all. */
  state?: string;
  sort?: string;
  order?: 'asc' | 'desc';
}

export interface FleetListState<T> {
  /** Null until the first answer. */
  items: T[] | null;
  total: number;
  /** How many match the search in each state; null for a list without states. */
  counts: Record<string, number> | null;
  /** Counted from 0. */
  page: number;
  setPage: (page: number) => void;
  pageSize: number;
  /** The search the shown items answer. */
  search: string;
  error: string;
  reload: () => void;
}

/** The page of a list, counted from 0. Once something else is listed (`view` changes) it is the first one again. */
export function usePage(view: string): [number, (page: number) => void] {
  const [at, setAt] = useState({ view, page: 0 });
  const setPage = useCallback((page: number) => setAt({ view, page }), [view]);
  return [at.view === view ? at.page : 0, setPage];
}

/** A page of rows the browser has all of (null: not loaded yet), for a table. */
export function useLocalPage<T>(rows: T[] | null, view: string, pageSize: number) {
  const [wanted, setPage] = usePage(view);
  const total = rows?.length || 0;
  const page = Math.min(wanted, Math.max(0, Math.ceil(total / pageSize) - 1)); // the last page may empty meanwhile
  return { items: rows && rows.slice(page * pageSize, (page + 1) * pageSize), total, page, setPage, pageSize };
}

/** One page of the fleet's failing pods, nodes or namespaces, kept up to date while it is shown. */
export function useFleetList<K extends keyof FleetLists>(
  list: K, { clusterCount, pageSize, search = '', state, sort, order }: UseFleetListOptions
): FleetListState<FleetLists[K]> {
  const wanted = search.trim().slice(0, 200);
  const [q, setQ] = useState(wanted);
  const [page, setPage] = usePage([q, state, sort, order].join('\n'));
  const [shown, setShown] = useState<Pick<FleetListState<FleetLists[K]>, 'items' | 'total' | 'counts'>>({ items: null, total: 0, counts: null });
  const [error, setError] = useState('');
  const request = useRef(0);
  const fleet = useClusterLoad();

  // Searches once the typing pauses.
  useEffect(() => {
    if (wanted === q) return undefined;
    const timer = setTimeout(() => setQ(wanted), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [wanted, q]);

  const load = useCallback(async () => {
    const id = ++request.current;
    if (clusterCount === 0) {
      setShown({ items: null, total: 0, counts: null });
      setError('');
      return;
    }
    try {
      const answer = await fetchFleetList(list, { q, state, sort, order, limit: pageSize, offset: page * pageSize || undefined });
      if (request.current !== id) return; // a later request answers instead
      setError('');
      if (answer.items.length === 0 && page > 0) setPage(page - 1); // the last page emptied meanwhile
      else setShown({ items: answer.items, total: answer.total, counts: answer.counts || null });
    } catch (err) {
      // The last list stays: an empty one would read as "nothing is wrong".
      if (request.current === id) setError(messageOf(err));
    }
  }, [list, q, state, sort, order, page, setPage, pageSize, clusterCount]);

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

  const view = { ...shown, page, setPage, pageSize, search: q, error, reload: load };
  if (clusterCount > 0 || clusterCount < 0) return view;
  // No clusters: there is nothing to list, or they aren't known yet and nothing can be said.
  return fleet.loaded ? { ...view, items: NOTHING } : { ...view, items: null, error: fleet.loadError, reload: fleet.onRetry };
}
