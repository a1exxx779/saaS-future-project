import { useState, useEffect, useCallback, useRef } from 'react';
import { soundFx } from '../utils/audioFx';
import { apiFetch } from '../api/client';
import { fetchAllClusters } from '../api/clusterPages';
import { describeRemediationStatus, REMEDIATION_UPDATE_EVENT } from '../utils/remediationStatus';

export function useClusters(token, triggerToast) {
  const [clusters, setClusters] = useState([]);
  const [loading, setLoading] = useState(false);
  const triggerToastRef = useRef(triggerToast);

  useEffect(() => {
    triggerToastRef.current = triggerToast;
  }, [triggerToast]);

  const fetchClusters = useCallback(async () => {
    setLoading(true);
    try {
      const headers = {};
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }
      setClusters(await fetchAllClusters(apiFetch, { headers }));
    } catch (err) {
      console.warn("Backend API offline:", err);
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    fetchClusters();

    // Instant Real-Time Server-Sent Events (SSE) Stream using short-lived scoped stream token
    let eventSource = null;
    let reconnectTimer = null;
    let sseAttempts = 0;
    let cancelled = false;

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
            const stData = await stRes.json();
            streamToken = stData?.stream_token || '';
          }
        } catch {}
      }
      if (cancelled) return;
      eventSource = new EventSource('/api/v1/stream/events' + (streamToken ? `?token=${encodeURIComponent(streamToken)}` : ''));
      eventSource.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data);

        // 1. Live Telemetry Update: 0ms in-memory merge
        if (payload.event === 'CLUSTER_TELEMETRY_UPDATED') {
          if (payload.cluster_data) {
            const incoming = payload.cluster_data;
            setClusters((prev) => {
              const idx = prev.findIndex((c) => (c.cluster_id || c.id) === (incoming.cluster_id || incoming.id));
              if (idx >= 0) {
                const next = [...prev];
                next[idx] = { ...next[idx], ...incoming, is_remediating: false };
                return next;
              }
              return [...prev, incoming];
            });
          } else {
            fetchClusters();
          }
          soundFx.playOrbitPing();
          if (payload.cluster_name && triggerToastRef.current) {
            triggerToastRef.current(`📡 Real-time telemetry synchronized: ${payload.cluster_name}`, 'info');
          }
        }

        // 2. Cluster Registration: Instant append
        else if (payload.event === 'CLUSTER_CREATED') {
          if (payload.cluster_data) {
            const newCluster = payload.cluster_data;
            setClusters((prev) => {
              const exists = prev.some((c) => (c.cluster_id || c.id) === (newCluster.cluster_id || newCluster.id));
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
            setClusters((prev) => prev.filter((c) => (c.cluster_id || c.id) !== payload.cluster_id));
          }
          soundFx.playClick();
        }

        // 4. Optimistic Remediation: Instant status feedback
        else if (payload.event === 'REMEDIATION_TRIGGERED') {
          setClusters((prev) => prev.map((c) => {
            if ((c.cluster_id || c.id) === payload.cluster_id) {
              return {
                ...c,
                is_remediating: true,
                remediating_pod: payload.pod_name
              };
            }
            return c;
          }));
        }

        // 5. The agent's result for a fix, a verified fix whose error came back, or a waiting fix that expired
        else if (['REMEDIATION_VERIFIED', 'REMEDIATION_REGRESSED', 'REMEDIATION_EXPIRED'].includes(payload.event)) {
          fetchClusters();
          window.dispatchEvent(new CustomEvent(REMEDIATION_UPDATE_EVENT, { detail: { cluster_id: payload.cluster_id } }));
          const where = `${payload.cluster_name || payload.cluster_id}: ${payload.namespace}/${payload.pod_name}`;
          if (payload.status === 'COMPLETED') {
            soundFx.playSuccess();
            if (triggerToastRef.current) {
              triggerToastRef.current(
                `✅ Self-Heal Verified on ${where} (${payload.post_heal_pod_status || 'Healthy'})`,
                'success'
              );
            }
          } else if (triggerToastRef.current) {
            const view = describeRemediationStatus(payload.status);
            const details = payload.verification_details ? ` ${payload.verification_details}` : '';
            triggerToastRef.current(`${view.label} on ${where}.${details}`, view.tone === 'bad' ? 'error' : 'info');
          }
        }
      } catch {
        // Heartbeat or malformed payload
      }
    };

      eventSource.onopen = () => {
        sseAttempts = 0;
      };

      eventSource.onerror = () => {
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

  const handleAddCluster = async (newClusterData) => {
    soundFx.playHealSweep();
    try {
      const headers = { 'Content-Type': 'application/json' };
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }

      const res = await apiFetch('/api/v1/clusters', {
        method: 'POST',
        headers,
        body: JSON.stringify(newClusterData)
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        setClusters((prev) => [...prev, data]);
        if (triggerToast) triggerToast("Cluster connected & saved to ZELQORA database!", "success");
        return { success: true, cluster: data };
      } else {
        const errorMsg = data.detail || `Registration failed with status ${res.status}`;
        if (triggerToast) triggerToast(`Validation Error: ${errorMsg}`, "error");
        return { success: false, error: errorMsg };
      }
    } catch (err) {
      console.error("Failed to register cluster:", err);
      const errorMsg = err.message || "Failed to connect to backend API";
      if (triggerToast) triggerToast(errorMsg, "error");
      return { success: false, error: errorMsg };
    }
  };

  // A cluster leaves the view only when the server removed it (or it was already gone). A refused or failed delete
  // keeps it and says why: it still exists, and hiding it would only bring it back at the next refresh.
  const deleteFailure = async (res) => {
    const data = await res.json().catch(() => ({}));
    return data?.detail || `the server answered ${res.status}`;
  };

  const handleDeleteCluster = async (clusterId) => {
    soundFx.playClick();
    try {
      const headers = {};
      if (token) headers['Authorization'] = `Bearer ${token}`;
      const res = await apiFetch(`/api/v1/clusters/${clusterId}`, {
        method: 'DELETE',
        headers
      });
      if (res.ok || res.status === 404) {
        setClusters((prev) => prev.filter((c) => (c.cluster_id || c.id) !== clusterId));
        if (triggerToast) triggerToast("Cluster disconnected and removed from fleet.", "success");
        soundFx.playSuccess();
      } else if (triggerToast) {
        triggerToast(`Couldn't remove the cluster: ${await deleteFailure(res)}.`, "error");
      }
    } catch (err) {
      if (triggerToast) triggerToast(`Couldn't remove the cluster: ${err?.message || 'the server could not be reached'}.`, "error");
    }
  };

  const handleDeleteAllClusters = async () => {
    soundFx.playClick();
    try {
      const headers = {};
      if (token) headers['Authorization'] = `Bearer ${token}`;
      const res = await apiFetch('/api/v1/clusters', {
        method: 'DELETE',
        headers
      });
      if (res.ok) {
        setClusters([]);
        if (triggerToast) triggerToast("All clusters disconnected and removed from fleet.", "success");
        soundFx.playSuccess();
      } else if (triggerToast) {
        triggerToast(`Couldn't remove the clusters: ${await deleteFailure(res)}.`, "error");
      }
    } catch (err) {
      if (triggerToast) triggerToast(`Couldn't remove the clusters: ${err?.message || 'the server could not be reached'}.`, "error");
    }
  };

  return {
    clusters,
    setClusters,
    loading,
    fetchClusters,
    handleAddCluster,
    handleDeleteCluster,
    handleDeleteAllClusters
  };
}

