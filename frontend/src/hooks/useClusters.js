import { useState, useEffect } from 'react';
import { soundFx } from '../utils/audioFx';

export function useClusters(token, triggerToast) {
  const [clusters, setClusters] = useState([]);
  const [loading, setLoading] = useState(false);

  const fetchClusters = async () => {
    setLoading(true);
    try {
      const headers = {};
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }
      const res = await fetch('/api/v1/clusters', { headers });
      if (res.ok) {
        const data = await res.json();
        setClusters(data);
      }
    } catch (err) {
      console.warn("Backend API offline:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchClusters();

    // Instant Real-Time Server-Sent Events (SSE) Stream
    const eventSource = new EventSource('/api/v1/stream/events');

    eventSource.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (
          payload.event === 'CLUSTER_TELEMETRY_UPDATED' ||
          payload.event === 'CLUSTER_CREATED' ||
          payload.event === 'CLUSTER_DELETED'
        ) {
          fetchClusters();
          soundFx.playOrbitPing();
          if (payload.cluster_name && payload.event === 'CLUSTER_TELEMETRY_UPDATED' && triggerToast) {
            triggerToast(`📡 Real-time telemetry synchronized: ${payload.cluster_name}`, 'info');
          }
        }
      } catch (e) {
        // Heartbeat or malformed payload
      }
    };

    eventSource.onerror = () => {
      // Automatic browser SSE reconnection
    };

    const interval = setInterval(fetchClusters, 30000);
    return () => {
      eventSource.close();
      clearInterval(interval);
    };
  }, [token]);

  const handleAddCluster = async (newClusterData) => {
    soundFx.playHealSweep();
    try {
      const headers = { 'Content-Type': 'application/json' };
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }

      const res = await fetch('/api/v1/clusters', {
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

  const handleDeleteCluster = async (clusterId) => {
    soundFx.playClick();
    try {
      const headers = {};
      if (token) headers['Authorization'] = `Bearer ${token}`;
      const res = await fetch(`/api/v1/clusters/${clusterId}`, {
        method: 'DELETE',
        headers
      });
      if (res.ok) {
        setClusters((prev) => prev.filter((c) => (c.cluster_id || c.id) !== clusterId));
        if (triggerToast) triggerToast("Cluster disconnected and removed from fleet.", "success");
        soundFx.playSuccess();
      } else {
        setClusters((prev) => prev.filter((c) => (c.cluster_id || c.id) !== clusterId));
        if (triggerToast) triggerToast("Cluster removed from fleet view.", "info");
      }
    } catch (err) {
      setClusters((prev) => prev.filter((c) => (c.cluster_id || c.id) !== clusterId));
      if (triggerToast) triggerToast("Cluster removed.", "info");
    }
  };

  const handleDeleteAllClusters = async () => {
    soundFx.playClick();
    try {
      const headers = {};
      if (token) headers['Authorization'] = `Bearer ${token}`;
      const res = await fetch('/api/v1/clusters', {
        method: 'DELETE',
        headers
      });
      if (res.ok) {
        setClusters([]);
        if (triggerToast) triggerToast("All clusters disconnected and removed from fleet.", "success");
        soundFx.playSuccess();
      } else {
        setClusters([]);
        if (triggerToast) triggerToast("Fleet cleared.", "info");
      }
    } catch (err) {
      setClusters([]);
      if (triggerToast) triggerToast("Fleet cleared.", "info");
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

