import { useEffect, useId } from 'react';

const NAME = 'ZELQORA';
/** What is on top of what: a page, an incident on it, a cluster's window over both. */
export const TITLE_LEVEL = { page: 0, incident: 1, cluster: 2 } as const;

const titles = new Map<string, { title: string; level: number }>();

function show(): void {
  const top = [...titles.values()].sort((a, b) => b.level - a.level)[0];
  document.title = top ? `${top.title} · ${NAME}` : NAME;
}

/** Names the browser's tab after what is shown. Null while that isn't known: what is below it keeps its name. */
export function usePageTitle(title: string | null | undefined, level: number): void {
  const id = useId();
  useEffect(() => {
    if (!title) return undefined;
    titles.set(id, { title, level });
    show();
    return () => {
      titles.delete(id);
      show();
    };
  }, [id, title, level]);
}
