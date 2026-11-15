/**
 * Typed API Client for Zelqora Control Plane.
 * Replaces the legacy global window.fetch monkey-patch with explicit
 * Bearer token injection and 401 refresh-token rotation.
 *
 * @typedef {import('../types/api').ClusterResponse} ClusterResponse
 * @typedef {import('../types/api').UserResponse} UserResponse
 */

const TOKEN_STORAGE_KEY = 'zelqora_token';
const REFRESH_TOKEN_STORAGE_KEY = 'zelqora_refresh_token';
const PUBLIC_AUTH_PREFIXES = [
  '/api/v1/auth/login',
  '/api/v1/auth/register',
  '/api/v1/auth/refresh',
];

export class ApiError extends Error {
  /**
   * @param {string} message
   * @param {number} status
   * @param {unknown} [data]
   */
  constructor(message, status, data = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

/**
 * @param {string} url
 * @returns {boolean}
 */
function isApiPath(url) {
  return typeof url === 'string' && url.startsWith('/api/v1/');
}

/**
 * @param {string} url
 * @returns {boolean}
 */
function isPublicAuthPath(url) {
  return PUBLIC_AUTH_PREFIXES.some((prefix) => url.startsWith(prefix));
}

/**
 * Create an isolated API client instance (useful for testing or custom transports).
 * @param {{ fetchImpl?: typeof fetch }} [options]
 */
export function createApiClient(options = {}) {
  const getFetch = () => options.fetchImpl || globalThis.fetch.bind(globalThis);
  /** @type {Promise<string | null> | null} */
  let refreshPromise = null;

  /**
   * @returns {Promise<string | null>}
   */
  async function refreshAccessToken() {
    if (refreshPromise) return refreshPromise;
    const refreshToken = localStorage.getItem(REFRESH_TOKEN_STORAGE_KEY);
    if (!refreshToken) return null;

    refreshPromise = getFetch()('/api/v1/auth/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken }),
    })
      .then(async (r) => {
        if (!r.ok) {
          localStorage.removeItem(TOKEN_STORAGE_KEY);
          localStorage.removeItem(REFRESH_TOKEN_STORAGE_KEY);
          window.dispatchEvent(new Event('zelqora:session-expired'));
          return null;
        }
        const d = await r.json();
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

  /**
   * Low-level fetch wrapper that attaches Bearer auth and retries once on 401.
   * @param {RequestInfo | URL} input
   * @param {RequestInit & { _retriedAuth?: boolean }} [init]
   * @returns {Promise<Response>}
   */
  async function apiFetch(input, init = {}) {
    const url = typeof input === 'string' ? input : (input && 'url' in input ? input.url : '');
    const isApi = isApiPath(url);
    const isPublicAuth = isPublicAuthPath(url);
    const requestInit = { ...init };

    if (isApi && !isPublicAuth) {
      const token = localStorage.getItem(TOKEN_STORAGE_KEY);
      if (token) {
        const baseHeaders = requestInit.headers || (typeof input === 'object' && input !== null && 'headers' in input ? input.headers : {});
        const headers = new Headers(baseHeaders);
        if (!headers.has('Authorization')) {
          headers.set('Authorization', `Bearer ${token}`);
        }
        requestInit.headers = headers;
      }
    }

    const resp = await getFetch()(input, requestInit);

    if (
      resp.status === 401 &&
      isApi &&
      !isPublicAuth &&
      !url.startsWith('/api/v1/auth/logout') &&
      !requestInit._retriedAuth
    ) {
      const newAccess = await refreshAccessToken();
      if (newAccess) {
        const retryHeaders = new Headers(requestInit.headers || {});
        retryHeaders.set('Authorization', `Bearer ${newAccess}`);
        return getFetch()(input, { ...requestInit, headers: retryHeaders, _retriedAuth: true });
      }
    }

    return resp;
  }

  /**
   * @template T
   * @param {string} url
   * @param {RequestInit} [init]
   * @returns {Promise<T>}
   */
  async function requestJson(url, init = {}) {
    const res = await apiFetch(url, init);
    let data = null;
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
      const msg = (data && typeof data === 'object' && (data.detail || data.message || data.error)) || `HTTP ${res.status}`;
      throw new ApiError(String(msg), res.status, data);
    }
    return /** @type {T} */ (data);
  }

  /**
   * @param {unknown} body
   * @param {RequestInit} [init]
   * @returns {RequestInit}
   */
  function withJsonBody(body, init = {}) {
    const headers = new Headers(init.headers || {});
    if (body !== undefined && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }
    return {
      ...init,
      headers,
      body: body === undefined ? init.body : (typeof body === 'string' ? body : JSON.stringify(body)),
    };
  }

  return {
    fetch: apiFetch,
    requestJson,
    refreshAccessToken,
    /** @template T @param {string} url @param {RequestInit} [init] @returns {Promise<T>} */
    get: (url, init = {}) => requestJson(url, { ...init, method: 'GET' }),
    /** @template T @param {string} url @param {unknown} [body] @param {RequestInit} [init] @returns {Promise<T>} */
    post: (url, body, init = {}) => requestJson(url, { ...withJsonBody(body, init), method: 'POST' }),
    /** @template T @param {string} url @param {unknown} [body] @param {RequestInit} [init] @returns {Promise<T>} */
    put: (url, body, init = {}) => requestJson(url, { ...withJsonBody(body, init), method: 'PUT' }),
    /** @template T @param {string} url @param {unknown} [body] @param {RequestInit} [init] @returns {Promise<T>} */
    patch: (url, body, init = {}) => requestJson(url, { ...withJsonBody(body, init), method: 'PATCH' }),
    /** @template T @param {string} url @param {RequestInit} [init] @returns {Promise<T>} */
    delete: (url, init = {}) => requestJson(url, { ...init, method: 'DELETE' }),
    auth: {
      /** @returns {Promise<{ access_token: string; refresh_token?: string; user: UserResponse }>} */
      login: (email, password) =>
        requestJson('/api/v1/auth/login', withJsonBody({ email, password }, { method: 'POST' })),
      register: (payload) =>
        requestJson('/api/v1/auth/register', withJsonBody(payload, { method: 'POST' })),
      logout: (refreshToken) =>
        apiFetch('/api/v1/auth/logout', withJsonBody({ refresh_token: refreshToken }, { method: 'POST' })),
      streamToken: (headers = {}) =>
        apiFetch('/api/v1/auth/stream-token', { method: 'POST', headers }),
    },
    clusters: {
      /** @returns {Promise<{ clusters: ClusterResponse[] }>} */
      list: (headers = {}) => requestJson('/api/v1/clusters', { method: 'GET', headers }),
      discover: () => requestJson('/api/v1/clusters/discover', { method: 'GET' }),
      validate: (payload) =>
        requestJson('/api/v1/clusters/validate', withJsonBody(payload, { method: 'POST' })),
      create: (payload, headers = {}) =>
        apiFetch('/api/v1/clusters', withJsonBody(payload, { method: 'POST', headers })),
      remove: (clusterId, headers = {}) =>
        apiFetch(`/api/v1/clusters/${clusterId}`, { method: 'DELETE', headers }),
    },
  };
}

export const apiClient = createApiClient();
export const apiFetch = apiClient.fetch;
export default apiClient;
