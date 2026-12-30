import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import CopyValue from '../components/CopyValue';
import EncryptionKeyCard, { ENCRYPTION_KEY } from '../components/EncryptionKeyCard';
import type { EncryptionKeyStatus } from '../components/EncryptionKeyCard';
import GroupRolesCard, { GROUPS } from '../components/GroupRolesCard';
import InvitationsCard from '../components/InvitationsCard';
import type { Invite } from '../components/InvitationsCard';
import MembersCard from '../components/MembersCard';
import type { Member } from '../components/MembersCard';
import NewCustomersCard, { NEW_CUSTOMERS } from '../components/NewCustomersCard';
import type { OrganizationInvite } from '../components/NewCustomersCard';
import OidcSettingsCard from '../components/OidcSettingsCard';
import OrganizationDataCard from '../components/OrganizationDataCard';
import PagePanel, { LoadProblem } from '../components/PagePanel';
import PlanCard from '../components/PlanCard';
import SamlSettingsCard from '../components/SamlSettingsCard';
import ScimSettingsCard from '../components/ScimSettingsCard';
import Placeholder, { PlanShape } from '../components/Placeholder';
import ServerAlertsCard, { SERVER_ALERTS } from '../components/ServerAlertsCard';
import type { ServerAlerts } from '../components/ServerAlertsCard';
import { useAnswer } from '../hooks/useAnswer';
import type { TriggerToast } from '../hooks/useToast';
import type { OrgGroups, OrgPlan } from '../types/api';
import { hasRole } from '../utils/roles';
import '../styles/forms.css';
import '../styles/settings.css';

export interface OrgAdminPageProps {
  user?: { id?: string; email?: string; role?: string; org_id?: string; can_invite_organizations?: boolean } | null;
  triggerToast?: TriggerToast;
  /** After an import, so the cluster list shows what came back. */
  onImported?: () => void;
  /** After the deletion: this browser forgets the session. */
  onDeleted?: () => void;
}

/** Members, invitations, the plan, single sign-on and the organization's data. Admins only: the server refuses everybody else. */
export default function OrgAdminPage({ user = null, triggerToast, onImported, onDeleted }: OrgAdminPageProps) {
  const isAdmin = hasRole(user, 'admin');
  const orgId = user?.org_id || 'org-default';
  const ask = (url: string) => (isAdmin ? url : null);
  const plan = useAnswer<OrgPlan>(ask('/api/v1/org/plan'));
  const members = useAnswer<{ members?: Member[] }>(ask('/api/v1/org/members'));
  const invites = useAnswer<{ invites?: Invite[] }>(ask('/api/v1/org/invites'));
  const security = useAnswer<{ require_mfa?: boolean }>(ask('/api/v1/org/security'));
  const groups = useAnswer<Partial<OrgGroups>>(ask(GROUPS));
  const runsServer = isAdmin && user?.can_invite_organizations === true;
  const customers = useAnswer<{ invites?: OrganizationInvite[] }>(runsServer ? NEW_CUSTOMERS : null);
  const encryptionKey = useAnswer<EncryptionKeyStatus>(runsServer ? ENCRYPTION_KEY : null);
  const serverAlerts = useAnswer<ServerAlerts>(runsServer ? SERVER_ALERTS : null);
  const notify = useCallback<TriggerToast>((message, kind) => triggerToast?.(message, kind), [triggerToast]);

  // Not the forms further down: what is typed there and not saved yet would be lost.
  const [refreshing, setRefreshing] = useState(false);
  const refresh = async () => {
    setRefreshing(true);
    await Promise.all([plan, members, invites, security, groups, ...(runsServer ? [customers, encryptionKey, serverAlerts] : [])].map((answer) => answer.reload()));
    setRefreshing(false);
  };

  // "Invite a colleague" on the overview leads here: to the form, once what is above it has loaded, and only the first time.
  const inviteEmail = useRef<HTMLInputElement>(null);
  const inviteShown = useRef(false);
  const settled = isAdmin && [plan, members, invites, security].every((answer) => answer.data || answer.error);
  useEffect(() => {
    if (!settled || inviteShown.current || window.location.hash !== '#invite') return;
    inviteShown.current = true;
    document.getElementById('invite')?.scrollIntoView?.({ block: 'start' });
    inviteEmail.current?.focus({ preventScroll: true });
  }, [settled]);

  if (!isAdmin) {
    return (
      <PagePanel title="Organization">
        <p>You are signed in as <strong>{user?.email || 'nobody'}</strong> in the organization <code>{orgId}</code>.</p>
        <p className="zq-section-note">Only an organization admin can manage members, invitations, single sign-on and the organization’s data.</p>
      </PagePanel>
    );
  }

  return (
    <div className="zq-stack-lg">
      <PagePanel
        title="Organization" note="Who belongs to it, how they sign in, and its data."
        actions={<button type="button" className="btn btn-secondary" onClick={refresh} disabled={refreshing}><RefreshCw size={14} aria-hidden="true" /> Refresh</button>}
      >
        <CopyValue label="Organization ID, asked for when signing in with SSO" value={orgId} />
      </PagePanel>
      {plan.data ? <PlanCard plan={plan.data} />
        : (
          <PagePanel title="Your plan">
            {plan.error ? <LoadProblem what="the plan" error={plan.error} onRetry={plan.reload} /> : <Placeholder text="Loading the plan…"><PlanShape /></Placeholder>}
          </PagePanel>
        )}
      <MembersCard userId={user?.id} members={members} onPlaces={plan.reload} security={security} triggerToast={triggerToast} />
      <div id="invite"><InvitationsCard invites={invites} onPlaces={plan.reload} emailRef={inviteEmail} triggerToast={triggerToast} /></div>
      {runsServer && <NewCustomersCard invites={customers} triggerToast={triggerToast} />}
      {runsServer && <ServerAlertsCard alerts={serverAlerts} triggerToast={triggerToast} />}
      {runsServer && <EncryptionKeyCard status={encryptionKey} />}
      <OidcSettingsCard triggerToast={triggerToast} />
      <SamlSettingsCard notify={notify} />
      <ScimSettingsCard notify={notify} />
      <GroupRolesCard userId={user?.id} groups={groups} onRoles={members.reload} triggerToast={triggerToast} />
      <OrganizationDataCard orgId={orgId} notify={notify} onImported={onImported} onDeleted={() => onDeleted?.()} />
    </div>
  );
}
