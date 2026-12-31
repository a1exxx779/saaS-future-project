import type { ClusterSummary, UserResponse } from '../types/api';
import {
  endRenewal, forgetSession, isRenewalCutOff, isSignOutPending, oldRefreshToken, setSignOutPending, startRenewal, storedToken, storeToken,
} from './storedSession';

const AUTH_PREFIX = '/api/v1/auth/';
/**
 * Tells the server that this is the browser app: the refresh token travels in a cookie that scripts can't read, and is
 * left out of the answer. Without it the server ignores the cookie, so another website can't use it.
 */
const SESSION_HEADER = 'X-Zelqora-Session';
const COOKIE_SESSION = { [SESSION_HEADER]: 'cookie' };
const SIGN_OUT_TIMEOUT_MS = 10_000;
/** How long to wait for the answer to a renewal that another page started, before each new try. */
const CUT_OFF_WAITS_MS = [1000, 2000];
const PUBLIC_AUTH_PREFIXES = [
  '/api/v1/auth/login',
  '/api/v1/auth/register',
  '/api/v1/auth/password/forgot',
  '/api/v1/auth/password/reset',
  '/api/v1/auth/refresh',
  '/api/v1/auth/options',
  '/api/v1/auth/oidc/',
  '/api/v1/auth/saml/',
];

export class ApiError extends Error {
  public readonly status: number;
  public readonly data: unknown;

