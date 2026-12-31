import { Volume2 } from 'lucide-react';
import AlertDestinationsCard from '../components/AlertDestinationsCard';
import InboundTokensCard from '../components/InboundTokensCard';
import type { SoundTest } from '../hooks/useAlerts';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import { soundFx } from '../utils/audioFx';
import '../styles/forms.css';
import '../styles/settings.css';

export interface AlertsPageProps {
  alertPersona: string;
  setAlertPersona: (sound: string) => void;
  clusters?: FleetCluster[];
  handleSoundTest: (sound: SoundTest) => void;
  triggerToast?: TriggerToast;
  user?: { role?: string } | null;
}

/** The names under which a browser keeps its choice are older than the sounds. */
const SOUNDS: Record<string, { name: string; test: SoundTest; play: () => void }> = {
  devops_witty: { name: 'Chime', test: 'heal', play: () => soundFx.playHealSweep() },
  executive: { name: 'Bell', test: 'success', play: () => soundFx.playSuccess() },
  standard: { name: 'Ping', test: 'orbit', play: () => soundFx.playOrbitPing() },
};

/** Where alerts go, which tools send theirs here, and the sound in this browser. */
export default function AlertsPage({ alertPersona, setAlertPersona, clusters, handleSoundTest, triggerToast, user = null }: AlertsPageProps) {
  const chosen = SOUNDS[alertPersona] ? alertPersona : 'devops_witty';
  const change = (value: string) => {
    setAlertPersona(value);
    localStorage.setItem('zelqora_alert_persona', value);
    SOUNDS[value].play();
    triggerToast?.(`Alert sound set to: ${SOUNDS[value].name}`, 'info');
  };

  return (
    <div className="zq-stack-lg zq-settings">
      <AlertDestinationsCard clusters={clusters} user={user} triggerToast={triggerToast} />
      <InboundTokensCard user={user} triggerToast={triggerToast} />
      <section className="zq-page-card" aria-labelledby="alert-sound-title">
        <div className="zq-between zq-section-head">
          <div>
            <h2 id="alert-sound-title" className="zq-page-title">Sounds in this browser</h2>
            <p className="zq-section-note">Plays a short sound when an incident starts or a fix is sent. Sounds must be on in your account menu, at the top right.</p>
            <p className="zq-section-note">Only for you, in this browser.</p>
          </div>
        </div>
        <div className="zq-sound-row">
          <label className="zq-field">
            <span>Sound</span>
            <select className="form-input" value={chosen} onChange={(e) => change(e.target.value)}>
              {Object.entries(SOUNDS).map(([value, { name }]) => <option key={value} value={value}>{name}</option>)}
            </select>
          </label>
          <button type="button" className="btn btn-secondary" onClick={() => handleSoundTest(SOUNDS[chosen].test)}>
            <Volume2 size={15} aria-hidden="true" /> Play the {SOUNDS[chosen].name.toLowerCase()}
          </button>
        </div>
      </section>
    </div>
  );
}
