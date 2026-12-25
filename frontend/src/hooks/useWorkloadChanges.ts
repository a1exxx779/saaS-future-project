import { useCallback, useEffect, useRef, useState } from 'react';
import { getJson } from '../api/fleetLists';
import type { WorkloadChange } from '../types/api';
import { messageOf } from '../utils/incidents';

/** What the server recorded about one cluster's workloads: the latest changes, loaded again when `report` changes. */
export function useWorkloadChanges(clusterId: string, report?: string | null) {
  const [shown, setShown] = useState<{ clusterId: string; items: WorkloadChange[] | null; error: string }>({ clusterId, items: null, error: '' });
  const [loading, setLoading] = useState(false);
  const request = useRef(0);

  const reload = useCallback(async () => {
    const id = ++request.current;
    if (!clusterId) return;
    setLoading(true);
    let items: WorkloadChange[] | null = null;
    let error = '';
    try {
      items = (await getJson<{ changes?: WorkloadChange[] }>(`/api/v1/clusters/${encodeURIComponent(clusterId)}/changes`)).changes || [];
    } catch (err) {
      error = messageOf(err);
    }
    if (request.current !== id) return; // a later request answers instead
    // After a failure this cluster's last list stays. An empty one would read as "nothing changed".
    setShown((last) => ({ clusterId, error, items: items || (last.clusterId === clusterId ? last.items : null) }));
    setLoading(false);
  }, [clusterId]);

  useEffect(() => {
    reload();
    return () => { request.current += 1; };
  }, [reload, report]);

  // Another cluster's changes are never shown under this one's name.
  if (!clusterId) return { items: [], error: '', loading: false, reload };
  return shown.clusterId === clusterId ? { ...shown, loading, reload } : { items: null, error: '', loading, reload };
}
