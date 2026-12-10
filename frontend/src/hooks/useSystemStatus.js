import { useEffect, useState } from 'react';
import { apiFetch } from '../api/client';

const POLL_MS = 60_000;

/**
 * Backend build version and readiness from GET /api/v1/system/status (the same checks as /readyz).
 * Returns { version, ready, loaded, actionSigningPublicKey }: ready is null until the first answer, false when the
 * API is unreachable. actionSigningPublicKey is the key agents check fixes with, null when the server has none.
 */
export default function useSystemStatus() {
  const [status, setStatus] = useState({ version: null, ready: null, loaded: false, actionSigningPublicKey: null });

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      apiFetch('/api/v1/system/status')
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (cancelled) return;
          setStatus({
            version: data?.version ?? null,
            ready: data ? Boolean(data.ready) : false,
            loaded: true,
            actionSigningPublicKey: data?.action_signing_public_key ?? null,
          });
        })
        .catch(() => {
          if (!cancelled) setStatus((prev) => ({ ...prev, ready: false, loaded: true }));
        });
    load();
    const timer = setInterval(load, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  return status;
}
