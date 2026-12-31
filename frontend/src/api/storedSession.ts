import type { UserResponse } from '../types/api';

/**
 * What this browser keeps of a session, shared by every tab: the access token, good for an hour, and the user. The
 * refresh token, good for a week, is in a cookie the server sets, which no script can read (api/client.ts asks for it).
 */
export const TOKEN_KEY = 'zelqora_token';
export const USER_KEY = 'zelqora_user';
/** Where the refresh token was before it moved to the cookie. A browser signed in since then still has it, until its next refresh. */
const OLD_REFRESH_TOKEN_KEY = 'zelqora_refresh_token';
/** Set from signing out until the server has confirmed it: only the server can remove the cookie. */
const SIGN_OUT_PENDING_KEY = 'zelqora_sign_out_pending';
/** When a tab asked for a new session, until it has the answer. It stays when the page was reloaded or closed in between. */
const RENEWAL_KEY = 'zelqora_renewal_started';
const RENEWAL_MS = 30_000;

export const storedToken = (): string | null => localStorage.getItem(TOKEN_KEY);
export const oldRefreshToken = (): string | null => localStorage.getItem(OLD_REFRESH_TOKEN_KEY);
export const isSignOutPending = (): boolean => localStorage.getItem(SIGN_OUT_PENDING_KEY) !== null;

export const startRenewal = (): void => localStorage.setItem(RENEWAL_KEY, String(Date.now()));
export const endRenewal = (): void => localStorage.removeItem(RENEWAL_KEY);
/** Another page started a renewal just now and never got its answer. */
export function isRenewalCutOff(): boolean {
  const age = Date.now() - Number(localStorage.getItem(RENEWAL_KEY) || NaN);
  return age >= 0 && age < RENEWAL_MS;
}

/** Keeps a renewed access token of the current session. */
export function storeToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.removeItem(OLD_REFRESH_TOKEN_KEY);
}

/** Keeps the session of somebody who just signed in. */
export function storeSession(token: string, user: UserResponse): void {
  storeToken(token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
  localStorage.removeItem(SIGN_OUT_PENDING_KEY); // the new session's cookie has replaced the old one
}

export function forgetSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(OLD_REFRESH_TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export function setSignOutPending(pending: boolean): void {
  if (pending) localStorage.setItem(SIGN_OUT_PENDING_KEY, '1');
  else localStorage.removeItem(SIGN_OUT_PENDING_KEY);
}
