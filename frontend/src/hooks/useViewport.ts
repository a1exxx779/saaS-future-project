import { useEffect, useState } from 'react';

// Layout breakpoints. They match the `@media` rules in index.css (keep both in step).
export const PHONE_MAX_PX = 767;
export const TABLET_MAX_PX = 1199;

export type Viewport = 'phone' | 'tablet' | 'desktop';

const PHONE_QUERY = `(max-width: ${PHONE_MAX_PX + 0.98}px)`;
const TABLET_QUERY = `(max-width: ${TABLET_MAX_PX + 0.98}px)`;

function currentViewport(): Viewport {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return 'desktop';
  if (window.matchMedia(PHONE_QUERY).matches) return 'phone';
  if (window.matchMedia(TABLET_QUERY).matches) return 'tablet';
  return 'desktop';
}

/** The layout size class of the window: phone (< 768 px), tablet (< 1200 px) or desktop. */
export function useViewport(): Viewport {
  const [viewport, setViewport] = useState<Viewport>(currentViewport);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return undefined;
    const queries = [window.matchMedia(PHONE_QUERY), window.matchMedia(TABLET_QUERY)];
    const update = () => setViewport(currentViewport());
    queries.forEach((q) => q.addEventListener('change', update));
    update();
    return () => queries.forEach((q) => q.removeEventListener('change', update));
  }, []);

  return viewport;
}
