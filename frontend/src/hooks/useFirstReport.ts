import { useEffect, useState } from 'react';
import { apiFetch } from '../api/client';

const ASK_EVERY_MS = 3000;

/** Whether the cluster's agent has reported. Asks until it has; an answer that doesn't come is asked for again. */
export function useFirstReport(clusterId: string | null | undefined): boolean {
  const [reported, setReported] = useState<string | null>(null);
  const done = Boolean(clusterId) && reported === clusterId;

  useEffect(() => {
    if (!clusterId || done) return undefined;
    let cancelled = false;
    const ask = async () => {
      try {
        const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(clusterId)}/heartbeat-status`);
        const data = res.ok ? await res.json() : null;
        if (!cancelled && data?.heartbeat_received) setReported(clusterId);
      } catch {
        // The connection dropped for a moment: the next one tells.
      }
    };
    ask();
    const timer = setInterval(ask, ASK_EVERY_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [clusterId, done]);

  return done;
}
