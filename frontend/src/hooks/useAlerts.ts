import { useState, useEffect } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import { soundFx } from '../utils/audioFx';
import type { AlertPersona } from '../utils/audioFx';
import { apiFetch } from '../api/client';
import type { Toast, ToastType, TriggerToast } from './useToast';

export type SoundTest = 'siren' | 'heal' | 'orbit' | 'click' | 'success';

interface ClusterIssues {
  name?: string;
  issues?: Array<{ pod_name?: string; status?: string; namespace?: string }> | null;
}

export interface UseAlertsResult {
  alertToast: Toast | null;
  triggerToast: TriggerToast;
  sirenActive: boolean;
  setSirenActive: Dispatch<SetStateAction<boolean>>;
  alertPersona: AlertPersona;
  setAlertPersona: Dispatch<SetStateAction<AlertPersona>>;
  retentionDays: number;
  setRetentionDays: Dispatch<SetStateAction<number>>;
  handleSoundTest: (soundType: SoundTest | string) => Promise<void>;
  handlePurgeMetrics: () => Promise<void>;
}

export function useAlerts(clusters: ClusterIssues[] | null = [], externalTriggerToast: TriggerToast | null = null): UseAlertsResult {
  const [alertToast, setAlertToast] = useState<Toast | null>(null);
  const [sirenActive, setSirenActive] = useState(false);
  const [alertPersona, setAlertPersona] = useState<AlertPersona>(() => localStorage.getItem('zelqora_alert_persona') || 'devops_witty');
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

  const triggerToast: TriggerToast = (msg: string, type: ToastType = "info") => {
    if (externalTriggerToast) {
      externalTriggerToast(msg, type);
    } else {
      setAlertToast({ msg, type });
      setTimeout(() => setAlertToast(null), 4000);
    }
  };

  const handleSoundTest = async (soundType: SoundTest | string): Promise<void> => {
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
  const handlePurgeMetrics = async (): Promise<void> => {
    soundFx.playClick();
    try {
      const res = await apiFetch(`/api/v1/system/purge-metrics?days=${retentionDays}`, { method: 'POST' });
      const data = (await res.json().catch(() => ({}))) as { purged_records?: number; retention_days?: number; detail?: string } | null;
      if (res.ok) {
        const purged = typeof data?.purged_records === 'number' ? `${data.purged_records} telemetry records` : 'Telemetry records';
        triggerToast(`${purged} older than ${data?.retention_days ?? retentionDays} days purged.`, "success");
      } else {
        triggerToast(`Metrics weren't purged: ${data?.detail || `the server answered ${res.status}`}.`, "error");
      }
    } catch (err) {
      triggerToast(`Metrics weren't purged: ${(err instanceof Error && err.message) || 'the server could not be reached'}.`, "error");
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
