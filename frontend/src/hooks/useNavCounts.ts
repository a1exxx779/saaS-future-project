import { useEffect, useRef, useState } from 'react';
import { apiFetch } from '../api/client';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

const REFRESH_MS = 30_000;
/** Opening a page asks again only when the counts are older than this. */
const FRESH_MS = 10_000;
/** The first load waits a moment: the page in the address opens right after the app starts. */
const START_DELAY_MS = 100;
/** The most approvals the server lists; at this number there may be more. */
const APPROVALS_LIMIT = 50;

/** What waits on a page, by page id: `text` is shown in the menu, `note` is read out. A page without one has nothing. */
export type NavCounts = Record<string, { text: string; note: string }>;

async function getJson(url: string): Promise<unknown> {
  const res = await apiFetch(url);
  if (!res.ok) throw new Error(`${url} answered ${res.status}`);
  return res.json();
}

const loaders: Record<string, () => Promise<NavCounts[string] | null>> = {
  incidents: async () => {
    const open = Number((await getJson('/api/v1/incidents/summary') as { open?: number }).open) || 0;
    return open ? { text: String(open), note: `${open} open` } : null;
  },
  approvals: async () => {
    const waiting = (await getJson('/api/v1/remediations/approvals?status=PENDING_APPROVAL') as { approvals?: unknown[] }).approvals?.length || 0;
    const text = waiting >= APPROVALS_LIMIT ? `${APPROVALS_LIMIT}+` : String(waiting);
    return waiting ? { text, note: `${text} waiting` } : null;
  },
};

/**
 * The open incidents and the fixes waiting for approval of the signed-in user's organization, for the menu. They load
 * again every 30 seconds, when a fix changes, and when another page opens. A count that can't be loaded keeps its last
 * value: no number would read as "nothing is waiting".
 */
export function useNavCounts(userId: string | null | undefined, activePage: string): NavCounts {
  const [counts, setCounts] = useState<NavCounts>({});
  const openedPage = useRef<(() => void) | null>(null);

  useEffect(() => {
    setCounts({});
    if (!userId) return undefined;
    let cancelled = false;
    let loadedAt = 0;
    const latest: Record<string, number> = {};
    const load = () => {
      loadedAt = Date.now();
      for (const [page, loader] of Object.entries(loaders)) {
        const request = (latest[page] || 0) + 1;
        latest[page] = request;
        loader()
          .then((count) => {
            if (cancelled || latest[page] !== request) return; // signed out, or a later request answers instead
            setCounts(({ [page]: _old, ...others }) => (count ? { ...others, [page]: count } : others));
          })
          .catch(() => {});
      }
    };
    openedPage.current = () => { if (loadedAt && Date.now() - loadedAt > FRESH_MS) load(); };
    const start = setTimeout(load, START_DELAY_MS);
    const timer = setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
    window.addEventListener(REMEDIATION_UPDATE_EVENT, load);
    return () => {
      cancelled = true;
      openedPage.current = null;
      clearTimeout(start);
      clearInterval(timer);
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, load);
    };
  }, [userId]);

  useEffect(() => {
    openedPage.current?.();
  }, [activePage]);

  return counts;
}
