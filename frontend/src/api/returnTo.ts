import { VALID_TABS } from '../utils/tabs';

/**
 * The page to come back to after a single sign-on. Its identity provider returns everybody to one callback address, so
 * the page the visit began with (the incident an alert linked to) is kept in this tab meanwhile.
 */
export const RETURN_TO_KEY = 'zelqora_return_to';

/** One of the app's own pages, with what is open on it. Anything else is the start page. */
export function ownPage(path: string | null): string {
  if (!path || !/^\/(?![/\\])/.test(path)) return '/';
  const { pathname, search } = new URL(path, window.location.origin);
  return pathname === '/' || VALID_TABS.has(pathname.slice(1)) ? `${pathname}${search}` : '/';
}

/** Call before leaving for the identity provider. */
export function rememberPage(): void {
  try {
    sessionStorage.setItem(RETURN_TO_KEY, `${window.location.pathname}${window.location.search}`);
  } catch {
    // Without storage the visit goes on at the start page.
  }
}

/** The remembered page, once. */
export function takeRememberedPage(): string {
  try {
    const path = sessionStorage.getItem(RETURN_TO_KEY);
    sessionStorage.removeItem(RETURN_TO_KEY);
    return ownPage(path);
  } catch {
    return '/';
  }
}