  constructor(message: string, status: number, data: unknown = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

export interface ApiClientOptions {
  fetchImpl?: typeof fetch;
}

type RetryableRequestInit = RequestInit & { _retriedAuth?: boolean };

export interface AuthTokenPayload {
  access_token: string;
  user: UserResponse;
}

function isApiPath(url: string): boolean {
  return typeof url === 'string' && url.startsWith('/api/v1/');
}

function isPublicAuthPath(url: string): boolean {
  return PUBLIC_AUTH_PREFIXES.some((prefix) => url.startsWith(prefix));
}

/**
 * Runs `fn` while holding a lock shared by every tab of this site (the Web Locks API), so tabs refresh the session
 * one at a time. Without that API (older browsers, tests) it runs at once.
 */
function withRefreshLock<T>(fn: () => Promise<T>): Promise<T> {
  const locks = typeof navigator !== 'undefined' ? (navigator as Navigator & { locks?: LockManager }).locks : undefined;
  if (locks && typeof locks.request === 'function') {
    return locks.request('zelqora-session-refresh', fn) as Promise<T>;
  }
  return fn();
}

const pause = (ms: number) => new Promise<void>((resolve) => { setTimeout(resolve, ms); });

export function createApiClient(options: ApiClientOptions = {}) {
  const getFetch = (): typeof fetch => options.fetchImpl || globalThis.fetch.bind(globalThis);
  let refreshPromise: Promise<string | null> | null = null;
  let signOutPromise: Promise<void> | null = null;

  const askForSession = (kept: string | null): Promise<Response> =>
    getFetch()('/api/v1/auth/refresh', {
      method: 'POST',
      headers: { ...COOKIE_SESSION, 'Content-Type': 'application/json' },
      body: JSON.stringify(kept ? { refresh_token: kept } : {}),
      keepalive: true, // also when the page is reloaded or closed right after
    });

  /**
   * Gets a new access token; the browser sends the refresh token's cookie, and the answer replaces it. Refresh tokens are
   * single-use, and every tab shares the cookie: tabs whose access token expired together would each send the same one,
   * and the refused ones used to sign every tab out (QA-021). So tabs refresh one at a time, and a tab that finds the
   * access token already replaced by another tab uses that one. Only a refusal (401, 403) signs out: a rate limit or a
   * server error leaves the session for the next try.
   *
   * A page can be reloaded or closed while it waits for the answer. By then the server has used up the old token, so the
   * request goes on without the page, for the browser to get the new cookie. The next page can be faster than that
   * answer: when it is refused, it waits for the new cookie and tries again before it signs out.
   */
  async function refreshAccessToken(): Promise<string | null> {
    if (refreshPromise) return refreshPromise;
    const expired = storedToken();
    if (!expired) return null; // signed out

    const replacedByAnotherTab = () => {
      const current = storedToken();
      return current !== null && current !== expired;
    };

    refreshPromise = withRefreshLock(async () => {
      if (replacedByAnotherTab()) return storedToken();
      if (!storedToken()) return null; // signed out meanwhile
      const kept = oldRefreshToken(); // from before the cookie: sent once, then the cookie holds its successor
      const waits = isRenewalCutOff() ? CUT_OFF_WAITS_MS : [];
      startRenewal();
      let r = await askForSession(kept);
      for (const wait of waits) {
        if (r.status !== 401) break;
        await pause(wait);
        if (replacedByAnotherTab()) return storedToken();
        if (!storedToken()) return null;
        r = await askForSession(null); // whatever was kept is used up: its successor is in the cookie
      }
      endRenewal(); // not when the request fails: some browsers fail it while the page closes
      if (!r.ok) {
        // Another tab spent the same token first (without the lock): what it got is the session now.
        if (replacedByAnotherTab()) return storedToken();
        if (r.status === 401 || r.status === 403) {
          // The cookie goes too: a suspended account's would work again once the suspension is lifted.
          void logout();
          window.dispatchEvent(new Event('zelqora:session-expired'));
        }
        return null;
      }
      const d = (await r.json()) as { access_token?: string };
      if (!d?.access_token || !storedToken()) return null; // no token, or signed out while waiting
      storeToken(d.access_token);
      return d.access_token;
    })
      .catch(() => null)
      .finally(() => {
        refreshPromise = null;
      });

    return refreshPromise;
  }

  /**
   * Ends the session on the server, which also removes the cookie. Until the server has answered, the sign-out stays
   * pending, for the next visit to finish: the cookie would otherwise outlive a sign-out without a connection.
   */
  function endServerSession(accessToken: string | null, refreshToken: string | null): Promise<void> {
    signOutPromise ??= withRefreshLock(async () => {
      if (!isSignOutPending()) return; // another tab finished it, or somebody signed in since
      const headers = new Headers({ ...COOKIE_SESSION, 'Content-Type': 'application/json' });
      if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`);
      const r = await getFetch()('/api/v1/auth/logout', {
        method: 'POST',
        headers,
        body: JSON.stringify(refreshToken ? { refresh_token: refreshToken } : {}),
        keepalive: true, // also when the tab is closed right after
        signal: AbortSignal.timeout?.(SIGN_OUT_TIMEOUT_MS),
      });
      if (r.ok || r.status === 401) setSignOutPending(false); // 401: the session had already ended
    })
      .catch(() => {})
      .finally(() => {
        signOutPromise = null;
      });
    return signOutPromise;
  }

  /** Signs out: at once in this browser, then on the server. The promise is about the server and never fails. */
  function logout(): Promise<void> {
    const accessToken = storedToken();
    const refreshToken = oldRefreshToken();
    forgetSession();
    if (!accessToken && !refreshToken) return Promise.resolve();
    setSignOutPending(true);
    return endServerSession(accessToken, refreshToken);
  }

  /**
   * When the app starts: finishes a sign-out the server never confirmed, or moves a refresh token that was stored before
   * the cookie existed into the cookie.
   */
  async function settleStoredSession(): Promise<void> {
    if (!storedToken()) {
      if (isSignOutPending()) await endServerSession(null, null);
    } else if (oldRefreshToken()) {
      await refreshAccessToken();
    }
  }

  async function apiFetch(input: RequestInfo | URL, init: RetryableRequestInit = {}): Promise<Response> {
    const url =
      typeof input === 'string'
        ? input
        : input instanceof URL
          ? input.toString()
          : input && 'url' in input
            ? input.url
            : '';
    const isApi = isApiPath(url);
    const isPublicAuth = isPublicAuthPath(url);
    const { _retriedAuth = false, ...fetchInit } = init;

    // A sign-in waits for a sign-out in progress: its answer removes the cookie, and must not remove the new one.
    if (isPublicAuth && signOutPromise) await Promise.race([signOutPromise, pause(SIGN_OUT_TIMEOUT_MS)]);

    const sentToken = isApi && !isPublicAuth ? storedToken() : null;
    const isAuth = url.startsWith(AUTH_PREFIX);
    if (sentToken || isAuth) {
      const baseHeaders: HeadersInit =
        fetchInit.headers ||
        (typeof input === 'object' && input !== null && 'headers' in input ? input.headers : {});
      const headers = new Headers(baseHeaders);
      if (sentToken && !headers.has('Authorization')) {
        headers.set('Authorization', `Bearer ${sentToken}`);
      }
      if (isAuth) headers.set(SESSION_HEADER, 'cookie');
      fetchInit.headers = headers;
    }

    const resp = await getFetch()(input, fetchInit);

    if (
      resp.status === 401 &&
      isApi &&
      !isPublicAuth &&
      !_retriedAuth
    ) {
      // The session's token was sent, and another tab has replaced it since: retry with the new one, no refresh.
      const stored = storedToken();
      const sentSessionToken =
        sentToken !== null && new Headers(fetchInit.headers || {}).get('Authorization') === `Bearer ${sentToken}`;
      const newAccess =
        sentSessionToken && stored && stored !== sentToken ? stored : await refreshAccessToken();
      if (newAccess) {
        const retryHeaders = new Headers(fetchInit.headers || {});
        retryHeaders.set('Authorization', `Bearer ${newAccess}`);
        return getFetch()(input, { ...fetchInit, headers: retryHeaders });
      }
    }

    return resp;
  }

  /**
   * Changes the signed-in user's password. The server ends every session and answers with a new one, stored here. The
   * refresh lock is held meanwhile: a background request refused in between waits, then finds the new session instead of
   * signing the user out with the old refresh token.
   */
  async function changePassword(currentPassword: string, password: string): Promise<AuthTokenPayload> {
    const send = () =>
      withRefreshLock(async () => {
        const res = await getFetch()('/api/v1/auth/password/change', {
          method: 'POST',
          headers: {
            ...COOKIE_SESSION,
            'Content-Type': 'application/json',
            Authorization: `Bearer ${storedToken() || ''}`,
          },
          body: JSON.stringify({ current_password: currentPassword, password }),
        });
        const data = (await res.json().catch(() => null)) as (AuthTokenPayload & { detail?: unknown }) | null;
        if (res.ok && data && storedToken()) storeToken(data.access_token); // unless signed out while waiting
        return { res, data };
      });
    let answer = await send();
    // The access token had expired. The refresh takes the lock itself, so it runs between the two tries.
    if (answer.res.status === 401 && (await refreshAccessToken())) answer = await send();
    const { res, data } = answer;
    if (!res.ok || !data) {
      throw new ApiError(typeof data?.detail === 'string' ? data.detail : `HTTP ${res.status}`, res.status, data);
    }
    return data;
  }

  async function requestJson<T = unknown>(url: string, init: RequestInit = {}): Promise<T> {
    const res = await apiFetch(url, init);
    let data: unknown = null;
    const contentType = res.headers?.get?.('content-type') || '';
    if (contentType.includes('application/json')) {
      data = await res.json().catch(() => null);
    } else {
      const text = await res.text().catch(() => '');
      try {
        data = text ? JSON.parse(text) : null;
      } catch {
        data = text || null;
      }
    }
    if (!res.ok) {
      const errObj = data && typeof data === 'object' ? (data as Record<string, unknown>) : null;
      const msg = (errObj && (errObj.detail || errObj.message || errObj.error)) || `HTTP ${res.status}`;
      throw new ApiError(String(msg), res.status, data);
    }
    return data as T;
  }

  function withJsonBody(body: unknown, init: RequestInit = {}): RequestInit {
    const headers = new Headers(init.headers || {});
    if (body !== undefined && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }
    return {
      ...init,
      headers,
      body:
        body === undefined
          ? init.body
          : typeof body === 'string'
            ? body
            : JSON.stringify(body),
    };
  }

  return {
    fetch: apiFetch,
    requestJson,
    refreshAccessToken,
    settleStoredSession,
    get: <T = unknown>(url: string, init: RequestInit = {}) =>
      requestJson<T>(url, { ...init, method: 'GET' }),
    post: <T = unknown>(url: string, body?: unknown, init: RequestInit = {}) =>
      requestJson<T>(url, { ...withJsonBody(body, init), method: 'POST' }),
    put: <T = unknown>(url: string, body?: unknown, init: RequestInit = {}) =>
      requestJson<T>(url, { ...withJsonBody(body, init), method: 'PUT' }),
    patch: <T = unknown>(url: string, body?: unknown, init: RequestInit = {}) =>
      requestJson<T>(url, { ...withJsonBody(body, init), method: 'PATCH' }),
    delete: <T = unknown>(url: string, init: RequestInit = {}) =>
      requestJson<T>(url, { ...init, method: 'DELETE' }),
    auth: {
      changePassword,
      login: (email: string, password: string) =>
        requestJson<AuthTokenPayload>(
          '/api/v1/auth/login',
          withJsonBody({ email, password }, { method: 'POST' })
        ),
      register: (payload: Record<string, unknown>) =>
        requestJson<AuthTokenPayload>(
          '/api/v1/auth/register',
          withJsonBody(payload, { method: 'POST' })
        ),
      logout,
      me: (headers: HeadersInit = {}) =>
        requestJson<UserResponse>('/api/v1/auth/me', { method: 'GET', headers }),
      streamToken: (headers: HeadersInit = {}) =>
        apiFetch('/api/v1/auth/stream-token', { method: 'POST', headers }),
    },
    clusters: {
      list: (headers: HeadersInit = {}) =>
        requestJson<ClusterSummary[]>('/api/v1/clusters', { method: 'GET', headers }),
      discover: () => requestJson('/api/v1/clusters/discover', { method: 'GET' }),
      validate: (payload: Record<string, unknown>) =>
        requestJson('/api/v1/clusters/validate', withJsonBody(payload, { method: 'POST' })),
      create: (payload: Record<string, unknown>, headers: HeadersInit = {}) =>
        apiFetch('/api/v1/clusters', withJsonBody(payload, { method: 'POST', headers })),
      remove: (clusterId: string, headers: HeadersInit = {}) =>
        apiFetch(`/api/v1/clusters/${clusterId}`, { method: 'DELETE', headers }),
    },
  };
}

export const apiClient = createApiClient();
export const apiFetch = apiClient.fetch;
export default apiClient;
