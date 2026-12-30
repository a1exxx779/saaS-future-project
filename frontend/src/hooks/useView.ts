import { useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { AddressContext, MOST_TEXT, TYPING_MS } from './useAddress';

const MOST_PAGES = 10_000;

export interface ViewOptions {
  /** The values an address may name; anything else counts as not said. */
  allowed?: Partial<Record<string, readonly string[]>>;
  /** The page number that starts again when something else is listed; null when the list stays the same. */
  resets?: string | null;
  /** Not in the address: for a list that is only a part of its page. */
  local?: boolean;
}

/**
 * How a page is shown, kept in the address: a link, a reload and Back then show it the same way. `defaults` says the
 * values that aren't written; it and `allowed` have to be constants.
 */
export function useView<K extends string>(defaults: Record<K, string>, { allowed, resets = 'page', local = false }: ViewOptions = {}): [Record<K, string>, (changes: Partial<Record<K, string>>) => void] {
  const shell = useContext(AddressContext);
  const address = local ? null : shell;
  const [own, setOwn] = useState<Partial<Record<K, string>>>({});
  const names = Object.keys(defaults) as K[];
  const values = Object.fromEntries(names.map((name) => {
    const said = address ? (address.params.get(name) || '').slice(0, 320) : own[name];
    const choices = allowed?.[name];
    return [name, said && (!choices || choices.includes(said)) ? said : defaults[name]];
  })) as Record<K, string>;

  const write = address?.change;
  const change = useCallback((changes: Partial<Record<K, string>>) => {
    if (!write) {
      setOwn((before) => ({ ...before, ...changes }));
      return;
    }
    const named = (Object.entries(changes) as [K, string][]).map(([name, value]) => [name, value === defaults[name] ? '' : value]);
    write({ ...(resets ? { [resets]: '' } : {}), ...Object.fromEntries(named) });
  }, [write, defaults, resets]);
  return [values, change];
}

export interface Sort {
  key: string;
  desc: boolean;
}

const written = ({ key, desc }: Sort) => `${desc ? '-' : ''}${key}`;

/**
 * The column a table is sorted by, as "pods" or "-pods" for the largest first. `keys`: the columns it can be. `name`:
 * where the address says it; an empty one keeps it out of there.
 */
export function useSort(keys: readonly string[], first: Sort, name = 'sort', resets = 'page'): [Sort, (sort: Sort) => void] {
  const [defaults] = useState({ [name]: written(first) });
  const [allowed] = useState({ [name]: keys.flatMap((key) => [key, `-${key}`]) });
  const [view, change] = useView(defaults, { allowed, resets, local: !name });
  const said = view[name];
  const sort = useMemo(() => ({ key: said.replace(/^-/, ''), desc: said.startsWith('-') }), [said]);
  const setSort = useCallback((next: Sort) => change({ [name]: written(next) }), [change, name]);
  return [sort, setSort];
}

/**
 * The page of a list, counted from 0. Once something else is listed (`view` changes) it is the first one again. `name`:
 * where the address says it; without one it isn't in the address, for a list that is only a part of its page.
 */
export function usePage(view: string, name = ''): [number, (page: number) => void] {
  const shell = useContext(AddressContext);
  const address = name ? shell : null;
  const [at, setAt] = useState({ view, page: 0 });
  const write = address?.change;
  const setPage = useCallback((page: number) => {
    if (write) write({ [name]: page > 0 ? String(page + 1) : '' });
    else setAt({ view, page });
  }, [write, name, view]);
  if (!address) return [at.view === view ? at.page : 0, setPage];
  const said = address.params.get(name) || '';
  return [/^\d{1,5}$/.test(said) ? Math.min(MOST_PAGES, Math.max(1, Number(said))) - 1 : 0, setPage];
}

/** The last page a list has, for an address that names one after it. */
export const lastPage = (total: number, pageSize: number): number => Math.max(0, Math.ceil(total / pageSize) - 1);

/** The header's search as a list asks the server for it: once the typing pauses, or at once when the address says it. */
export function useSettledSearch(searchQuery: string): string {
  const address = useContext(AddressContext);
  const wanted = searchQuery.trim().slice(0, MOST_TEXT);
  const [settled, setSettled] = useState(wanted);
  const said = address !== null && wanted === (address.params.get('q') || '');
  if (said && settled !== wanted) setSettled(wanted);
  useEffect(() => {
    if (wanted === settled) return undefined;
    const timer = setTimeout(() => setSettled(wanted), TYPING_MS);
    return () => clearTimeout(timer);
  }, [wanted, settled]);
  return said ? wanted : settled;
}
