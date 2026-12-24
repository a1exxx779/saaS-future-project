import type { ClusterOverview, UserResponse } from '../types/api';

const TOKEN_STORAGE_KEY = 'zelqora_token';
const REFRESH_TOKEN_STORAGE_KEY = 'zelqora_refresh_token';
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
  refresh_token?: string;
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

function signOutLocally(): void {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  localStorage.removeItem(REFRESH_TOKEN_STORAGE_KEY);
  window.dispatchEvent(new Event('zelqora:session-expired'));
}

export function createApiClient(options: ApiClientOptions = {}) {
  const getFetch = (): typeof fetch => options.fetchImpl || globalThis.fetch.bind(globalThis);
  let refreshPromise: Promise<string | null> | null = null;

  /**
   * Exchanges the refresh token for a new pair. Refresh tokens are single-use, and every tab shares them through
   * localStorage: tabs whose access token expired together would each send the same refresh token, and the refused
   * ones used to sign every tab out (QA-021). So tabs refresh one at a time, and a tab that finds the pair already
   * replaced by another tab uses that pair. Only a refusal (401, 403) signs out: a rate limit or a server error
   * leaves the session for the next try.
   */
  async function refreshAccessToken(): Promise<string | null> {
    if (refreshPromise) return refreshPromise;
    const refreshToken = localStorage.getItem(REFRESH_TOKEN_STORAGE_KEY);
    if (!refreshToken) return null;

    const replacedByAnotherTab = () => {
      const current = localStorage.getItem(REFRESH_TOKEN_STORAGE_KEY);
      return current !== null && current !== refreshToken;
    };

    refreshPromise = withRefreshLock(async () => {
      if (replacedByAnotherTab()) return localStorage.getItem(TOKEN_STORAGE_KEY);
      if (localStorage.getItem(REFRESH_TOKEN_STORAGE_KEY) === null) return null; // signed out meanwhile
      const r = await getFetch()('/api/v1/auth/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!r.ok) {
        // Another tab spent the same token first (without the lock): its new pair is the session now.
        if (replacedByAnotherTab()) return localStorage.getItem(TOKEN_STORAGE_KEY);
        if (r.status === 401 || r.status === 403) signOutLocally();
        return null;
      }
      const d = (await r.json()) as { access_token?: string; refresh_token?: string };
      if (d?.access_token) localStorage.setItem(TOKEN_STORAGE_KEY, d.access_token);
      if (d?.refresh_token) localStorage.setItem(REFRESH_TOKEN_STORAGE_KEY, d.refresh_token);
      return d?.access_token || null;
    })
      .catch(() => null)
      .finally(() => {
        refreshPromise = null;
      });

    return refreshPromise;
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

    let sentToken: string | null = null;
    if (isApi && !isPublicAuth) {
      const token = localStorage.getItem(TOKEN_STORAGE_KEY);
      sentToken = token;
      if (token) {
        const baseHeaders: HeadersInit =
          fetchInit.headers ||
          (typeof input === 'object' && input !== null && 'headers' in input ? input.headers : {});
        const headers = new Headers(baseHeaders);
        if (!headers.has('Authorization')) {
          headers.set('Authorization', `Bearer ${token}`);
        }
        fetchInit.headers = headers;
      }
    }

    const resp = await getFetch()(input, fetchInit);

    if (
      resp.status === 401 &&
      isApi &&
      !isPublicAuth &&
      !url.startsWith('/api/v1/auth/logout') &&
      !_retriedAuth
    ) {
      // The session's token was sent, and another tab has replaced it since: retry with the new one, no refresh.
      const stored = localStorage.getItem(TOKEN_STORAGE_KEY);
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
            'Content-Type': 'application/json',
            Authorization: `Bearer ${localStorage.getItem(TOKEN_STORAGE_KEY) || ''}`,
          },
          body: JSON.stringify({ current_password: currentPassword, password }),
        });
        const data = (await res.json().catch(() => null)) as (AuthTokenPayload & { detail?: unknown }) | null;
        if (res.ok && data) {
          localStorage.setItem(TOKEN_STORAGE_KEY, data.access_token);
          if (data.refresh_token) localStorage.setItem(REFRESH_TOKEN_STORAGE_KEY, data.refresh_token);
        }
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
      logout: (refreshToken: string | null) =>
        apiFetch('/api/v1/auth/logout', withJsonBody({ refresh_token: refreshToken }, { method: 'POST' })),
      me: (headers: HeadersInit = {}) =>
        requestJson<UserResponse>('/api/v1/auth/me', { method: 'GET', headers }),
      streamToken: (headers: HeadersInit = {}) =>
        apiFetch('/api/v1/auth/stream-token', { method: 'POST', headers }),
    },
    clusters: {
      list: (headers: HeadersInit = {}) =>
        requestJson<ClusterOverview[]>('/api/v1/clusters', { method: 'GET', headers }),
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
