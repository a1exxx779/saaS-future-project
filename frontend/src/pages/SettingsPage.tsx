import { Link } from 'react-router-dom';
import MfaSettingsCard from '../components/MfaSettingsCard';
import PagePanel from '../components/PagePanel';
import PasswordCard from '../components/PasswordCard';
import useSystemStatus from '../hooks/useSystemStatus';
import type { TriggerToast } from '../hooks/useToast';
import { pagePath, pageTitle } from '../navigation';
import type { TabId } from '../types/api';
import { hasRole, ROLE_NAMES } from '../utils/roles';
import type { Role } from '../utils/roles';
import '../styles/forms.css';
import '../styles/settings.css';

export interface SettingsPageProps {
  user?: { email?: string; full_name?: string | null; role?: string; org_id?: string; limited_to_clusters?: boolean; operator_clusters?: string[] | null } | null;
  onSessionRenewed?: (token: string) => void;
  triggerToast?: TriggerToast;
}

/** What is set on the page it is about. */
const ELSEWHERE: { page: TabId; what: string; admins?: boolean }[] = [
  { page: 'rules', what: 'which fixes may run on each cluster, and whether you are asked first' },
  { page: 'gitops', what: 'the Git repositories your clusters are compared with' },
  { page: 'costs', what: 'the prices the costs are estimated with' },
  { page: 'clusters', what: 'a cluster’s agent token: open the cluster and choose Agent and token' },
  { page: 'audit', what: 'sending the audit log to Splunk or a webhook', admins: true },
];

/** The person who is signed in: who they are here, and how they sign in. */
export default function SettingsPage({ user = null, onSessionRenewed, triggerToast }: SettingsPageProps) {
  const { version } = useSystemStatus();
  const isAdmin = hasRole(user, 'admin');
  const role = (user?.role || '').toLowerCase() as Role;
  return (
    <div className="zq-stack-lg zq-settings">
      <PagePanel title="Who you are here" note={isAdmin ? undefined : 'An admin of your organization decides your role and which clusters you see, and changes people, sign-in, AI and data sources.'}>
        <dl className="zq-facts">
          <div><dt>Signed in as</dt><dd>{user?.full_name || user?.email || 'Nobody'}</dd></div>
          {user?.full_name && <div><dt>Email address</dt><dd>{user.email}</dd></div>}
          <div><dt>Role</dt><dd>{ROLE_NAMES[role] || 'None'}{user?.operator_clusters && `, for ${user.operator_clusters.length} of the clusters you see. You only look at the others`}</dd></div>
          <div><dt>Clusters</dt><dd>{user?.limited_to_clusters ? 'Only the ones an admin chose for you' : 'All of your organization'}</dd></div>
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
      <PagePanel title="Set on other pages">
        <ul className="zq-elsewhere">
          {ELSEWHERE.filter(({ admins }) => !admins || isAdmin).map(({ page, what }) => (
            <li key={page}><Link to={pagePath(page)}>{pageTitle(page)}</Link>: {what}</li>
          ))}
        </ul>
      </PagePanel>
    </div>
  );
}
