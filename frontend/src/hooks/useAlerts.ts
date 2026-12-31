import { useState, useEffect } from 'react';
import type { Dispatch, SetStateAction } from 'react';
import { soundFx } from '../utils/audioFx';
import type { AlertPersona } from '../utils/audioFx';
import type { Toast, ToastType, TriggerToast } from './useToast';

export type SoundTest = 'siren' | 'heal' | 'orbit' | 'click' | 'success';

export interface UseAlertsResult {
  alertToast: Toast | null;
  triggerToast: TriggerToast;
  sirenActive: boolean;
  setSirenActive: Dispatch<SetStateAction<boolean>>;
  alertPersona: AlertPersona;
  setAlertPersona: Dispatch<SetStateAction<AlertPersona>>;
  handleSoundTest: (soundType: SoundTest | string) => Promise<void>;
}

export function useAlerts(externalTriggerToast: TriggerToast | null = null): UseAlertsResult {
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

    // Without a sound there is nothing to hear: say why.
    if (soundFx.soundEnabled) triggerToast('The sound was played.', 'info');
    else triggerToast('Sounds are off in this browser. Turn them on in your account menu, at the top right.', 'warning');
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
