import { useEffect, useState } from 'react';
import { apiFetch } from '../api/client';

const POLL_MS = 60_000;

export interface SystemStatus {
  /** Backend build version, null until known. */
  version: string | null;
  /** null until the first answer, false when the API is unreachable or not ready. */
  ready: boolean | null;
  loaded: boolean;
  /** The key agents check fixes with, null when the server has none. */
  actionSigningPublicKey: string | null;
  /** Whether this server has the API's interactive documentation at /docs. */
  apiDocs: boolean;
}

/** GET /api/v1/system/status */
interface SystemStatusResponse {
  version?: string | null;
  ready?: boolean;
  action_signing_public_key?: string | null;
  api_docs?: boolean;
}

/**
 * Backend build version and readiness from GET /api/v1/system/status (the same checks as /readyz), polled every
 * minute.
 */
export default function useSystemStatus(): SystemStatus {
  const [status, setStatus] = useState<SystemStatus>({ version: null, ready: null, loaded: false, actionSigningPublicKey: null, apiDocs: false });

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      apiFetch('/api/v1/system/status')
        .then((res) => (res.ok ? (res.json() as Promise<SystemStatusResponse>) : null))
        .then((data) => {
          if (cancelled) return;
          setStatus({
            version: data?.version ?? null,
            ready: data ? Boolean(data.ready) : false,
            loaded: true,
            actionSigningPublicKey: data?.action_signing_public_key ?? null,
            apiDocs: data?.api_docs === true,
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
