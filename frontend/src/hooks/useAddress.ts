import { createContext, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

/** What a page's address can say about how it is shown. Going to another page leaves all of it behind. */
export const VIEW_PARAMS = [
  'q', 'state', 'sort', 'page', 'columns', // the lists, and the header's search
  'status', 'since_hours', 'cluster_id', 'namespace', 'severity', 'owner', // Incidents, named after the server's parameters
  'in', 'changes_sort', 'changes_page', // Resources
  'costs_sort', 'costs_page', // Costs
  'action', // Audit log
  'of', // the cluster whose rules are shown
  'topic', 'question', 'find', // FAQ
  'show', // the open cluster's tab
] as const;

/** The longest search the server takes. */
export const MOST_TEXT = 200;
/** Written once the typing pauses: a browser refuses too many new addresses in a short time. */
export const TYPING_MS = 300;

/** Values by name; an empty one is taken out of the address. */
export type Changes = Record<string, string>;

interface Place {
  pathname: string;
  search: string;
  hash: string;
  state: unknown;
}

export interface Address {
  params: URLSearchParams;
  /**
   * Changes how the page is shown. It stays the same step in the browser's history, so Back leaves the page. The same
   * function while the page is: a list that depends on it doesn't load again whenever the address changes.
   */
  change: (changes: Changes) => void;
}

/** Null outside the app's shell (a page in a test of its own): what is shown is then kept by the page itself. */
export const AddressContext = createContext<Address | null>(null);

export const asSearch = (params: URLSearchParams): string => {
  const text = params.toString();
  return text && `?${text}`;
};

/**
 * The address, for whoever writes it. The router tells the new one a moment later, so `params` and `latest` have it at
 * once: a list doesn't show the old filter meanwhile, and two changes in a row don't undo each other.
 */
export function useAddressState() {
  const location = useLocation();
  const navigate = useNavigate();
  const [said, setSearch] = useState(location.search);
  const [seen, setSeen] = useState(location);
  if (seen !== location) {
    setSeen(location);
    setSearch(location.search);
  }
  const latest = useRef<Place>(location);
  useLayoutEffect(() => { latest.current = location; }, [location]);

  /** Goes there. `replace`: without a new step in the browser's history. */
  const go = useCallback((to: Partial<Place>, { replace = false } = {}) => {
    const place = { ...latest.current, ...to };
    // Another page only shows once the router is there: the one still shown keeps its own address until then.
    if (place.pathname === latest.current.pathname) setSearch(place.search);
    latest.current = place;
    navigate({ pathname: place.pathname, search: place.search, hash: place.hash }, { replace, state: place.state });
  }, [navigate]);

  /** One step back in the browser's history. `search`: what the address will say then. */
  const goBack = useCallback((search: string) => {
    latest.current = { ...latest.current, search, state: null };
    setSearch(search);
    navigate(-1);
  }, [navigate]);

  const change = useCallback((changes: Changes) => {
    const params = new URLSearchParams(latest.current.search);
    for (const [name, value] of Object.entries(changes)) {
      if (value) params.set(name, value);
      else params.delete(name);
    }
    if (asSearch(params) !== asSearch(new URLSearchParams(latest.current.search))) go({ search: asSearch(params) }, { replace: true });
  }, [go]);

  const address = useMemo<Address>(() => ({ params: new URLSearchParams(said), change }), [said, change]);
  return { address, latest, go, goBack };
}

/** Words somebody types, written to the address once the typing pauses. `flush` writes them at once. */
export function useTypedParam(address: Address | null, name: string, resets: string | null = 'page') {
  const said = address?.params.get(name)?.slice(0, MOST_TEXT) || '';
  const change = address?.change;
  const [typed, setTyped] = useState({ text: said, over: said });
  // Something else changed the address since: a link, or Back.
  const text = !address || typed.over === said ? typed.text : said;

  const write = useCallback((words: string) => {
    const next = words.trim().slice(0, MOST_TEXT);
    setTyped({ text: words, over: next });
    change?.({ [name]: next, ...(resets ? { [resets]: '' } : {}) });
  }, [change, name, resets]);
  const setText = useCallback((words: string) => {
    if (words) setTyped({ text: words, over: said });
    else write(''); // cleared: nothing to wait for
  }, [said, write]);

  const waits = address !== null && text.trim().slice(0, MOST_TEXT) !== said;
  useEffect(() => {
    if (!waits) return undefined;
    const timer = setTimeout(() => write(text), TYPING_MS);
    return () => clearTimeout(timer);
  }, [waits, text, write]);
  const flush = useCallback(() => { if (waits) write(text); }, [waits, text, write]);
  return { text, setText, flush };
}
