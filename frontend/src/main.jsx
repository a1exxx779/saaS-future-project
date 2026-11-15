import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.jsx'
import ErrorBoundary from './components/ErrorBoundary.jsx'
import './index.css'

// Global Authenticated API Interceptor: attaches Bearer token and handles 401 refresh rotation
const _nativeFetch = window.fetch;
let _refreshPromise = null;

async function _refreshAccessToken() {
  if (_refreshPromise) return _refreshPromise;
  const refreshToken = localStorage.getItem('zelqora_refresh_token');
  if (!refreshToken) return null;
  _refreshPromise = _nativeFetch('/api/v1/auth/refresh', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token: refreshToken }),
  })
    .then(async (r) => {
      if (!r.ok) {
        localStorage.removeItem('zelqora_token');
        localStorage.removeItem('zelqora_refresh_token');
        window.dispatchEvent(new Event('zelqora:session-expired'));
        return null;
      }
      const d = await r.json();
      if (d?.access_token) localStorage.setItem('zelqora_token', d.access_token);
      if (d?.refresh_token) localStorage.setItem('zelqora_refresh_token', d.refresh_token);
      return d?.access_token || null;
    })
    .catch(() => null)
    .finally(() => { _refreshPromise = null; });
  return _refreshPromise;
}

window.fetch = async (input, init = {}) => {
  let url = typeof input === 'string' ? input : (input && input.url ? input.url : '');
  const isApi = url.startsWith('/api/v1/');
  const isPublicAuth = url.startsWith('/api/v1/auth/login') || url.startsWith('/api/v1/auth/register') || url.startsWith('/api/v1/auth/refresh');
  if (isApi && !isPublicAuth) {
    const token = localStorage.getItem('zelqora_token');
    if (token) {
      init = init || {};
      const headers = new Headers(init.headers || (typeof input === 'object' && input.headers ? input.headers : {}));
      if (!headers.has('Authorization')) {
        headers.set('Authorization', `Bearer ${token}`);
      }
      init.headers = headers;
    }
  }
  const resp = await _nativeFetch(input, init);
  if (resp.status === 401 && isApi && !isPublicAuth && !url.startsWith('/api/v1/auth/logout') && !init._retriedAuth) {
    const newAccess = await _refreshAccessToken();
    if (newAccess) {
      const retryHeaders = new Headers(init.headers || {});
      retryHeaders.set('Authorization', `Bearer ${newAccess}`);
      return _nativeFetch(input, { ...init, headers: retryHeaders, _retriedAuth: true });
    }
  }
  return resp;
};

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </React.StrictMode>,
)

