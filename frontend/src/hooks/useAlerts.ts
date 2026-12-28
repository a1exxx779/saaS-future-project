import { useState, useEffect } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import { soundFx } from '../utils/audioFx';
import type { AlertPersona } from '../utils/audioFx';
import type { Toast, ToastType, TriggerToast } from './useToast';
import { otherKind } from '../utils/problemKind';

export type SoundTest = 'siren' | 'heal' | 'orbit' | 'click' | 'success';

interface ClusterIssues {
  name?: string;
  top_issue?: { pod_name?: string; status?: string; namespace?: string } | null;
}

export interface UseAlertsResult {
  alertToast: Toast | null;
  triggerToast: TriggerToast;
  sirenActive: boolean;
  setSirenActive: Dispatch<SetStateAction<boolean>>;
  alertPersona: AlertPersona;
  setAlertPersona: Dispatch<SetStateAction<AlertPersona>>;
  handleSoundTest: (soundType: SoundTest | string) => Promise<void>;
}

export function useAlerts(clusters: ClusterIssues[] | null = [], externalTriggerToast: TriggerToast | null = null): UseAlertsResult {
  const [alertToast, setAlertToast] = useState<Toast | null>(null);
  const [sirenActive, setSirenActive] = useState(false);
  const [alertPersona, setAlertPersona] = useState<AlertPersona>(() => localStorage.getItem('zelqora_alert_persona') || 'devops_witty');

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

    const failing = activeClusters.find((c) => c.top_issue);
    if (failing?.top_issue) {
      const topIssue = failing.top_issue;
      triggerToast(`Sound test played. Top live issue: ${(otherKind(topIssue.status) || 'pod').toLowerCase()} ${topIssue.pod_name} is ${topIssue.status} in ${topIssue.namespace} (${failing.name}).`, "warning");
    } else {
      soundFx.playOrbitPing();
      triggerToast(`Sound test played. All ${activeClusters.length} connected cluster(s) are healthy.`, "success");
    }
  };

  return {
    alertToast,
    triggerToast,
    sirenActive,
    setSirenActive,
    alertPersona,
    setAlertPersona,
    handleSoundTest,
  };
}
