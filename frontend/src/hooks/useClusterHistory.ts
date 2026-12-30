import { useCallback, useEffect, useRef, useState } from 'react';
import { getJson } from '../api/fleetLists';
import type { ClusterEvent, Incident, RemediationAction, TelemetryTrendPoint, WorkloadChange } from '../types/api';
import { LIST_LIMITS } from '../utils/clusterHistory';
import type { HistorySources } from '../utils/clusterHistory';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

/** The server adds a point to the history once a minute. */
const RELOAD_MS = 60_000;

interface Loaded extends HistorySources {
  /** Every recorded step, the newest first; the latest 50. */
  events: ClusterEvent[] | null;
}

const NOTHING: Loaded = { points: null, incidents: null, changes: null, fixes: null, events: null };
const NAMES: Record<keyof Loaded, string> = {
  points: 'CPU and memory', incidents: 'the incidents', changes: 'the workload changes', fixes: 'the fixes', events: 'the recorded steps',
};

async function listFrom<T>(url: string, list: (body: Record<string, unknown>) => unknown = (body) => body): Promise<T[]> {
  const items = list(await getJson<Record<string, unknown>>(url));
  if (!Array.isArray(items)) throw new Error("the server's answer couldn't be read.");
  return items as T[];
}

interface Shown {
  clusterId: string;
  data: Loaded;
  /** When it was loaded; null before the first answer. */
  at: number | null;
  /** What the last attempt couldn't load, in words. */
  failed: string[];
}

/** One cluster's last 24 hours, loaded again every minute. What fails to load keeps its last answer and is named. */
export function useClusterHistory(clusterId: string) {
  const [shown, setShown] = useState<Shown>({ clusterId, data: NOTHING, at: null, failed: [] });
  const [loading, setLoading] = useState(false);
  const request = useRef(0);

  const reload = useCallback(async () => {
    const id = ++request.current;
    setLoading(true);
    const of = `/api/v1/clusters/${encodeURIComponent(clusterId)}`;
    const [points, incidents, changes, fixes, events] = await Promise.allSettled([
      listFrom<TelemetryTrendPoint>(`${of}/trends`, (body) => body.points),
      listFrom<Incident>(`/api/v1/incidents?cluster_id=${encodeURIComponent(clusterId)}&since_hours=24&limit=${LIST_LIMITS.incidents}`),
      listFrom<WorkloadChange>(`${of}/changes`, (body) => body.changes),
      listFrom<RemediationAction>(`${of}/remediation-status`, (body) => body.actions),
      listFrom<ClusterEvent>(`${of}/events`),
    ]);
    if (request.current !== id) return; // a later request answers instead
    const answers = { points, incidents, changes, fixes, events };
    const failed = (Object.keys(answers) as (keyof Loaded)[]).filter((key) => answers[key].status === 'rejected');
    const got = Object.fromEntries(Object.entries(answers).flatMap(([key, answer]) => (answer.status === 'fulfilled' ? [[key, answer.value]] : [])));
    setShown((last) => ({ clusterId, at: Date.now(), failed: failed.map((key) => NAMES[key]), data: { ...(last.clusterId === clusterId ? last.data : NOTHING), ...got } }));
    setLoading(false);
  }, [clusterId]);

  useEffect(() => {
    reload();
    const timer = setInterval(reload, RELOAD_MS);
    const onUpdate = (event: Event) => {
      if ((event as CustomEvent<{ cluster_id?: string } | null>).detail?.cluster_id === clusterId) reload();
    };
    window.addEventListener(REMEDIATION_UPDATE_EVENT, onUpdate);
    return () => {
      request.current += 1;
      clearInterval(timer);
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, onUpdate);
    };
  }, [clusterId, reload]);

  // Another cluster's history is never shown under this one's name.
  return shown.clusterId === clusterId ? { ...shown, loading, reload } : { clusterId, data: NOTHING, at: null, failed: [], loading, reload };
}
