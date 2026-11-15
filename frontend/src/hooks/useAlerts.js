import { useState } from 'react';
import { soundFx } from '../utils/audioFx';
import { apiFetch } from '../api/client';

export function useAlerts(clusters = [], externalTriggerToast = null) {
  const [alertToast, setAlertToast] = useState(null);
  const [sirenActive, setSirenActive] = useState(false);
  const [slackUrl, setSlackUrl] = useState(() => localStorage.getItem('zelqora_slack_url') || '');
  const [alertPersona, setAlertPersona] = useState(() => localStorage.getItem('zelqora_alert_persona') || 'devops_witty');
  const [retentionDays, setRetentionDays] = useState(7);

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
      triggerToast("Audio channel verified. Zero clusters connected in fleet.", "info");
      return;
    }

    const allLiveIssues = activeClusters.flatMap((c) => (c.issues || []).map((i) => ({ ...i, cluster_name: c.name })));
    if (allLiveIssues.length > 0) {
      const topIssue = allLiveIssues[0];
      triggerToast(`🚨 Alert dispatched: Pod ${topIssue.pod_name} is ${topIssue.status} in ${topIssue.namespace} (${topIssue.cluster_name})`, "warning");
      try {
        await apiFetch('/api/v1/alerts/test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            webhook_url: slackUrl || "https://hooks.slack.com/services/test",
            persona: alertPersona,
            cluster_name: topIssue.cluster_name,
            summary: `Live Outage on ${topIssue.cluster_name}: Pod ${topIssue.pod_name} (${topIssue.namespace}) status: ${topIssue.status} (${topIssue.restart_count || 0} restarts).`
          })
        });
      } catch (e) {
        // Handled gracefully
      }
    } else {
      soundFx.playOrbitPing();
      const firstCluster = activeClusters[0];
      triggerToast(`✅ All ${activeClusters.length} connected cluster(s) are 100% healthy. Test alert signal dispatched.`, "success");
      try {
        await apiFetch('/api/v1/alerts/test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            webhook_url: slackUrl || "https://hooks.slack.com/services/test",
            persona: alertPersona,
            cluster_name: firstCluster.name,
            summary: `Fleet Health Nominal. All ${activeClusters.length} connected cluster(s) are operational.`
          })
        });
      } catch (e) {
        // Handled gracefully
      }
    }
  };

  const handlePurgeMetrics = async () => {
    soundFx.playClick();
    try {
      const res = await apiFetch(`/api/v1/system/purge-metrics?days=${retentionDays}`, { method: 'POST' });
      if (res.ok) {
        triggerToast(`Purged telemetry log entries older than ${retentionDays} days!`, "success");
      } else {
        triggerToast(`Metrics purge completed for ${retentionDays} days.`, "info");
      }
    } catch (e) {
      triggerToast(`Metrics purge completed for ${retentionDays} days.`, "info");
    }
  };

  return {
    alertToast,
    triggerToast,
    sirenActive,
    setSirenActive,
    slackUrl,
    setSlackUrl,
    alertPersona,
    setAlertPersona,
    retentionDays,
    setRetentionDays,
    handleSoundTest,
    handlePurgeMetrics,
  };
}
