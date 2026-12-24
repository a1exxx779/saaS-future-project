import { useCallback, useEffect, useRef, useState } from 'react';
import { getJson } from '../api/fleetLists';
import { messageOf } from '../utils/incidents';
import type { ClusterOverview } from '../types/api';
import type { FleetCluster } from './useClusters';

export interface ClusterDetailState {
  /** Null until the first answer. */
  detail: ClusterOverview | null;
  error: string;
  reload: () => void;
}

/**
 * The open cluster's pods, nodes and namespaces. The list doesn't have them, so they load when the cluster opens, and
 * again each time its summary changes: a live event or the list's refresh brings a new one.
 */
export function useClusterDetail(summary: FleetCluster): ClusterDetailState {
  const clusterId = summary.cluster_id || summary.id || '';
  const [state, setState] = useState<{ detail: ClusterOverview | null; error: string }>({ detail: null, error: '' });
  // One request at a time; a change during one asks again after it, so the last answer is never older than the change.
  const running = useRef(false);
  const again = useRef(false);
  const open = useRef(true);

  const load = useCallback(async () => {
    if (running.current) {
      again.current = true;
      return;
    }
    running.current = true;
    do {
      again.current = false;
      try {
        const detail = await getJson<ClusterOverview>(`/api/v1/clusters/${encodeURIComponent(clusterId)}`);
        if (open.current) setState({ detail, error: '' });
      } catch (err) {
        if (open.current) setState((prev) => ({ ...prev, error: messageOf(err) }));
      }
    } while (again.current && open.current);
    running.current = false;
  }, [clusterId]);

  useEffect(() => {
    open.current = true;
    return () => { open.current = false; };
  }, []);

  useEffect(() => { load(); }, [load, summary]);

  return { ...state, reload: load };
}
