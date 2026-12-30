import { useState, useEffect, useCallback, useRef } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import { soundFx } from '../utils/audioFx';
import { apiFetch } from '../api/client';
import { fetchAllClusters } from '../api/clusterPages';
import { describeAction, describeRemediationStatus, fixDetails, REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';
import type { ClusterOverview, ClusterSummary } from '../types/api';
import type { TriggerToast } from './useToast';

/** A cluster as the fleet views hold it: the API's summary, plus the fix the live stream says is running. */
export type FleetCluster = ClusterSummary & {
  is_remediating?: boolean;
  remediating_pod?: string;
};

/** A message on /api/v1/stream/events. */
interface StreamEvent {
  event?: string;
  cluster_data?: Partial<FleetCluster>;
  cluster_id?: string;
  cluster_name?: string;
  namespace?: string;
  pod_name?: string;
  status?: string;
  action_type?: string;
  post_heal_pod_status?: string;
  verification_details?: string;
  /** How the fix reached the cluster, when the agent didn't run it. */
  via?: string;
}

export interface AddClusterResult {
  success: boolean;
  /** With the agent's token, shown only now. */
  cluster?: ClusterOverview;
  error?: string;
}

export interface UseClustersResult {
  clusters: FleetCluster[];
  setClusters: Dispatch<SetStateAction<FleetCluster[]>>;
  loading: boolean;
  /** When the list was last loaded; null until then. */
  loadedAt: number | null;
  /** Why the last try to load it failed; the clusters stay as they were. */
  loadError: string;
  fetchClusters: () => Promise<void>;
  handleAddCluster: (newClusterData: Record<string, unknown>) => Promise<AddClusterResult>;
  handleDeleteCluster: (clusterId: string) => Promise<void>;
  handleDeleteAllClusters: () => Promise<void>;
}

/** The made-up cluster to try the app with, as the server is asked for it. */
export const DEMO_CLUSTER = {
  name: 'Demo cluster',
  provider: 'Kubernetes Sandbox',
  kubeconfig_content: '',
  is_mock: true,
  connection_mode: 'mock',
};

const clusterKey = (c: Partial<FleetCluster>): string | undefined => c.cluster_id || c.id;
const errorText = (err: unknown): string | undefined => (err instanceof Error ? err.message : undefined);

export function useClusters(token: string | null, triggerToast?: TriggerToast | null): UseClustersResult {
  const [clusters, setClusters] = useState<FleetCluster[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadedAt, setLoadedAt] = useState<number | null>(null);
  const [loadError, setLoadError] = useState('');
  const triggerToastRef = useRef(triggerToast);
  const sessionRef = useRef(token);

  // When the session ends (signed out, expired, organization deleted) its clusters leave the screen. A renewed token
  // is the same session and keeps them.
  useEffect(() => {
    if (sessionRef.current && !token) {
      setClusters([]);
      setLoadedAt(null);
      setLoadError('');
    }
    sessionRef.current = token;
  }, [token]);

  useEffect(() => {
    triggerToastRef.current = triggerToast;
  }, [triggerToast]);

  const fetchClusters = useCallback(async () => {
    setLoading(true);
    try {
      const headers: Record<string, string> = {};
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }
      const fetched = await fetchAllClusters<FleetCluster>(apiFetch, { headers });
      // An answer for a token that was replaced meanwhile is dropped: the new one loads its own list.
      if (sessionRef.current !== token) return;
      setClusters(fetched);
      setLoadedAt(Date.now());
      setLoadError('');
    } catch (err) {
      console.warn("Backend API offline:", err);
      // A failed fetch() has a technical message; fetchAllClusters' own errors say what the server answered.
      if (sessionRef.current === token) setLoadError(err instanceof TypeError ? "the server can't be reached." : `${errorText(err) || 'unknown error'}.`);
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    if (!token) return undefined; // signed out: the server has nothing to say
    fetchClusters();

    // Instant Real-Time Server-Sent Events (SSE) Stream using short-lived scoped stream token
    let eventSource: EventSource | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    let sseAttempts = 0;
    let cancelled = false;

    const handleMessage = (event: MessageEvent<string>) => {
      try {
        const payload = JSON.parse(event.data) as StreamEvent;

        // 1. Live Telemetry Update: 0ms in-memory merge. Silent: every cluster's agent sends one each 15 seconds.
        if (payload.event === 'CLUSTER_TELEMETRY_UPDATED') {
          if (payload.cluster_data) {
            const incoming = payload.cluster_data;
            setClusters((prev) => {
              const idx = prev.findIndex((c) => clusterKey(c) === clusterKey(incoming));
              if (idx >= 0) {
                const next = [...prev];
                next[idx] = { ...next[idx], ...incoming, is_remediating: false };
                return next;
              }
              return [...prev, incoming as FleetCluster];
            });
          } else {
            fetchClusters();
          }
        }

        // 2. Cluster Registration: Instant append
        else if (payload.event === 'CLUSTER_CREATED') {
          if (payload.cluster_data) {
            const newCluster = payload.cluster_data as FleetCluster;
            setClusters((prev) => {
              const exists = prev.some((c) => clusterKey(c) === clusterKey(newCluster));
              if (exists) return prev;
              return [...prev, newCluster];
            });
          } else {
            fetchClusters();
          }
          soundFx.playOrbitPing();
        }

        // 3. Cluster Deletion: Instant filter
        else if (payload.event === 'CLUSTER_DELETED') {
          if (payload.cluster_id === 'all') {
            setClusters([]);
          } else {
            setClusters((prev) => prev.filter((c) => clusterKey(c) !== payload.cluster_id));
          }
          soundFx.playClick();
        }

        // 4. Optimistic Remediation: Instant status feedback
        else if (payload.event === 'REMEDIATION_TRIGGERED') {
          setClusters((prev) => prev.map((c) => {
            if (clusterKey(c) === payload.cluster_id) {
              return {
                ...c,
                is_remediating: true,
                remediating_pod: payload.pod_name
              };
            }
            return c;
          }));
        }

        // 5. The agent's dry run of a fix waiting for approval: the Approvals page shows it
        else if (payload.event === 'REMEDIATION_DRY_RUN') {
          window.dispatchEvent(new CustomEvent(REMEDIATION_UPDATE_EVENT, { detail: { cluster_id: payload.cluster_id } }));
        }

        // 6. The agent's result for a fix, a verified fix whose error came back, or a waiting fix that expired
        else if (['REMEDIATION_VERIFIED', 'REMEDIATION_REGRESSED', 'REMEDIATION_EXPIRED'].includes(payload.event ?? '')) {
          fetchClusters();
          window.dispatchEvent(new CustomEvent(REMEDIATION_UPDATE_EVENT, { detail: { cluster_id: payload.cluster_id } }));
          const where = `${payload.cluster_name || payload.cluster_id}: ${payload.namespace}/${payload.pod_name}`;
          if (payload.status === 'COMPLETED' && payload.via !== 'pull_request') {
            soundFx.playSuccess();
            if (triggerToastRef.current) {
              const facts = [
                `${describeRemediationStatus(payload.status).label} on ${where}.`,
                payload.action_type && `What was done: ${describeAction(payload.action_type)}.`,
                payload.post_heal_pod_status && `State now: ${payload.post_heal_pod_status}.`,
              ];
              triggerToastRef.current(facts.filter(Boolean).join(' '), 'success');
            }
          } else if (triggerToastRef.current) {
            const view = describeRemediationStatus(payload.status);
            const details = fixDetails(payload.verification_details);
            triggerToastRef.current(`${view.label} on ${where}.${details && ` ${details}`}`, view.tone === 'bad' ? 'error' : 'info');
          }
        }
      } catch {
        // Heartbeat or malformed payload
      }
    };

    const startStream = async () => {
      const bearerToken = token || localStorage.getItem('zelqora_token') || '';
      let streamToken = '';
      if (bearerToken) {
        try {
          const stRes = await apiFetch('/api/v1/auth/stream-token', {
            method: 'POST',
            headers: { Authorization: `Bearer ${bearerToken}` },
          });
          if (stRes.ok) {
            const stData = (await stRes.json()) as { stream_token?: string } | null;
            streamToken = stData?.stream_token || '';
          }
        } catch {
          // No stream token: the stream opens without one and the server decides what it may send.
        }
      }
      if (cancelled) return;
      const source = new EventSource('/api/v1/stream/events' + (streamToken ? `?token=${encodeURIComponent(streamToken)}` : ''));
      eventSource = source;
      source.onmessage = handleMessage;

      source.onopen = () => {
        sseAttempts = 0;
      };

      source.onerror = () => {
        if (eventSource) {
          eventSource.close();
          eventSource = null;
        }
        if (!cancelled) {
          const delay = Math.min(3000 * Math.pow(2, sseAttempts), 15000);
          sseAttempts++;
          clearTimeout(reconnectTimer);
          reconnectTimer = setTimeout(() => {
            if (!cancelled) startStream();
          }, delay);
        }
      };
    };

    startStream();

    const interval = setInterval(fetchClusters, 30000);
    return () => {
      cancelled = true;
      clearTimeout(reconnectTimer);
      if (eventSource) eventSource.close();
      clearInterval(interval);
    };
  }, [token, fetchClusters]);

  const authHeaders = (): Record<string, string> => (token ? { Authorization: `Bearer ${token}` } : {});

  const handleAddCluster = async (newClusterData: Record<string, unknown>): Promise<AddClusterResult> => {
    soundFx.playHealSweep();
    try {
      const res = await apiFetch('/api/v1/clusters', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify(newClusterData)
      });
      const data = (await res.json().catch(() => ({}))) as ClusterOverview & { detail?: string };
      if (res.ok) {
        // The live stream may have announced it already, before this answer.
        setClusters((prev) => (prev.some((c) => clusterKey(c) === clusterKey(data)) ? prev : [...prev, data]));
        const added = newClusterData.is_mock ? 'Demo cluster added.'
          : newClusterData.connection_mode === 'agent-push' ? 'Cluster added. It shows data once its agent reports.' : 'Cluster connected.';
        if (triggerToast) triggerToast(added, "success");
        return { success: true, cluster: data };
      } else {
        const errorMsg = data.detail || `Registration failed with status ${res.status}`;
        if (triggerToast) triggerToast(`Validation Error: ${errorMsg}`, "error");
        return { success: false, error: errorMsg };
      }
    } catch (err) {
      console.error("Failed to register cluster:", err);
      const errorMsg = errorText(err) || "Failed to connect to backend API";
      if (triggerToast) triggerToast(errorMsg, "error");
      return { success: false, error: errorMsg };
    }
  };

  // A cluster leaves the view only when the server removed it (or it was already gone). A refused or failed delete
  // keeps it and says why: it still exists, and hiding it would only bring it back at the next refresh.
  const deleteFailure = async (res: Response): Promise<string> => {
    const data = (await res.json().catch(() => ({}))) as { detail?: string } | null;
    return data?.detail || `the server answered ${res.status}`;
  };

  const handleDeleteCluster = async (clusterId: string): Promise<void> => {
    soundFx.playClick();
    try {
      const res = await apiFetch(`/api/v1/clusters/${clusterId}`, {
        method: 'DELETE',
        headers: authHeaders()
      });
      if (res.ok || res.status === 404) {
        setClusters((prev) => prev.filter((c) => clusterKey(c) !== clusterId));
        if (triggerToast) triggerToast("Cluster disconnected and removed from fleet.", "success");
        soundFx.playSuccess();
      } else if (triggerToast) {
        triggerToast(`Couldn't remove the cluster: ${await deleteFailure(res)}.`, "error");
      }
    } catch (err) {
      if (triggerToast) triggerToast(`Couldn't remove the cluster: ${errorText(err) || 'the server could not be reached'}.`, "error");
    }
  };

  const handleDeleteAllClusters = async (): Promise<void> => {
    soundFx.playClick();
    try {
      const res = await apiFetch('/api/v1/clusters', {
        method: 'DELETE',
        headers: authHeaders()
      });
      if (res.ok) {
        setClusters([]);
        if (triggerToast) triggerToast("All clusters were removed.", "success");
        soundFx.playSuccess();
      } else if (triggerToast) {
        triggerToast(`Couldn't remove the clusters: ${await deleteFailure(res)}.`, "error");
      }
    } catch (err) {
      if (triggerToast) triggerToast(`Couldn't remove the clusters: ${errorText(err) || 'the server could not be reached'}.`, "error");
    }
  };

  return {
    clusters,
    setClusters,
    loading,
    loadedAt,
    loadError,
    fetchClusters,
    handleAddCluster,
    handleDeleteCluster,
    handleDeleteAllClusters
  };
}
