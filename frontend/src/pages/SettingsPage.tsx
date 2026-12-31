import AiSettingsCard from '../components/AiSettingsCard';
import MfaSettingsCard from '../components/MfaSettingsCard';
import ObservabilityCard from '../components/ObservabilityCard';
import OldDataCard from '../components/OldDataCard';
import PagePanel from '../components/PagePanel';
import PasswordCard from '../components/PasswordCard';
import RemoveClustersCard from '../components/RemoveClustersCard';
import useSystemStatus from '../hooks/useSystemStatus';
import type { TriggerToast } from '../hooks/useToast';
import { hasRole, ROLE_NAMES } from '../utils/roles';
import type { Role } from '../utils/roles';
import '../styles/forms.css';
import '../styles/settings.css';

export interface SettingsPageProps {
  user?: { email?: string; full_name?: string | null; role?: string; org_id?: string } | null;
  onSessionRenewed?: (token: string) => void;
  onOpenGitOps?: () => void;
  clusterCount?: number;
  onRemoveAllClusters?: () => Promise<void>;
  triggerToast?: TriggerToast;
}

/** Your own account first, then what an admin sets for the whole organization. */
export default function SettingsPage({ user = null, onSessionRenewed, onOpenGitOps, clusterCount = 0, onRemoveAllClusters, triggerToast }: SettingsPageProps) {
  const { version } = useSystemStatus();
  const isAdmin = hasRole(user, 'admin');
  const role = (user?.role || '').toLowerCase() as Role;
  return (
    <div className="zq-stack-lg">
      <PagePanel title="Your account">
        <dl className="zq-facts">
          <div><dt>Signed in as</dt><dd>{user?.full_name || user?.email || 'Nobody'}</dd></div>
          {user?.full_name && <div><dt>Email address</dt><dd>{user.email}</dd></div>}
          <div><dt>Role</dt><dd>{ROLE_NAMES[role] || 'None'}</dd></div>
          <div><dt>Organization ID</dt><dd>{user?.org_id || 'org-default'}</dd></div>
          <div><dt>ZELQORA version</dt><dd>{version ? `v${version}` : 'Unknown'}</dd></div>
        </dl>
      </PagePanel>
      {user && (
        <div className="zq-settings-grid">
          <PasswordCard onSessionRenewed={onSessionRenewed} triggerToast={triggerToast} />
          <MfaSettingsCard triggerToast={triggerToast} />
        </div>
      )}
      {isAdmin ? (
        <>
          <AiSettingsCard triggerToast={triggerToast} />
          <ObservabilityCard triggerToast={triggerToast} />
        </>
      ) : (
        <PagePanel title="AI, Prometheus and Loki" note="Only an organization admin can see and change these settings." />
      )}
      <div className="zq-settings-grid">
        <PagePanel title="Git repositories" note="The repositories your clusters are compared with are connected on the GitOps Drift page.">
          <button type="button" className="btn btn-secondary" onClick={onOpenGitOps}>Open GitOps Drift</button>
        </PagePanel>
        <OldDataCard canDelete={isAdmin} triggerToast={triggerToast} />
        {isAdmin && onRemoveAllClusters && <RemoveClustersCard clusterCount={clusterCount} onRemoveAll={onRemoveAllClusters} />}
        <PagePanel title="Agent tokens" note="Every cluster has its own token, made when it is connected. ZELQORA keeps only a hash of it. To replace one, open the cluster on the Clusters page and choose Agent and token." />
      </div>
    </div>
  );
}
