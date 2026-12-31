import AiSettingsCard from '../components/AiSettingsCard';
import NotForYou from '../components/NotForYou';
import ObservabilityCard from '../components/ObservabilityCard';
import type { TriggerToast } from '../hooks/useToast';
import { hasRole } from '../utils/roles';
import '../styles/forms.css';
import '../styles/settings.css';

/** The AI that diagnoses, and where it looks up metrics and logs. Admins only: the server refuses everybody else. */
export default function AiPage({ user = null, triggerToast }: { user?: { role?: string } | null; triggerToast?: TriggerToast }) {
  if (!hasRole(user, 'admin')) return <NotForYou title="AI and data sources" what="The AI that helps to diagnose problems, and the metrics and logs it can use." />;
  return (
    <div className="zq-stack-lg zq-settings">
      <AiSettingsCard triggerToast={triggerToast} />
      <ObservabilityCard triggerToast={triggerToast} />
    </div>
  );
}
