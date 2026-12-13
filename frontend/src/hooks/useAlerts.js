import { useState, useEffect } from 'react';
import { soundFx } from '../utils/audioFx';
import { apiFetch } from '../api/client';

export function useAlerts(clusters = [], externalTriggerToast = null) {
  const [alertToast, setAlertToast] = useState(null);
  const [sirenActive, setSirenActive] = useState(false);
  const [alertPersona, setAlertPersona] = useState(() => localStorage.getItem('zelqora_alert_persona') || 'devops_witty');
  const [retentionDays, setRetentionDays] = useState(7);

  // Alert destinations are stored per organization on the server now. Clear the browser-only
  // Slack URL that older versions kept here: nothing reads it, and it may hold a webhook secret.
  useEffect(() => {
    try {
      localStorage.removeItem('zelqora_slack_url');
    } catch {
      // Storage unavailable (private mode); nothing to clear.
    }
  }, []);

  const triggerToast = (msg, type = "info") => {
    if (externalTriggerToast) {
      externalTriggerToast(msg, type);
    } else {
      setAlertToast({ msg, type });
      setTimeout(() => setAlertToast(null), 4000);
    }
  };

  const handleSoundTest = async (soundType) => {
    if (soundType === 'siren') {
      setSirenActive(true);
      soundFx.playWarningSiren();
      setTimeout(() => setSirenActive(false), 3000);
    } else if (soundType === 'heal') {
      soundFx.playHealSweep();
    } else if (soundType === 'orbit') {
      soundFx.playOrbitPing();
    } else if (soundType === 'click') {
      soundFx.playClick();
    } else if (soundType === 'success') {
      soundFx.playSuccess();
    }

    const activeClusters = clusters || [];
    if (activeClusters.length === 0) {
      triggerToast("Sound test played. No clusters are connected yet.", "info");
      return;
    }

    const allLiveIssues = activeClusters.flatMap((c) => (c.issues || []).map((i) => ({ ...i, cluster_name: c.name })));
    if (allLiveIssues.length > 0) {
      const topIssue = allLiveIssues[0];
      triggerToast(`Sound test played. Top live issue: pod ${topIssue.pod_name} is ${topIssue.status} in ${topIssue.namespace} (${topIssue.cluster_name}).`, "warning");
    } else {
      soundFx.playOrbitPing();
      triggerToast(`Sound test played. All ${activeClusters.length} connected cluster(s) are healthy.`, "success");
    }
  };

  // Says what the server did: how many records it removed, or why it removed none (purging needs the admin role).
  const handlePurgeMetrics = async () => {
    soundFx.playClick();
    try {
      const res = await apiFetch(`/api/v1/system/purge-metrics?days=${retentionDays}`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        const purged = typeof data?.purged_records === 'number' ? `${data.purged_records} telemetry records` : 'Telemetry records';
        triggerToast(`${purged} older than ${data?.retention_days ?? retentionDays} days purged.`, "success");
      } else {
        triggerToast(`Metrics weren't purged: ${data?.detail || `the server answered ${res.status}`}.`, "error");
      }
    } catch (err) {
      triggerToast(`Metrics weren't purged: ${err?.message || 'the server could not be reached'}.`, "error");
    }
  };

  return {
    alertToast,
    triggerToast,
    sirenActive,
    setSirenActive,
    alertPersona,
    setAlertPersona,
    retentionDays,
    setRetentionDays,
    handleSoundTest,
    handlePurgeMetrics,
  };
}
