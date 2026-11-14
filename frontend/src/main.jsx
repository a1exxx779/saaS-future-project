import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.jsx'
import ErrorBoundary from './components/ErrorBoundary.jsx'
import './index.css'

// Global Authenticated API Interceptor: attaches Bearer token automatically to all /api/v1/ calls
const _nativeFetch = window.fetch;
window.fetch = async (input, init = {}) => {
  let url = typeof input === 'string' ? input : (input && input.url ? input.url : '');
  if (url.startsWith('/api/v1/') && !url.startsWith('/api/v1/auth/login') && !url.startsWith('/api/v1/auth/register')) {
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
  return _nativeFetch(input, init);
};

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </React.StrictMode>,
)

