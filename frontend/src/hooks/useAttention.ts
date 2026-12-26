import { useCallback, useEffect, useRef, useState } from 'react';
import { getJson } from '../api/fleetLists';
import type { Incident, IncidentSummary } from '../types/api';
import type { WaitingFix } from '../utils/attention';
import { messageOf } from '../utils/incidents';
import { REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import { useFleetList } from './useFleetList';

const REFRESH_MS = 30_000;
const SEARCH_DELAY_MS = 300;
const INCIDENTS = 100;
const FAILING_PODS = 50;
/** Stands for the clusters there were at first, however many. */
const FIRST_FLEET = -1;
/** The most fixes the server lists; at this number there may be more. */
export const FIXES_LIMIT = 50;

/** What `load` answers, again every 30 seconds and when a fix changes. After a failure the last answer stays. */
function useRefreshed<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const request = useRef(0);

  const reload = useCallback(async () => {
    const id = ++request.current;
    try {
      const answer = await load();
      if (request.current !== id) return; // a later request answers instead
      setData(answer);
      setError('');
    } catch (err) {
      if (request.current === id) setError(messageOf(err));
    }
  }, [load]);

  useEffect(() => {
    reload();
    const timer = setInterval(() => { if (!document.hidden) reload(); }, REFRESH_MS);
    window.addEventListener(REMEDIATION_UPDATE_EVENT, reload);
    return () => {
      request.current += 1;
      clearInterval(timer);
      window.removeEventListener(REMEDIATION_UPDATE_EVENT, reload);
    };
  }, [reload]);

  return { data, error, reload };
}

const loadFixes = async () =>
  (await getJson<{ approvals?: WaitingFix[] }>('/api/v1/remediations/approvals?status=PENDING_APPROVAL')).approvals || [];

/**
 * The open incidents, the fixes waiting for approval and the failing pods, narrowed to the header's search.
 * They load at once, also while the clusters are still loading (`clusterCount` is null).
 */
export function useAttention(clusterCount: number | null, search: string) {
  // Learning the count is no change of the fleet: the failing pods load again only when it differs later.
  const [firstCount, setFirstCount] = useState(clusterCount);
  if (firstCount === null && clusterCount !== null) setFirstCount(clusterCount);
  const fleet = clusterCount === null || clusterCount === (firstCount ?? clusterCount) ? FIRST_FLEET : clusterCount;

  const wanted = search.trim().slice(0, 200);
  const [q, setQ] = useState(wanted);
  useEffect(() => {
    if (wanted === q) return undefined;
    const timer = setTimeout(() => setQ(wanted), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [wanted, q]);

  const loadIncidents = useCallback(async () => {
    const query = new URLSearchParams({ status: 'ACTIVE', ...(q && { q }) }).toString();
    const [rows, counts] = await Promise.all([
      getJson<Incident[]>(`/api/v1/incidents?${query}&limit=${INCIDENTS}`),
      getJson<IncidentSummary>(`/api/v1/incidents/summary?${query}`),
    ]);
    return { rows, open: Math.max(Number(counts.open) || 0, rows.length) };
  }, [q]);

  const incidents = useRefreshed(loadIncidents);
  const fixes = useRefreshed(loadFixes);
  const pods = useFleetList('failing-pods', { clusterCount: fleet, pageSize: FAILING_PODS, search });
  return { incidents, fixes, pods, search: q };
}
